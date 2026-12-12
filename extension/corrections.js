"use strict";
const $ = id => document.getElementById(id);
const tab = Number(new URLSearchParams(location.search).get("tab"));
const statusText = text => { $("status").textContent = text; };
const label = kind => kind === "fp" ? "误拦" : "漏拦";
const time = ms => Math.floor(ms / 60000) + ":" + ((ms % 60000) / 1000).toFixed(3).padStart(6, "0");
const read = async () => (await chrome.storage.local.get({corrections:[]})).corrections;
const key = row => JSON.stringify([row.work, row.episode, row.position_ms, row.text]);
const sensitive = value => /@|https?[:/]|www\.|微信|加群|qq群|群号|手机号|\d{6}|[\p{Cc}\p{Cf}]/iu.test(value.normalize("NFKC"));
let selected = null;
let revision = 0;

function entry(title, action, click) {
  const line = document.createElement("div");
  line.className = "entry";
  const text = document.createElement("span");
  text.textContent = title;
  const button = document.createElement("button");
  button.textContent = action;
  button.onclick = click;
  line.append(text, button);
  return line;
}

async function renderSaved() {
  const rows = await read();
  $("count").textContent = `已保存 ${rows.length} 条 · 误拦 ${rows.filter(r => r.kind === "fp").length} 条`;
  $("clear").disabled = $("export").disabled = !rows.length;
  $("saved").replaceChildren(...rows.reverse().map(r =>
    entry(`${r.work} · ${r.episode ? "第 " + r.episode + " 集" : "集号未知"} · ${time(r.position_ms)} · ${label(r.kind)}`,
      "删除", () => update(list => list.filter(item => key(item) !== key(r)), "已删除"))));
}

async function update(transform, success) {
  try {
    await navigator.locks.request("spoilerlock-corrections", async () => {
      const rows = transform(await read());
      await chrome.storage.local.set({corrections:rows.slice(-500)});
    });
    statusText(success);
  } catch {
    statusText("写入失败，请检查扩展存储空间。");
  }
}

function hide() {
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
  const rows = await read();
  if (!rows.length || !confirm("导出会包含已确认的弹幕原文。仅供本地复核，请勿上传。继续导出？")) return;
  const link = document.createElement("a");
  const body = JSON.stringify({format:"spoilerlock-corrections-v1", rows}, null, 2);
  link.href = URL.createObjectURL(new Blob([body], {type:"application/json"}));
  link.download = "spoilerlock-corrections.private.json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 10000);
};
$("clear").onclick = () => {
  if (confirm("清空所有含原文的逐条纠错记录？")) update(() => [], "已清空逐条纠错。");
};
$("hide").onclick = hide;
$("refresh").onclick = $("kind").onchange = refresh;
document.addEventListener("visibilitychange", () => { if (document.hidden) hide(); });
chrome.storage.onChanged.addListener((changes, area) => {
  if (area !== "local") return;
  if (changes.corrections) renderSaved();
  if (changes.collectCorrections || changes.enabled) hide();
});
renderSaved();
if (tab > 0) refresh();
else $("review").hidden = true;
