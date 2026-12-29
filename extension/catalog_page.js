"use strict";
const catalog = $("catalog");
let index = [], target = null, selectedItem = null, request = null, bindingBefore = 0, saving = false, dialogToken = 0;
const statusText = message => { $("catalogStatus").textContent = message; };
const isPending = r => r && WatchShelf.pending(r);
const pendingKey = item => "bgm:"+item.id;
const subtitle = item => [item.original !== item.title && item.original,item.start?.slice(0,4),
  item.eps && item.eps+" 集","Bangumi #"+item.id].filter(Boolean).join(" · ");
const lookupIndex = id => index.find(entry => entry.item.id === id)?.item;
function scheduleHint(item,today) {
  if (!item) return null;
  const entry = index.find(e => e.item.id === item.id);
  return AnimeCatalog.suggestion(item,today,entry?.premiere,entry?.once);
}
const catalogReady = fetch("assets/anime_index.json").then(res => res.json()).then(data => {
  index = Array.isArray(data?.items) ? AnimeCatalog.index(data.items) : [];
  return data.sha256;
}).catch(() => { index = []; });

function cancelLookup() {
  request?.abort();
  request = null;
  if (!saving) {
    $("fetchSubject").disabled = $("lookup").disabled = $("applySubject").disabled = $("unbind").disabled = false;
  }
}
function showMatches(items,kind) {
  $("matches").replaceChildren();
  statusText(items.length ? kind+" · "+items.length+" 个候选，请选择对应的季" : kind+"未找到，试试其他名称或条目 ID。");
  for (const item of items) {
    const button = node("button");
    button.append(node("strong",item.title),node("small",subtitle(item)));
    button.onclick = () => {
      cancelLookup();
      $("attach").value = "";
      const saved = [sources[target?.key],sources[pendingKey(item)]].find(s => s?.id === item.id);
      chooseSubject(saved?.id === item.id && saved.checked ? saved : item);
      statusText("已选择《"+item.title+"》，可以联网补全分集日期。");
    };
    $("matches").append(button);
  }
}
function localSearch() {
  cancelLookup();
  $("selectedItem").hidden = true;
  selectedItem = null;
  const query = $("query").value.trim();
  if (!query) {
    $("matches").replaceChildren();
    statusText(index.length ? "本地可搜索 "+index.length.toLocaleString()+" 部动画，支持中日文和英文别名。" :
      "本地索引不可用，可尝试联网搜索。");
  } else showMatches(AnimeCatalog.search(index,query),"本地搜索");
}
function chosenKey() {
  if (target && !isPending(target)) return target.key;
  if ($("attach").value) return $("attach").value;
  return selectedItem ? pendingKey(selectedItem) : "";
}
function updateBinding() {
  if (!selectedItem) return;
  const key = chosenKey();
  const row = rows.find(r => r.key === key);
  bindingBefore = sources[key]?.id || 0;
  const canFill = selectedItem.eps && !row?.total && !key.startsWith("pack:") &&
    (!row || selectedItem.eps >= stats(row).highest);
  $("fillBox").hidden = !canFill;
  $("fillTotal").checked = !!canFill && (!row || isPending(row));
  $("applySubject").textContent = !row ? "加入待看" : isPending(row) ? "保存资料" : "确认关联";
  $("unbind").hidden = !target || isPending(target) || !bindingBefore;
  updateAttachHint();
}
function updateAttachHint() {
  const waiting = isPending(target);
  const picked = rows.find(r => r.key === $("attach").value);
  const message = picked ? `将关联《${picked.title}》第 ${picked.latest} 集的本机记录。请核对作品、季度和集序。` :
    !waiting ? "" : $("attachBox").hidden ?
      "还没有本机播放记录。在 B 站打开正片，点护盾中的「加入追番」，再回到这里选择记录。" :
      "选择下方对应的播放记录，核对季度和集序后确认关联。未选择时只保留待看资料。";
  $("attachHint").hidden = !message;
  $("attachHint").textContent = message;
}
function refreshAttach() {
  if (!catalog.open || !selectedItem || $("selectedItem").hidden || target && !isPending(target)) return;
  const records = rows.filter(r => !isPending(r));
  $("attachBox").hidden = !records.length;
  const select = $("attach"), previous = select.value;
  const options = [[isPending(target) ? "仅保存资料，不关联进度" : "仅加入待看，不关联进度",""],
    ...records.map(r => [r.title+" · "+r.key,r.key])];
  // Keep an explicit choice and any unsaved total checkbox during ordinary playback ticks.
  if (options.length !== select.length || options.some(([text,key],i) =>
    select[i].value !== key || select[i].text !== text)) {
    select.replaceChildren(...options.map(([text,key]) => new Option(text,key)));
    if (records.some(r => r.key === previous)) select.value = previous;
    else if (previous) {
      updateBinding();
      statusText("所选记录已移除，请重新选择。");
    }
  }
  updateAttachHint();
}
function chooseSubject(item) {
  selectedItem = item;
  $("matches").replaceChildren();
  $("selectedItem").hidden = false;
  $("subjectTitle").textContent = item.title;
  $("subjectInfo").textContent = subtitle(item)+(item.checked ? " · 更新于 "+item.checked : "");
  const hint = scheduleHint(item,dateKey(new Date()));
  $("suggested").textContent = hint?.next ? "原始放送 · "+hint.next.day+" · "+episodeText(hint.next)+"，日期仅供参考。" :
    hint?.once ? "单次特别放送 · "+dateKey(hint.date)+" "+hint.time+"（本机时间）。" :
    hint?.opening ? "首播 "+hint.opening.day+" "+hint.opening.time+"，次周起每"+weekday(hint.date)+" "+hint.time+"（本机时间）。" :
    hint?.startOnly ? "开播参考 · "+dateKey(hint.date)+"，请核对更新日和平台时间。" :
    hint ? "原始周播参考 · "+dateKey(hint.date)+" "+weekday(hint.date)+" "+hint.time+"（本机时间），可在排期中调整。" :
    "暂无可用的后续放送日期，可自行设置每周排期。";
  const hasMedia = Number.isInteger(item.media) && item.media > 0 && item.media < 1e9;
  $("media").hidden = !hasMedia;
  if (hasMedia) $("media").href = "https://www.bilibili.com/bangumi/media/md"+item.media+"/";
  $("attachBox").hidden = true;
  refreshAttach();
  updateBinding();
}
async function openCatalog(row = null) {
  cancelLookup();
  const ticket = ++dialogToken;
  target = row;
  selectedItem = null;
  bindingBefore = 0;
  $("targetLabel").textContent = row ? (isPending(row) ? "待看 · " : "为此播放记录补全 · ")+row.title :
    "先加入待看，开始观看后再关联播放记录。";
  $("catalogTitle").textContent = row ? "番剧资料" : "搜番追番";
  $("query").value = row?.title || "";
  $("attach").replaceChildren();
  $("query").disabled = $("lookup").hidden = !!isPending(row);
  $("selectedItem").hidden = true;
  $("media").hidden = true;
  $("fillTotal").checked = false;
  $("unbind").hidden = true;
  $("matches").replaceChildren();
  statusText("加载本地索引…");
  if (!catalog.open) catalog.showModal();
  await catalogReady;
  if (!catalog.open || ticket !== dialogToken || target !== row) return;
  const id = isPending(row) ? Number(row.key.slice(4)) : 0;
  let saved = sources[row?.key] || (id ? lookupIndex(id) : null);
  if (!saved && id) {
    try { saved = AnimeCatalog.source({id,title:row.title}); }
    catch { saved = null; }
  }
  if (saved) {
    chooseSubject(saved);
    statusText(isPending(row) ? "待看资料已保存在本机。" : "修改搜索词可更换关联。");
  } else localSearch();
}
async function network(detail) {
  const q = $("query").value.trim();
  if (detail && !selectedItem) return statusText("请先选择一部作品。");
  if (!detail && !q) return statusText("请输入作品名。");
  cancelLookup();
  const ticket = dialogToken;
  const task = request = new AbortController();
  const item = selectedItem;
  $("fetchSubject").disabled = $("lookup").disabled = $("applySubject").disabled = true;
  statusText("等待授权并查询 Bangumi…");
  let timer;
  try {
    const granted = await chrome.permissions.request({origins:[AnimeCatalog.origin+"/*"]});
    if (request !== task || ticket !== dialogToken) return;
    if (!granted) return statusText("未获联网权限，仍可使用本地资料。");
    timer = setTimeout(() => task.abort(),15000);
    if (detail) {
      const enriched = await AnimeCatalog.details(item,dateKey(new Date()),task.signal);
      if (request !== task || ticket !== dialogToken) return;
      chooseSubject(enriched);
      statusText("已补全资料，确认保存后生效。原始放送日期不代表 B 站已上线。");
    } else {
      const matches = await AnimeCatalog.online(q,index,task.signal);
      if (request !== task || ticket !== dialogToken) return;
      selectedItem = null;
      $("selectedItem").hidden = true;
      showMatches(matches,"Bangumi 搜索");
    }
  } catch (err) {
    if (request === task && ticket === dialogToken)
      statusText((task.signal.aborted ? "查询超时" : "查询失败 · "+err.message)+"。已保留本地资料。");
  } finally {
    clearTimeout(timer);
    if (request === task) cancelLookup();
  }
}
$("discover").onclick = () => openCatalog();
$("query").oninput = localSearch;
$("attach").onchange = updateBinding;
$("lookup").onclick = () => network(false);
$("fetchSubject").onclick = () => network(true);
$("exitCatalog").onclick = () => catalog.close();
catalog.onclose = () => { dialogToken++; cancelLookup(); };
$("applySubject").onclick = async () => {
  if (saving || !selectedItem || $("applySubject").disabled) return;
  const key = chosenKey(), source = selectedItem;
  if (!key) return;
  const merge = key !== pendingKey(source) && rows.some(r => r.key === pendingKey(source));
  if ((merge || (bindingBefore && bindingBefore !== source.id)) &&
      !confirm("确认关联《"+source.title+"》？会替换原关联并合并同条目的待看记录，优先保留已有播放记录的排期。")) return;
  const ticket = dialogToken, fromKey = target?.key, hadTarget = !!target;
  saving = true;
  catalog.inert = true;
  $("applySubject").disabled = $("unbind").disabled = $("lookup").disabled = $("fetchSubject").disabled = true;
  try {
    await commit({type:"bind",key,source,before:bindingBefore,merge,from:fromKey,fillTotal:$("fillTotal").checked});
    if (ticket !== dialogToken) return;
    catalog.close();
    $("search").value = "";
    $("tabs").firstElementChild.click();
    if (key === pendingKey(source) && !hadTarget) offerPending(source);
    else if (key !== pendingKey(source)) {
      notify("已关联《"+source.title+"》的本机播放记录。");
      if (!statuses[key] && $("assistantView").hidden)
        $("notice").append(actionButton("查看回顾",() => openWatchAssistant(key)));
    } else notify("已保存《"+source.title+"》的资料，仍为待看。");
  } catch (err) {
    if (ticket === dialogToken) statusText(err.message);
  } finally {
    saving = false;
    catalog.inert = false;
    if (!request)
      $("fetchSubject").disabled = $("lookup").disabled = $("applySubject").disabled = $("unbind").disabled = false;
  }
};
$("unbind").onclick = async () => {
  if (saving || !target || isPending(target) || !bindingBefore || $("unbind").disabled) return;
  if (!confirm("清除本机关联与放送资料？已填写的总集数、手动排期和播放进度会保留。")) return;
  const ticket = dialogToken, key = target.key, before = bindingBefore;
  saving = true;
  catalog.inert = true;
  $("applySubject").disabled = $("unbind").disabled = $("lookup").disabled = $("fetchSubject").disabled = true;
  try {
    await commit({type:"unbind",key,before});
    if (ticket !== dialogToken) return;
    catalog.close();
    notify("已解除关联。");
  } catch (err) {
    if (ticket === dialogToken) statusText(err.message);
  } finally {
    saving = false;
    catalog.inert = false;
    if (!request)
      $("fetchSubject").disabled = $("lookup").disabled = $("applySubject").disabled = $("unbind").disabled = false;
  }
};
