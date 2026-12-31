"use strict";
(() => {
  const T = ShelfTransfer, status = $("transferStatus"), list = $("transferItems");
  const all = $("transferAll"), apply = $("applyTransfer");
  const storage = () => chrome.storage.local.get({watchList:[],watchSources:{},watchStatuses:{},watchNotes:{}});
  const message = (text,error=false) => { status.textContent = text; status.dataset.error = String(error); };
  const describe = item => WatchShelf.referenceText(T.reference(item)).replace(/^导入参考 · /,"");
  const stamp = snapshot => `${new Date(snapshot.at).toLocaleString("zh-CN")} · ${snapshot.items.length} 部`;
  const command = (mode,params) => commit({type:"transfer",mode,...params});
  const exporting = mode => mode === "save" || mode === "exportFile";
  let pending = null, pendingKey = "", preview = null, saving = false, epoch = 0;

  function reset() {
    epoch++;
    pending?.abort();
    pending = preview = null;
    pendingKey = "";
    $("syncPreview").hidden = $("cancelTransfer").hidden = true;
    all.checked = all.indeterminate = false;
    all.disabled = apply.disabled = true;
    list.replaceChildren();
    message("");
  }
  function busy(value) {
    saving = value;
    for (const el of document.querySelectorAll("#syncView button,#syncView input,#syncView select"))
      if (!el.closest("#syncPreview")) el.disabled = value;
    $("syncPreview").inert = value;
    apply.disabled = value || !preview;
  }
  function recount() {
    if (!preview) return;
    const chosen = preview.lines.filter(x => x.box.checked);
    const group = preview.lines.filter(x => x.kind === "new" || x.kind === "send");
    const count = group.filter(x => x.box.checked).length;
    const send = exporting(preview.mode);
    const full = !send && preview.room <= 0;
    all.disabled = !group.length || full;
    all.checked = !!count && count === group.length && !full;
    all.indeterminate = !!count && count < group.length;
    const limit = !send && count > preview.room;
    const suffix = limit ? ` · 只能再加 ${preview.room} 部` : (full && group.length ? " · 片单已满（上限 100 部）" : "");
    $("transferCount").textContent = `已选 ${chosen.length} 部`+suffix;
    apply.disabled = !chosen.length || limit || saving;
  }
  all.onchange = () => {
    if (!preview) return;
    let room = exporting(preview.mode) ? 100 : preview.room;
    for (const {kind,box} of preview.lines)
      if (kind === "new" || kind === "send") box.checked = all.checked && room-- > 0;
    recount();
  };
  function line(entry) {
    const {item,title,kind,saved} = entry;
    const label = node("label",null,"transferLine"), info = node("div");
    label.dataset.kind = kind;
    const box = entry.box = node("input");
    box.type = "checkbox";
    box.disabled = kind === "same" || kind === "ambiguous";
    box.onchange = recount;
    info.append(node("strong",title),node("small",`#${item[0]} · ${describe(item)}`));
    if (saved && kind === "conflict") {
      info.append(node("small",`本机《${saved.title}》 · ${describe(saved.item)}`));
      if (saved.old) info.append(node("small","将替换原"+WatchShelf.referenceText(saved.old)));
    }
    const badges = {send:"可写入",new:"新增",conflict:"参考有差异",same:"已一致",ambiguous:"多条关联 · 跳过"};
    label.append(box,info,node("b",badges[kind]));
    return label;
  }
  function render(state,mode,snapshot,page=null) {
    const send = exporting(mode);
    const lines = send ? T.outgoing(state).map(x => ({...x,kind:"send"})) :
      T.preview(state,page ? page.items : T.fromSnapshot(snapshot,lookupIndex));
    const room = Math.max(0,100-state.watchList.length);
    preview = {mode,lines,room,snapshot,page};
    $("syncPreview").hidden = false;
    $("transferTitle").textContent = mode === "exportFile" ? "导出精简片单" :
      send ? "写入浏览器快照" : page ? "收藏差异预览" : "快照差异预览";
    const added = lines.filter(x => x.kind === "new").length;
    const changed = lines.filter(x => x.kind === "conflict").length;
    const skipped = lines.length-added-changed+(page?.skipped || 0);
    $("transferHint").textContent = send ?
      `可选 ${lines.length} 部 · ${state.watchList.length-lines.length} 部需在片单补全或核对关联。`+
      (snapshot ? `将替换原快照（${stamp(snapshot)}）。` : "")+"仅写入本机状态与上次集号，不转存导入参考。" :
      `${page ? "本页" : stamp(snapshot)} · 新增 ${added} · 差异 ${changed} · 跳过 ${skipped}。`+
      "新增作品无播放进度，搁置和弃番会静音。已有作品仅更新参考，需单独勾选。";
    $("allLabel").textContent = send ? "全选可写入作品" : "选择新增（限剩余容量）";
    apply.textContent = mode === "exportFile" ? "下载精简片单" : send ? "确认写入" : "确认导入";
    list.replaceChildren(...lines.map(line));
    $("collectionPager").hidden = !page;
    if (page) {
      $("collectionPrev").disabled = !page.offset;
      $("collectionNext").disabled = page.next === null;
      $("collectionPage").textContent = page.end > page.offset
        ? `${page.offset+1}–${page.end} / ${page.total}`
        : (page.offset > 0 ? `本页无条目（共 ${page.total} 部）` : `0–0 / ${page.total}`);
    }
    recount();
  }
  async function local(mode,file=null) {
    if (saving) return;
    reset();
    const ticket = epoch;
    busy(true);
    try {
      if (mode === "importFile" && !file) throw Error("请选择片单同步导出的精简文件");
      if (file && file.size > T.maxFile) throw Error("请选择片单同步导出的精简文件（上限 8 KiB）。如要恢复播放位置，请点下方「预览完整备份」。");
      const load = mode === "importFile" ? file.text().then(text => ({snapshot:T.parseFile(text)})) :
        mode === "exportFile" ? {snapshot:null} : command("read");
      const [{snapshot},state] = await Promise.all([load,storage(),catalogReady]);
      if (ticket !== epoch || $("syncView").hidden) return;
      if (snapshot === null && !exporting(mode)) return message("此浏览器还没有可读取的快照。");
      if (mode === "remove") {
        if (confirm("从浏览器同步存储中清除片单快照？已导入的本机记录会保留。")) {
          await command(mode,{snapshot});
          if (ticket === epoch && !$("syncView").hidden) message("已清除浏览器快照。");
        }
      } else {
        if (snapshot !== null) T.validate(snapshot);
        render(state,mode,snapshot);
      }
    } catch (err) {
      if (ticket === epoch && !$("syncView").hidden)
        message(err.message+(file && file.size <= T.maxFile ? " 如要恢复播放位置，请点下方「预览完整备份」。" : ""),true);
    } finally { busy(false); if (preview) recount(); }
  }
  async function collection(offset) {
    if (saving) return;
    const username = $("collectionUser").value.trim(), type = Number($("collectionType").value);
    const reqKey = `${username}\0${type}\0${offset}`;
    // 防止在途同一查询被连击重复提交而触发远端限流。
    if (pending && pendingKey === reqKey) return;
    if (preview?.lines.some(x => x.box.checked) && !confirm("重新读取会清除本页尚未导入的选择，继续？")) return;
    reset();
    const ticket = epoch;
    const task = pending = new AbortController();
    pendingKey = reqKey;
    $("cancelTransfer").hidden = false;
    message("正在读取公开收藏…");
    let timer;
    try {
      AnimeCatalog.collectionPath(username,type,offset);
      const granted = await chrome.permissions.request({origins:[AnimeCatalog.origin+"/*"]});
      if (pending !== task || ticket !== epoch) return;
      if (!granted) return message("未获联网权限，本机片单保持不变。");
      await catalogReady;
      if (pending !== task || ticket !== epoch) return;
      timer = setTimeout(() => task.abort(),15000);
      const page = await AnimeCatalog.collections(username,type,offset,lookupIndex,task.signal);
      const state = await storage();
      if (pending !== task || ticket !== epoch || $("syncView").hidden) return;
      message(page.total ? "" : "没有查到公开动画收藏，可核对用户名和筛选。");
      render(state,"collection",null,page);
    } catch (err) {
      if (pending === task && ticket === epoch) {
        const text = task.signal.aborted ? "读取超时，请稍后再试。" :
          (err?.name === "TypeError" ? "无法连接 Bangumi，请检查网络后重试。" : err.message);
        message(text,true);
      }
    } finally {
      clearTimeout(timer);
      if (pending === task) { pending = null; pendingKey = ""; $("cancelTransfer").hidden = true; }
    }
  }
  apply.onclick = async () => {
    if (saving || !preview) return;
    const {mode,snapshot,lines,page} = preview;
    const selected = lines.filter(x => x.box.checked).map(({item,source,before}) => ({item,source,before}));
    if (!selected.length) return;
    if (mode === "save" && !confirm(`将 ${selected.length} 部作品的编号、状态、集号和总集数写入浏览器同步存储，替换原快照。启用同步后数据可发送到浏览器服务。继续？`)) return;
    const ticket = epoch;
    busy(true);
    try {
      const result = await command(mode,{snapshot,selected});
      const stillVisible = ticket === epoch && !$("syncView").hidden;
      reset();
      const postTicket = epoch;
      if (mode === "exportFile") {
        const url = URL.createObjectURL(new Blob([JSON.stringify(result.snapshot)],{type:"application/json"}));
        setTimeout(() => URL.revokeObjectURL(url),10000);
        const link = node("a");
        link.href = url;
        link.download = "spoilerlock-list.private.json";
        document.body.appendChild(link);
        link.click();
        link.remove();
        if (stillVisible) message("已请求下载精简片单。请在另一台设备上选择精简文件并确认导入。");
      } else if (mode === "save") {
        if (stillVisible) message(`已写入 ${result.count} 部。跨设备送达取决于浏览器同步设置。`);
      } else if (stillVisible) {
        const summary = `已新增 ${result.added} 部，更新 ${result.updated} 条导入参考。本机播放进度保持不变。`;
        message(summary);
        if (page) {
          const fresh = await storage();
          // 若等待读取期间用户切换视图或发起了新操作，不再回写旧预览。
          if (postTicket === epoch && !$("syncView").hidden) {
            render(fresh,mode,null,page);
            message(summary);
          }
        }
      }
    } catch (err) {
      const stillVisible = ticket === epoch && !$("syncView").hidden;
      reset();
      if (stillVisible) message(err.message,true);
    } finally { busy(false); if (preview) recount(); }
  };
  $("previewSave").onclick = () => local("save");
  $("previewRead").onclick = () => local("import");
  $("removeSnapshot").onclick = () => local("remove");
  $("exportLite").onclick = () => local("exportFile");
  $("importLite").onclick = () => $("liteFile").click();
  $("liteFile").onchange = event => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (file) local("importFile",file);
  };
  $("collectionForm").onsubmit = event => { event.preventDefault(); collection(0); };
  $("collectionForm").oninput = $("cancelTransfer").onclick = $("discardTransfer").onclick = reset;
  $("collectionPrev").onclick = () => { if (preview?.page?.offset > 0) collection(Math.max(0,preview.page.offset-50)); };
  $("collectionNext").onclick = () => { if (preview?.page && preview.page.next !== null) collection(preview.page.next); };
  window.addEventListener("hashchange",() => {
    if ($("syncView").hidden) { reset(); $("collectionUser").value = ""; }
  });
})();
