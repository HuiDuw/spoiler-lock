// Read a selected file in memory, submit only after reviewing the proposed changes.
(() => {
  "use strict";
  const dialog = $("restoreDialog"), pick = $("file"), list = $("restoreItems");
  const apply = $("restoreConfirm"), cancel = $("restoreCancel"), global = $("restoreGlobal");
  const query = $("restoreQuery"), retry = $("restoreRecheck"), problem = $("restoreProblem");
  const triggers = [$("import"),$("importEmpty"),$("importPrivate")];
  let text = "", review = null, entries = [], busy = false, opener = triggers[0];
  function showResult() {
    $("notice").focus({preventScroll:true});
    $("notice").scrollIntoView({block:"nearest"});
  }
  const normalize = s => s.normalize("NFKC").toLowerCase().replace(/\s+/gu,"");
  function selected() {
    return {items:entries.filter(e=>e.box.checked && !e.box.disabled).map(e=>e.item),global:global.checked};
  }
  function summary() {
    if (!retry.hidden) return;
    const {items,global:include} = selected();
    const additions = items.filter(item=>item.mode === "add").length;
    const missing = items.reduce((n,item)=>n+(item.numbers?.length || 0),0);
    const terms = [];
    if (additions) terms.push("新增 "+additions+" 部");
    if (missing) terms.push("补入 "+missing+" 集");
    if (include) terms.push("合并全局词");
    $("restoreSummary").textContent = terms.join(" · ") || "未选择要导入的内容";
    $("restoreCaution").hidden = !items.some(item=>item.done || item.manual);
    problem.textContent = additions > review.room ? "片单还可加 "+review.room+" 部，请减少所选作品。" : "";
    apply.disabled = !terms.length || !!problem.textContent;
  }
  function filter() {
    const word = normalize(query.value);
    let found = 0;
    for (const entry of entries) {
      entry.label.hidden = !!word && !entry.search.includes(word);
      if (!entry.label.hidden) found++;
    }
    $("restoreNew").textContent = word ? "选中匹配的新作品" : "选中可新增项";
    $("restoreNew").disabled = !entries.some(e=>!e.label.hidden && e.item.mode === "add" && !e.item.reason);
    $("restoreFind").textContent = word ? "匹配 "+found+" 部，隐藏的选项保持原选择。「清空选择」会取消全部勾选。" : "";
  }
  function line(item) {
    const label = node("label"), box = node("input"), copy = node("span");
    const tag = node("b",item.mode === "add" ? (item.reason ? "核对后添加" : "新增") :
      item.mode === "fill" ? "可补分集" : "跳过");
    label.dataset.mode = item.reason && item.mode === "add" ? "review" : item.mode;
    box.type = "checkbox";
    box.disabled = item.mode === "skip";
    box.checked = item.mode === "add" && !item.reason;
    const name = item.localTitle && item.localTitle !== item.title ? item.title+" → "+item.localTitle : item.title;
    const details = [];
    if (item.id) details.push("Bangumi #"+item.id);
    if (item.total) details.push("全 "+item.total+" 集");
    if (item.mode === "fill") {
      details.push("本机上次第 "+item.latest+" 集","补第 "+WatchUpdates.ranges(item.numbers)+" 集");
    } else if (item.mode === "add") {
      details.push(item.episodes ? item.episodes+" 集记录" : "待看");
      if (item.plan) details.push("有排期");
    }
    if (item.done) details.push("已看完 "+item.done+" 集");
    if (item.manual) details.push("含手动补记 "+item.manual+" 集");
    if (item.notes) details.push(item.notes+" 条便签");
    copy.append(node("strong",name));
    if (details.length) copy.append(node("small",details.join(" · ")));
    if (item.reason) copy.append(node("small",item.reason,"restoreReason"));
    label.append(box,copy,tag);
    box.onchange = summary;
    const search = normalize(name+" "+(item.id || ""));
    return {label,box,item,search};
  }
  function show() {
    entries = review.items.map(line);
    const fresh = entries.filter(e=>e.box.checked).length;
    const fill = entries.filter(e=>e.item.mode === "fill").length;
    const check = entries.filter(e=>e.item.mode === "add" && e.item.reason).length;
    const counts = ["共 "+entries.length+" 部","可新增 "+fresh+" 部"];
    if (fill) counts.push("可补分集 "+fill+" 部");
    if (check) counts.push("待核对 "+check+" 部");
    const skip = entries.length-fresh-fill-check;
    if (skip) counts.push("跳过 "+skip+" 部");
    $("restoreTotals").replaceChildren(...counts.map(t=>node("span",t)));
    list.replaceChildren(...entries.map(e=>e.label));
    $("restoreGlobalRow").hidden = !review.globalCount;
    $("restoreGlobalRow").querySelector("span").textContent =
      "合并 "+review.globalCount+" 个全局屏蔽词，自动去重，按剩余容量添加";
    global.checked = false;
    query.value = "";
    filter();
    dialog.querySelector(".restoreBody").scrollTop = 0;
    retry.hidden = true;
    summary();
    if (!dialog.open) {
      dialog.returnValue = "";
      dialog.showModal();
    }
    dialog.scrollTop = 0;
  }
  function setBusy(value) {
    busy = value;
    for (const trigger of triggers) trigger.disabled = value;
    cancel.disabled = value;
    retry.disabled = value;
    dialog.querySelector(".restoreBody").inert = value;
  }
  async function preview(file) {
    if (busy || (!file && !text)) return;
    setBusy(true);
    apply.disabled = true;
    try {
      if (file) {
        if (file.size > WatchShelf.maxBundleBytes+1024) throw Error("文件过大");
        text = await file.text();
      }
      const reply = await commit({type:"previewRestore",text});
      review = reply.review;
      show();
    } catch (err) {
      let message = "导入失败，请检查备份文件。"+err.message;
      try {
        ShelfTransfer.parseFile(text);
        message = "这是精简片单。请在「片单同步」中展开精简文件选项，点击「选择精简文件」。";
      } catch { /* Preserve the original backup error for all other files. */ }
      if (dialog.open) problem.textContent = message;
      else { text = ""; notify(message); showResult(); }
    } finally {
      setBusy(false);
      if (dialog.open && retry.hidden) cancel.focus({preventScroll:true});
    }
  }
  for (const trigger of triggers) trigger.onclick = () => {
    if (busy || dialog.open) return;
    opener = trigger;
    pick.click();
  };
  pick.onchange = () => {
    const file = pick.files[0];
    pick.value = "";
    if (file && !dialog.open) preview(file);
  };
  query.oninput = filter;
  $("restoreNew").onclick = () => {
    for (const {item,box,label} of entries)
      if (!label.hidden && item.mode === "add" && !item.reason) box.checked = true;
    summary();
  };
  $("restoreNone").onclick = () => {
    for (const entry of entries) entry.box.checked = false;
    global.checked = false;
    summary();
  };
  global.onchange = summary;
  cancel.onclick = () => dialog.close();
  dialog.oncancel = event => { if (busy) event.preventDefault(); };
  dialog.onclose = () => {
    if (dialog.open) return;
    text = "";
    review = null;
    entries = [];
    list.replaceChildren();
    query.value = "";
    $("restoreTotals").textContent = $("restoreSummary").textContent = problem.textContent = "";
    if (dialog.returnValue === "saved") showResult();
    else if (opener.getClientRects().length) opener.focus();
    else ($("libraryView").hidden ? $("importPrivate") : $("import")).focus();
    opener = triggers[0];
  };
  retry.onclick = () => preview();
  apply.onclick = async () => {
    if (busy || !review || apply.disabled) return;
    const selection = selected();
    setBusy(true);
    apply.disabled = true;
    try {
      const reply = await commit({type:"restore",text,selection});
      const skipped = review.items.length-reply.added-reply.filled;
      const details = ["已导入 "+reply.added+" 部作品"];
      if (reply.filled) details.push("为 "+reply.filled+" 部补入 "+reply.episodes+" 集");
      details.push("跳过 "+skipped+" 部");
      if (selection.global) details.push("合计新增屏蔽词 "+reply.details.keywords+" 个");
      dialog.close("saved");
      notify(details.join("，")+"。"+(reply.added ? "可在管理进度中开启自动记录。" : "本机已有进度保持不变。"));
    } catch (err) {
      problem.textContent = "没有完成导入。"+err.message+" 重新核对会重置勾选。";
      retry.hidden = false;
    } finally {
      setBusy(false);
      if (!retry.hidden) retry.focus();
    }
  };
})();
