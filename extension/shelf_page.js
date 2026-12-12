"use strict";
const $ = id => document.getElementById(id);
const {episode, stats, clock, link} = WatchShelf;
let rows = [], filter = "all", editing = null;
const policies = {protect:"保护优先", balanced:"平衡", off:"基础"};
const notify = text => { $("notice").textContent = text; };
function node(tag, text, cls) {
  const element = document.createElement(tag);
  if (text) element.textContent = text;
  if (cls) element.className = cls;
  return element;
}
function card(row) {
  const ep = episode(row), {completed, highest} = stats(row);
  const article = node("article");
  const num = node("div","EP","num");
  num.append(node("b",String(ep.number).padStart(2,"0")));
  const info = node("div");
  info.append(node("h2",row.title), node("small", [
    row.active ? "记录中" : "已暂停", policies[row.policy] || "跟随全局", "最远第 " + highest + " 集"
  ].join(" · ")));
  const meter = node("div", "", "meter");
  if (row.total) {
    const bar = node("progress");
    bar.setAttribute("aria-label","看完集数");
    bar.max = row.total;
    bar.value = completed;
    meter.append(bar);
  }
  meter.append(node("small",`已看完 ${completed} / ${row.total || "?"} 集 · 上次 ${clock(ep.at)}`));
  const actions = node("div","","row buttons");
  const resume = node("a",ep.done ? "重看本集" : "继续观看");
  resume.href = link(ep,ep.done);
  resume.target = "_blank";
  resume.rel = "noreferrer";
  const manage = node("button","管理");
  manage.onclick = () => openEditor(row);
  actions.append(resume,manage);
  article.append(num,info,meter,actions);
  return article;
}
function render() {
  const first = rows[0];
  $("empty").hidden = !!first;
  $("manage").hidden = !first;
  $("export").disabled = !first;
  if (first) {
    const ep = episode(first);
    $("kicker").textContent = "最近观看　/　" + (first.active ? "本机记录" : "记录已暂停");
    $("headline").textContent = first.title;
    $("detail").textContent = `第 ${ep.number} 集　·　上次 ${clock(ep.at)}　·　最远 ${clock(ep.peak)}`;
    $("continue").href = link(ep,ep.done);
    $("continue").textContent = ep.done ? "▶　重看本集" : "▶　继续观看";
    $("manage").onclick = () => openEditor(first);
  } else {
    $("kicker").textContent = "本机追番";
    $("headline").textContent = "从喜欢的第一部开始";
    $("detail").textContent = "打开 B 站正片，展开页面下角的护盾，点击「加入追番」。";
    $("continue").href = "https://www.bilibili.com/anime/";
    $("continue").textContent = "去 B 站找番 ↗";
  }
  const search = $("search").value.trim().toLowerCase();
  const visible = rows.filter(row => row.title.toLowerCase().includes(search) &&
    (filter === "all" || (filter === "paused" ? !row.active :
      filter === "done" ? stats(row).finished : row.active && !stats(row).finished)));
  $("cards").replaceChildren(...visible.map(card));
  if (!visible.length && first) $("cards").append(node("p","没有符合条件的作品。"));
  $("tabs").firstElementChild.textContent = "全部 " + rows.length;
}

function fields(row, ep) {
  const {title,total,policy,active} = row;
  return {title,total,policy,active,at:ep.at,peak:ep.peak,done:ep.done};
}
function selectEpisode() {
  const ep = episode(editing,Number($("ep").value));
  $("at").value = clock(ep.at);
  $("peak").value = clock(ep.peak);
  $("done").checked = ep.done;
  $("replay").href = link(ep,true);
  $("resume").href = link(ep);
  $("error").textContent = "";
}
function openEditor(row) {
  editing = row;
  $("title").value = row.title;
  $("total").value = row.total;
  $("total").disabled = row.key.startsWith("pack:");
  $("active").checked = row.active;
  $("policy").value = row.policy;
  $("ep").replaceChildren(...[...row.episodes].sort((a,b) => a.number-b.number)
    .map(e => new Option("第 " + e.number + " 集" + (e.done ? " ✓" : ""),String(e.number))));
  $("ep").value = row.latest;
  selectEpisode();
  $("editor").showModal();
}
function seconds(id) {
  const match = /^(\d{1,5})[:：]([0-5]\d)$/.exec($(id).value.trim());
  if (!match) throw Error("请用分:秒填写位置，例如 12:05");
  return Number(match[1])*60 + Number(match[2]);
}
async function commit(payload) {
  const result = await chrome.runtime.sendMessage({type:"WATCH_LIST",payload});
  if (!result?.ok) throw Error(result?.error || "修改失败，请重试");
  return result;
}
$("editForm").onsubmit = async event => {
  event.preventDefault();
  const number = Number($("ep").value);
  const before = fields(editing,episode(editing,number));
  $("save").disabled = true;
  try {
    await commit({type:"edit",key:editing.key,number,before,title:$("title").value.trim(),
      total:$("total").valueAsNumber,policy:$("policy").value,active:$("active").checked,
      at:seconds("at"),peak:seconds("peak"),done:$("done").checked});
    $("editor").close();
    notify("修改已保存到本机。");
  } catch (err) { $("error").textContent = err.message; }
  finally { $("save").disabled = false; }
};
$("remove").onclick = async () => {
  if (!confirm("移出《" + editing.title + "》并删除本机所有分集记录和作品偏好？")) return;
  try {
    await commit({type:"remove",key:editing.key});
    $("editor").close();
    notify("已移出追番并停止记录。");
  } catch (err) { $("error").textContent = err.message; }
};
$("close").onclick = () => $("editor").close();
$("ep").onchange = selectEpisode;
$("tabs").onclick = event => {
  if (!event.target.dataset.filter) return;
  filter = event.target.dataset.filter;
  for (const button of $("tabs").children) button.setAttribute("aria-pressed",String(button === event.target));
  render();
};
$("search").oninput = render;
$("export").onclick = () => {
  if (!confirm("备份含作品名、分集播放进度、偏好和续看路径，仅供个人使用。继续导出？")) return;
  const blob = new Blob([JSON.stringify({format:WatchShelf.format,rows})],{type:"application/json"});
  const a = node("a");
  a.href = URL.createObjectURL(blob);
  a.download = "spoilerlock-watchlist.private.json";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href),10000);
};
$("import").onclick = () => $("file").click();
$("file").onchange = async () => {
  const file = $("file").files[0];
  if (!file) return;
  try {
    if (file.size > WatchShelf.maxBytes + 100) throw Error("文件过大");
    const text = await file.text();
    const incoming = WatchShelf.parse(text);
    if (!confirm(`读取到 ${incoming.length} 部作品。将跳过已有作品，新导入的作品默认暂停记录。继续？`)) return;
    const {added} = await commit({type:"restore",text});
    notify(`已导入 ${added} 部作品，跳过 ${incoming.length-added} 部。可在管理进度中开启自动记录。`);
  } catch (err) { notify("导入失败，请检查备份文件。" + (err instanceof SyntaxError ? "" : err.message)); }
  finally { $("file").value = ""; }
};

function load(value) {
  try { rows = WatchShelf.validate(value); render(); }
  catch { notify("无法读取追番记录，请检查本地数据。"); }
}
chrome.storage.onChanged.addListener((changes,area) => {
  if (area === "local" && changes.watchList) load(changes.watchList.newValue || []);
});
chrome.storage.local.get({watchList:[]}).then(data => load(data.watchList));
