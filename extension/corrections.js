"use strict";
const label = kind => kind === "fp" ? "误拦" : "漏拦";

function formatAnonymizedStats(rows, title = "全部作品 · 全部类型") {
  const groups = new Map();
  let fpTotal = 0;
  let fnTotal = 0;
  for (const row of rows || []) {
    const work = String(row?.work || "未命名");
    const current = groups.get(work) || {fp:0, fn:0};
    if (row?.kind === "fp") {
      current.fp++;
      fpTotal++;
    } else {
      current.fn++;
      fnTotal++;
    }
    groups.set(work, current);
  }
  const lines = [
    "SpoilerLock 纠错脱敏统计",
    `筛选范围：${title}`,
    `总计：${(rows || []).length} 条（误拦 ${fpTotal} 条 · 漏拦 ${fnTotal} 条）`,
  ];
  for (const work of Array.from(groups.keys()).sort()) {
    const {fp, fn} = groups.get(work);
    lines.push(`- ${work}：共 ${fp + fn} 条（误拦 ${fp} · 漏拦 ${fn}）`);
  }
  return lines.join("\n");
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = { formatAnonymizedStats };
}

if (typeof document !== "undefined") {
const $ = id => document.getElementById(id);
const tab = Number(new URLSearchParams(location.search).get("tab"));
const statusText = text => { $("status").textContent = text; };
const time = ms => Math.floor(ms / 60000) + ":" + ((ms % 60000) / 1000).toFixed(3).padStart(6, "0");
const read = async () => (await chrome.storage.local.get({corrections:[]})).corrections;
const key = row => JSON.stringify([row.work, row.episode, row.position_ms, row.text]);
const sensitive = value => /@|https?[:/]|www\.|微信|加群|qq群|群号|手机号|\d{6}|[\p{Cc}\p{Cf}]/iu.test(value.normalize("NFKC"));
let selected = null;
let revision = 0;

function entry(title, action, click) {
  const line = document.createElement("div");
  line.className = "entry row";
  const text = document.createElement("span");
  text.textContent = title;
  const button = document.createElement("button");
  button.textContent = action;
  button.onclick = click;
  line.append(text, button);
  return line;
}

const savedStatus = text => { $("savedStatus").textContent = text; };
let savedRows = [];
let opened = null;

function showOriginal(row, line, button) {
  const closing = opened?.button === button;
  hide();
  if (closing) return;
  const original = document.createElement("p");
  original.className = "original";
  original.dir = "auto";
  original.textContent = row.text;
  button.setAttribute("aria-expanded", "true");
  button.textContent = "收起原文";
  line.append(original);
  opened = {button, original};
  line.scrollIntoView({block:"nearest"});
}

function savedEntry(row) {
  const episode = row.episode ? "第 " + row.episode + " 集" : "集号未知";
  const line = entry(`${row.work} · ${episode} · ${time(row.position_ms)} · ${label(row.kind)}`,
    "查看原文", event => showOriginal(row, line, event.currentTarget));
  line.querySelector("button").setAttribute("aria-expanded", "false");
  const remove = document.createElement("button");
  remove.className = "remove";
  remove.textContent = "删除";
  remove.onclick = () => removeRows([row], row.work + " · " + episode + " · " + time(row.position_ms));
  line.append(remove);
  return line;
}

function renderSaved(rows) {
  savedRows = rows;
  const work = $("byWork").value;
  const works = new Set(rows.map(r => r.work));
  // Never expand an empty selection to all works after deletion in another tab.
  if (work) works.add(work);
  $("byWork").replaceChildren(new Option("全部作品", ""),
    ...Array.from(works).sort().map(w => new Option(w, w)));
  $("byWork").value = work;
  const fp = rows.filter(r => r.kind === "fp").length;
  $("total").textContent = `已保存 ${rows.length} 条`;
  $("breakdown").textContent = `误拦 ${fp} 条 · 漏拦 ${rows.length - fp} 条`;
  renderSelection();
}

function selection(rows, {work, kind}) {
  return rows.filter(r => (!work || work === r.work) && (!kind || kind === r.kind));
}

function scope() {
  const work = $("byWork").value, kind = $("byKind").value;
  return {work, kind, title:(work ? "作品 " + work : "全部作品") + " · " + (kind ? label(kind) : "全部类型")};
}

function renderSelection() {
  if (opened) hide();
  const filter = scope();
  const rows = selection(savedRows, filter);
  const size = rows.length;
  $("resetFilters").disabled = !filter.work && !filter.kind;
  $("clear").disabled = $("export").disabled = $("copyStats").disabled = !size;
  $("summary").textContent = !savedRows.length ? "暂无已保存的记录。" :
    size ? `当前显示 ${size} 条，共 ${savedRows.length} 条` : "没有符合筛选条件的记录。";
  $("export").textContent = `导出 ${size} 条原文为 JSON`;
  $("clear").textContent = `删除 ${size} 条`;
  $("saved").replaceChildren(...rows.reverse().map(savedEntry));
}

function filterChanged() {
  savedStatus("");
  renderSaved(savedRows);
  $("saved").scrollTop = 0;
}
$("byWork").onchange = $("byKind").onchange = filterChanged;
$("resetFilters").onclick = () => {
  $("byWork").value = $("byKind").value = "";
  filterChanged();
};

// Serialize writes across extension pages. Changes to the affected rows invalidate
// the confirmation, so a concurrent save cannot silently join an export or deletion.
async function update(transform, success, report = statusText) {
  try {
    const changed = await navigator.locks.request("spoilerlock-corrections", async () => {
      const rows = transform(await read());
      if (!rows) return false;
      await chrome.storage.local.set({corrections:rows.slice(-500)});
      return true;
    });
    report(changed ? success : "记录已变化，请核对列表后重试。");
  } catch {
    report("写入失败，请检查扩展存储空间。");
  }
}

const matches = (a, b) => JSON.stringify(a) === JSON.stringify(b);

function removeRows(rows, title, filter) {
  if (!rows.length || !confirm(`删除「${title}」的 ${rows.length} 条纠错记录？删除后无法恢复。`)) return;
  const keys = new Set(rows.map(key));
  update(current => {
    const affected = filter ? selection(current, filter) : current.filter(r => keys.has(key(r)));
    if (!matches(rows, affected)) return null;
    const removed = new Set(affected);
    return current.filter(r => !removed.has(r));
  }, `已删除 ${rows.length} 条记录。`, savedStatus);
}

function hide() {
  if (opened) {
    opened.original.remove();
    opened.button.textContent = "查看原文";
    opened.button.setAttribute("aria-expanded", "false");
    opened = null;
  }
  revision++;
  selected = null;
  $("text").textContent = "";
  $("preview").hidden = true;
}

async function request(id) {
  try {
    return await chrome.tabs.sendMessage(tab, {type:"RECENT_DECISIONS", id});
  } catch {
    return null;
  }
}

async function preview(id) {
  hide();
  const token = revision;
  const row = await request(id);
  if (token !== revision) return;
  if (!row) return statusText("进度或页面已变化，请刷新列表。");
  selected = row;
  $("text").textContent = time(row.position_ms) + "  " + row.text;
  $("save").textContent = "确认" + label(row.kind) + "并保存原文";
  $("preview").hidden = false;
  $("preview").scrollIntoView({block:"nearest"});
  statusText("");
}

async function refresh() {
  hide();
  $("recent").replaceChildren();
  const token = revision;
  const result = await request();
  if (token !== revision) return;
  if (!result?.available) return statusText("请在通用模式开启逐条纠错，刷新播放页，再从护盾进入。");
  const rows = result.rows.filter(row => row.kind === $("kind").value);
  statusText(rows.length ? "列表仅显示时间。点开单条会显示原文，可能含剧透。" : "这个时间段暂无此类已完成检测的弹幕。");
  rows.forEach((r,i) => $("recent").append(entry(
    time(r.position_ms) + "  ·  #" + (i + 1), "查看原文", () => preview(r.id))));
}

$("save").onclick = async () => {
  const work = $("work").value.trim().normalize("NFKC");
  if (!/^[\p{L}\p{N}_-]{1,32}$/u.test(work) || sensitive(work)) return statusText("请用 1 至 32 个字母、汉字、短数字、横线或下划线作为代号。");
  const token = revision;
  const row = await request(selected?.id);
  if (token !== revision) return;
  if (!selected || !row || row.id !== selected.id) {
    hide();
    return statusText("弹幕已离开当前窗口，请刷新列表。");
  }
  if (!row.text || sensitive(row.text) || Array.from(row.text).length > 96) {
    return statusText("含疑似联系方式、控制字符或超过 96 字，未保存。");
  }
  const {kind, text, episode, position_ms, risk_mode, mode} = row;
  const saved = {work, kind, text, episode, position_ms, risk_mode, mode};
  hide();
  await update(rows => [...rows.filter(r => key(r) !== key(saved)), saved], "已保存到本机，可在下方导出复核。");
};

$("export").onclick = async () => {
  const filter = scope();
  const rows = selection(savedRows, filter);
  if (!rows.length || !confirm(`导出「${filter.title}」的 ${rows.length} 条弹幕原文？仅供本地复核，请勿上传。`)) return;
  try {
    await navigator.locks.request("spoilerlock-corrections", async () => {
      if (!matches(rows, selection(await read(), filter))) {
        return savedStatus("记录已变化，请核对列表后重试。");
      }
      const link = document.createElement("a");
      const body = JSON.stringify({format:"spoilerlock-corrections-v1", rows}, null, 2);
      link.href = URL.createObjectURL(new Blob([body], {type:"application/json"}));
      link.download = "spoilerlock-corrections.private.json";
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(link.href), 10000);
      savedStatus(`已请求导出 ${rows.length} 条记录。`);
    });
  } catch {
    savedStatus("导出失败，请重试。");
  }
};
$("copyStats").onclick = async () => {
  const filter = scope();
  const rows = selection(savedRows, filter);
  if (!rows.length) return;
  try {
    await navigator.clipboard.writeText(formatAnonymizedStats(rows, filter.title));
    savedStatus(`已复制 ${rows.length} 条记录的脱敏统计（不含任何弹幕原文）。`);
  } catch {
    savedStatus("复制失败，请检查剪贴板权限。");
  }
};
$("clear").onclick = () => {
  const filter = scope();
  removeRows(selection(savedRows, filter), filter.title, filter);
};
$("hide").onclick = hide;
$("refresh").onclick = $("kind").onchange = refresh;
document.addEventListener("visibilitychange", () => { if (document.hidden) hide(); });
document.addEventListener("keydown", event => { if (event.key === "Escape") hide(); });
chrome.storage.onChanged.addListener((changes, area) => {
  if (area !== "local") return;
  if (changes.corrections) renderSaved(changes.corrections.newValue || []);
  if (changes.collectCorrections || changes.enabled) hide();
});
read().then(renderSaved).catch(() => savedStatus("读取失败，请重新打开本页。"));
if (tab > 0) {
  $("review").hidden = false;
  refresh();
}
}
