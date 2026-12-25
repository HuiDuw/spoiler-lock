// Offline import. A preview is valid only for the input (or file) that produced it.
(() => {
  "use strict";
  const dialog = $("batchDialog"), matches = $("batchMatches"), confirm = $("confirmBatch");
  let preview = [], prefix = "", revision = 0, saving = false;

  function reset(message = "") {
    revision++;
    preview = [];
    matches.replaceChildren();
    $("batchStatus").textContent = message;
    confirm.disabled = true;
  }
  function updateSelection() {
    const existing = AnimeCatalog.trackedSubjects(rows,sources);
    const selected = new Set();
    let ambiguous = 0;
    for (const entry of preview) {
      const {matched,box,detail,reference,score,candidates} = entry;
      let reason = "";
      if (!matched) {
        reason = candidates.length ? "请选择条目" : "未匹配，试试全名或条目 ID";
        if (candidates.length) ambiguous++;
      } else if (existing.has(matched.id)) reason = "已在片单";
      else if (selected.has(matched.id)) reason = "本次重复";
      else if (rows.length + selected.size >= 100) reason = "已达到 100 部上限";
      box.disabled = Boolean(reason);
      box.checked = !reason && entry.picked;
      if (box.checked) selected.add(matched.id);
      detail.textContent = [reason,score && `★${score}`,reference && WatchShelf.referenceText(reference),
        !reference && entry.totalHint && `全 ${entry.totalHint} 集`].filter(Boolean).join(" · ");
      detail.hidden = !detail.textContent;
    }
    $("batchStatus").textContent = prefix+`共 ${preview.length} 条，可新增 ${selected.size} 部`+
      (ambiguous ? `，待选择 ${ambiguous} 条` : "");
    confirm.disabled = !selected.size;
  }
  function show(entries,label) {
    if (!entries.length) return reset("未解析到有效作品记录。");
    prefix = label;
    const existing = AnimeCatalog.trackedSubjects(rows,sources);
    preview = entries.map(entry => {
      const title = entry.query || entry.rawTitle || entry.line;
      const row = node("div","","batch-row");
      const box = node("input"), detail = node("small"), body = node("div");
      box.type = "checkbox";
      box.setAttribute("aria-label","加入 "+title);
      const reference = WatchShelf.cleanReference({
        status:entry.status || "",episode:entry.watchedEp || entry.epHint || 0,total:entry.totalHint || 0
      });
      // 按条目 ID 去重候选，避免下拉列表出现重复版本。
      const seenIds = new Set();
      const options = (Array.isArray(entry.candidates) ? entry.candidates : []).filter(option => {
        if (!option || seenIds.has(option.id)) return false;
        seenIds.add(option.id);
        return true;
      });
      const item = {...entry,candidates:options,box,detail,reference,picked:!!entry.matched};
      box.onchange = () => { item.picked = box.checked; updateSelection(); };
      const text = option => [
        option.title,
        option.start?.slice(0,4) || "年份未知",
        option.eps ? option.eps+" 集" : "",
        "#"+option.id,
        options.length > 1 && existing.has(option.id) ? "已在片单" : ""
      ].filter(Boolean).join(" · ");
      if (options.length === 1 && item.matched) {
        body.append(node("strong",text(item.matched)));
      } else {
        body.append(node("strong",title));
        if (options.length) {
          const select = node("select");
          select.setAttribute("aria-label","核对 "+title+" 的版本");
          select.append(new Option("选择对应的季和版本",""),
            ...options.map(option => new Option(text(option),option.id)));
          select.value = item.matched?.id || "";
          select.onchange = () => {
            item.matched = select.value ? options.find(option => option.id === Number(select.value)) || null : null;
            item.picked = !!item.matched;
            updateSelection();
          };
          body.append(select);
        }
      }
      body.append(detail);
      row.append(box,body);
      matches.append(row);
      return item;
    });
    updateSelection();
  }
  async function load(file) {
    reset("正在本机匹配…");
    const ticket = revision;
    try {
      if (file && file.size > AnimeCatalog.MAX_IMPORT_BYTES) throw Error("导入文件过大（上限 2 MB）");
      const [text] = await Promise.all([file ? file.text() : $("batchInput").value,catalogReady]);
      if (!dialog.open || ticket !== revision) return;
      if (!index.length) return reset("本地番剧索引未加载，请重新打开追番中心。");
      if (!text.trim()) return reset("请先填写作品名。");
      if (!file || /\.txt$/i.test(file.name)) {
        const entries = AnimeCatalog.parseBatchLines(text,index);
        // 与 parseBatchLines 保持一致，忽略仅含控制/格式字符的空行后再判断截断。
        const truncated = text.split(/\r?\n/u).filter(line => line.replace(/[\p{Cc}\p{Cf}]/gu,"").trim()).length > 50;
        return show(entries,truncated ? "仅预览前 50 条 · " : "");
      }
      const csv = /\.(csv|tsv)$/i.test(file.name);
      const xml = !csv && (/\.xml$/i.test(file.name) || text.replace(/^\ufeff/u,"").trimStart().startsWith("<"));
      const result = xml ? AnimeCatalog.parseMalXml(text,index) : AnimeCatalog.parseCsvWatchlist(text,index);
      show(result.entries,(xml ? "MAL XML" : "CSV/TSV")+
        (result.truncated ? `（仅预览前 50/${result.totalParsed} 条）` : " · "));
    } catch (err) {
      if (dialog.open && ticket === revision) reset(err.message || "文件解析失败");
    }
  }
  $("batchImport").onclick = () => { reset(); if (!dialog.open) dialog.showModal(); };
  $("closeBatch").onclick = $("cancelBatch").onclick = () => dialog.close();
  dialog.onclose = () => reset();
  $("batchInput").oninput = () => reset();
  $("previewBatch").onclick = () => load();
  $("importExternalFile").onclick = () => $("externalFileInput").click();
  $("externalFileInput").onchange = event => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (file) load(file);
  };
  confirm.onclick = async () => {
    const items = preview.filter(entry => entry.box.checked && entry.matched).map(entry => ({
      source:entry.matched, totalHint:entry.totalHint, status:entry.status || "",
      reference:entry.reference, score:entry.score || 0, note:entry.note || ""
    }));
    if (saving || !dialog.open || !items.length || confirm.disabled) return;
    const ticket = revision;
    saving = true;
    dialog.inert = true;
    confirm.disabled = true;
    try {
      const {added,skipped} = await commit({type:"batchAdd",items});
      if (ticket === revision) {
        dialog.close();
        $("batchInput").value = "";
      }
      notify(`批量加番完成，新增 ${added} 部待看`+(skipped ? `，跳过 ${skipped} 部。` : "。"));
    } catch (err) {
      if (ticket === revision) {
        $("batchStatus").textContent = err.message;
        confirm.disabled = !preview.some(entry => entry.box.checked && entry.matched);
      }
    } finally { saving = false; dialog.inert = false; }
  };
})();
