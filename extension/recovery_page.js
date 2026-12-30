"use strict";

const ShelfRecovery = (() => {
  const R = WatchRecovery;
  const panel = $("recovery");
  const message = text => { $("rescueMessage").textContent = text; };
  const chosen = () => Array.from($("rescueList").querySelectorAll("input:checked"),box=>Number(box.value));
  let preview, busy = false;
  function refresh() {
    const count = chosen().length;
    $("rescueCount").textContent = "已选 "+count+" 部";
    $("saveSelected").disabled = busy || !count || count > 100;
    $("verifyOriginal").disabled = busy || (!count && !!$("rescueList").childElementCount) || count > 100;
    $("saveOriginal").disabled = busy;
  }
  function close() {
    if (panel.hidden) return false;
    panel.hidden = true;
    $("watchCenter").hidden = false;
    $("rescueList").replaceChildren();
    $("rescueFile").value = "";
    preview = undefined;
    return true;
  }
  function show(raw) {
    const available = raw !== undefined;
    const report = available && R.inspect(raw);
    if (available && !report) return;
    const opening = panel.hidden;
    for (const dialog of document.querySelectorAll("dialog[open]")) dialog.close();
    $("watchCenter").hidden = true;
    panel.hidden = false;
    $("recoveryReason").textContent = available ? "部分记录格式异常或超出片单容量。已暂停写入、自动解锁和提醒。" :
      "浏览器暂时无法读取本机存储。请重新读取，或重启浏览器后再试。";
    $("rescueOptions").hidden = !available;
    $("rescueList").replaceChildren();
    preview = JSON.stringify(raw);
    message("");
    if (opening) $("recoveryTitle").focus();
    if (!report) return;
    const {candidates,unreadable,wrongType} = report;
    $("rescueSummary").textContent = (wrongType ? "无法识别片单结构。" :
      "可读 "+candidates.length+" 条，无法提取 "+unreadable+" 条。") +
      (candidates.length ? "同一编号只保留一条，最多 100 部。" : "没有可提取的作品。可核对副本后建立空片单，再导入以前的完整备份。");
    const byKey = new Map();
    const fragment = document.createDocumentFragment();
    for (const {index,row,duplicate} of candidates) {
      const label = node("label");
      const box = node("input");
      box.type = "checkbox";
      box.value = String(index);
      box.checked = !duplicate && candidates.length <= 100;
      box.onchange = () => {
        if (box.checked && duplicate) {
          const previous = byKey.get(row.key);
          if (previous) previous.checked = false;
          byKey.set(row.key,box);
        }
        message("");
        refresh();
      };
      const copy = node("span",row.title);
      const ep = WatchShelf.episode(row);
      copy.append(node("small","原记录 "+(index+1)+" · "+(ep ? "第 "+ep.number+" 集 "+clock(ep.at)+
        " · 看完 "+stats(row).completed+" 集" : "待看")));
      if (duplicate) copy.append(node("b","编号重复，请核对"));
      label.append(box,copy);
      fragment.append(label);
    }
    $("rescueList").append(fragment);
    refresh();
  }
  function download(text,name) {
    const link = node("a");
    link.href = URL.createObjectURL(new Blob([text],{type:"application/json"}));
    link.download = "spoilerlock-watchlist-"+name+".private.json";
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(()=>URL.revokeObjectURL(link.href),10000);
  }
  async function check(callback) {
    if (busy || panel.hidden) return;
    busy = true;
    refresh();
    try {
      const data = await chrome.storage.local.get(R.names);
      if (panel.hidden || !Object.hasOwn(data,"watchList") || JSON.stringify(data.watchList) !== preview)
        throw Error("片单已变化，请重新读取。");
      await callback(data);
    } catch (err) {
      message(err.message || "读取失败，请重试。");
    } finally {
      busy = false;
      refresh();
    }
  }
  $("retryList").onclick = () => location.reload();
  $("saveSelected").onclick = () => check(data=>{
    const {text,skipped} = R.extract(data,chosen());
    const warning = skipped ? skipped+" 组评分笔记、便签或屏蔽词无效，将跳过。" : "";
    if (!confirm("备份含所选作品的私人观看记录、前情便签（包括已隐藏的内容）和屏蔽词。"+warning+"仅供本人使用，继续导出？")) return;
    download(text,"selected");
    message("已请求下载所选备份。本机记录未改变。");
  });
  $("saveOriginal").onclick = () => check(data=>{
    download(R.copy(data),"recovery");
    message("请确认副本已保存。要恢复片单，请点「核对副本并恢复」，选择刚保存的文件。");
  });
  $("verifyOriginal").onclick = () => $("rescueFile").click();
  $("rescueFile").onchange = () => {
    const file = $("rescueFile").files[0];
    $("rescueFile").value = "";
    if (!file) return;
    check(async data=>{
      const expected = R.copy(data);
      if (file.size !== new Blob([expected]).size || await file.text() !== expected)
        throw Error("副本与当前记录不一致。未写入，请重新保存原始副本并选择同一文件。");
      const indices = chosen();
      const {patch,skipped} = R.extract(data,indices);
      const before = await R.fingerprint(expected);
      const kept = patch.watchList.length;
      const what = kept ? "保留所选 "+kept+" 部作品" : "创建空片单";
      const warning = skipped ? skipped+" 组评分笔记、便签或屏蔽词无效，将跳过。" : "";
      if (panel.hidden || !confirm("副本核对一致。确认"+what+"？"+warning+"未选记录将从本机片单移除，原件仅保留在你的文件里。自动记录、刷新和提醒默认关闭。")) return;
      await commit({type:"recover",indices,before});
      notify("已恢复 "+kept+" 部作品。请检查进度并按需开启自动记录和提醒。");
    });
  };
  return {show,close};
})();
