"use strict";
const catalog = $("catalog");
let index = [], target = null, selectedItem = null, request = null, bindingBefore = 0;
const statusText = message => { $("catalogStatus").textContent = message; };
const isPending = r => r && WatchShelf.pending(r);
const pendingKey = item => "bgm:"+item.id;
const subtitle = item => [item.original !== item.title && item.original,item.start?.slice(0,4),
  item.eps && item.eps+" 集","Bangumi #"+item.id].filter(Boolean).join(" · ");
const lookupIndex = id => index.find(entry => entry.item.id === id)?.item;
const catalogReady = fetch("assets/anime_index.json").then(res => res.json()).then(data => {
  index = AnimeCatalog.index(data.items);
}).catch(() => { index = []; });

function cancelLookup() {
  request?.abort();
  request = null;
  $("fetchSubject").disabled = $("lookup").disabled = $("applySubject").disabled = false;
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
  return target && !isPending(target) ? target.key : $("attach").value || pendingKey(selectedItem);
}
function updateBinding() {
  const key = chosenKey();
  const row = rows.find(r => r.key === key);
  bindingBefore = sources[key]?.id || 0;
  const canFill = selectedItem.eps && !row?.total && !key.startsWith("pack:") &&
    (!row || selectedItem.eps >= stats(row).highest);
  $("fillBox").hidden = !canFill;
  $("fillTotal").checked = !!canFill && (!row || isPending(row));
  $("applySubject").textContent = !row ? "加入待看" : isPending(row) ? "保存资料" : "确认关联";
  $("unbind").hidden = !target || isPending(target) || !bindingBefore;
}
function chooseSubject(item) {
  selectedItem = item;
  $("matches").replaceChildren();
  $("selectedItem").hidden = false;
  $("subjectTitle").textContent = item.title;
  $("subjectInfo").textContent = subtitle(item)+(item.checked ? " · 更新于 "+item.checked : "");
  const hint = AnimeCatalog.suggestion(item,dateKey(new Date()));
  $("suggested").textContent = hint?.next ? "原始放送 · "+hint.next.day+" · "+episodeText(hint.next)+"，日期仅供参考。" :
    hint ? "原始周播参考 · "+weekday(hint.date)+" "+hint.time+"（本机时间），可在排期中调整。" :
    "暂无可用的后续放送日期，可自行设置每周排期。";
  $("media").hidden = !item.media;
  if (item.media) $("media").href = "https://www.bilibili.com/bangumi/media/md"+item.media+"/";
  const records = rows.filter(r => !WatchShelf.pending(r));
  $("attachBox").hidden = (target && !isPending(target)) || !records.length;
  const previous = $("attach").value;
  $("attach").replaceChildren(new Option("仅加入待看，不关联进度",""),
    ...records.map(r => new Option(r.title+" · "+r.key,r.key)));
  if (records.some(r => r.key === previous)) $("attach").value = previous;
  updateBinding();
}
async function openCatalog(row = null) {
  target = row;
  $("targetLabel").textContent = row ? (isPending(row) ? "待看 · " : "为此播放记录补全 · ")+row.title :
    "先加入待看，开始观看后再关联播放记录。";
  $("catalogTitle").textContent = row ? "番剧资料" : "搜番追番";
  $("query").value = row?.title || "";
  $("attach").replaceChildren();
  $("query").disabled = $("lookup").hidden = !!isPending(row);
  $("selectedItem").hidden = true;
  $("matches").replaceChildren();
  statusText("加载本地索引…");
  catalog.showModal();
  await catalogReady;
  if (!catalog.open || target !== row) return;
  const id = isPending(row) ? Number(row.key.slice(4)) : 0;
  const saved = sources[row?.key] || (id && (lookupIndex(id) || AnimeCatalog.source({id,title:row.title})));
  if (saved) {
    chooseSubject(saved);
    statusText(isPending(row) ? "可关联已有的播放记录。请核对作品与季数。" : "修改搜索词可更换关联。");
  } else localSearch();
}
async function network(detail) {
  const q = $("query").value.trim();
  if (!detail && !q) return statusText("请输入作品名。");
  cancelLookup();
  const task = request = new AbortController();
  const item = selectedItem;
  $("fetchSubject").disabled = $("lookup").disabled = $("applySubject").disabled = true;
  statusText("等待授权并查询 Bangumi…");
  let timer;
  try {
    const granted = await chrome.permissions.request({origins:[AnimeCatalog.origin+"/*"]});
    if (request !== task) return;
    if (!granted) return statusText("未获联网权限，仍可使用本地资料。");
    timer = setTimeout(() => task.abort(),15000);
    if (detail) {
      const enriched = await AnimeCatalog.details(item,dateKey(new Date()),task.signal);
      if (request !== task) return;
      chooseSubject(enriched);
      statusText("已补全资料，确认保存后生效。原始放送日期不代表 B 站已上线。");
    } else {
      const matches = await AnimeCatalog.online(q,index,task.signal);
      if (request !== task) return;
      $("selectedItem").hidden = true;
      showMatches(matches,"Bangumi 搜索");
    }
  } catch (err) {
    if (request === task) statusText((task.signal.aborted ? "查询超时" : "查询失败 · "+err.message)+"。已保留本地资料。");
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
catalog.onclose = cancelLookup;
$("applySubject").onclick = async () => {
  if (!selectedItem) return;
  const key = chosenKey(), source = selectedItem;
  const merge = key !== pendingKey(source) && rows.some(r => r.key === pendingKey(source));
  if ((merge || (bindingBefore && bindingBefore !== source.id)) &&
      !confirm("确认关联《"+source.title+"》？会替换原关联并合并同条目的待看记录，优先保留已有播放记录的排期。")) return;
  $("applySubject").disabled = true;
  try {
    await commit({type:"bind",key,source,before:bindingBefore,merge,from:target?.key,fillTotal:$("fillTotal").checked});
    catalog.close();
    $("search").value = "";
    $("tabs").firstElementChild.click();
    notify("已保存《"+source.title+"》。可在追番日历中核对日期或设置提醒。");
  } catch (err) { statusText(err.message); }
  finally { $("applySubject").disabled = false; }
};
$("unbind").onclick = async () => {
  if (!target) return;
  if (!confirm("清除本机关联与放送资料？已填写的总集数、手动排期和播放进度会保留。")) return;
  $("unbind").disabled = true;
  try {
    await commit({type:"unbind",key:target.key,before:bindingBefore});
    catalog.close();
    notify("已解除关联。");
  } catch (err) { statusText(err.message); }
  finally { $("unbind").disabled = false; }
};
