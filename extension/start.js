"use strict";
const $ = id => document.getElementById(id);
const engine = new SpoilerLockStandalone.StandaloneEngine();
const demo = ["这集好燃", "居然有人看", "第八集队长退场"];
const names = RISK_MODE_NAMES;
const trial = SpoilerTrial;
let selected = "protect";
let state = null;

const {riskMode, enabled} = PREFERENCE_DEFAULTS;
const prefs = new PreferenceDraft({riskMode, enabled}, renderPreferences);
const renderActions = bindPreferenceActions(prefs, $("apply"));

function renderPreferences(status) {
  const mode = prefs.value("riskMode");
  selected = Object.hasOwn(names, mode) ? mode : "protect";
  document.querySelector("fieldset").disabled = prefs.busy;
  document.querySelector('input[value="' + selected + '"]').checked = true;
  renderActions();
  const enabled = prefs.saved.enabled;
  const current = prefs.pending.size ? "正在预览 · " + names[selected] + "，尚未保存" :
    "当前策略 · " + names[selected];
  const messages = {
    saving:"正在保存…",
    saved:"已保存 · " + names[selected] + (enabled ? "，刷新已打开的播放页即可使用。" : "，请在扩展弹窗开启护盾。"),
    failed:"保存失败，请重试。"
  };
  $("current").textContent = messages[status] || current + (enabled ? "" : " · 护盾已关闭");
  preview();
}

async function load() {
  await prefs.load();
  try {
    const [weights, meta] = await Promise.all([
      fetch("assets/textcnn_int8.bin").then(r => r.arrayBuffer()),
      fetch("assets/textcnn_meta.json").then(r => r.json()),
    ]);
    engine.loadModel(weights, meta);
    $("engine").textContent = "离线引擎就绪";
    preview();
  } catch {
    $("engine").textContent = "加载失败，请重新加载扩展";
  }
}

function preview() {
  if (!engine.loaded) return;
  const items = demo.map((text,i) => ({text, id:String(i), video_time_sec:80+i}));
  const {decisions} = engine.filterBatchStandalone("generic", 3, items, {}, false, 0, true, selected);
  $("samples").replaceChildren(...decisions.map((d, i) => {
    const line = document.createElement("div");
    const verdict = document.createElement("b");
    line.className = "sample row";
    line.dataset.blocked = String(d.blocked);
    line.textContent = demo[i];
    verdict.textContent = d.blocked ? "将隐藏" : "将保留";
    line.append(verdict);
    return line;
  }));
  $("summary").textContent = "预计隐藏 " + decisions.filter(d => d.blocked).length + " / 3 条";
  if ($("sandboxInput")?.value.trim()) runSandbox();
}

/**
 * 实时运行指南页内嵌沙盒中的本机 INT8 + 抗混淆规则检测。
 */
function runSandbox() {
  const input = $("sandboxInput");
  const out = $("sandboxResult");
  if (!input || !out) return;
  const text = input.value.trim();
  if (!text) {
    delete out.dataset.blocked;
    out.textContent = "纯本机 INT8 推理试测，不上传输入内容。";
    return;
  }
  if (!engine.loaded) {
    out.textContent = "离线模型仍在加载，请稍候再试。";
    return;
  }
  const t0 = performance.now();
  const { decisions } = engine.filterBatchStandalone(
    "generic", 3, [{ id: "sb", text, video_time_sec: 85 }], {}, false, 0, true, selected
  );
  const ms = Math.max(0.1, performance.now() - t0).toFixed(1);
  const blocked = !!decisions[0]?.blocked;
  out.dataset.blocked = String(blocked);
  out.textContent = (blocked ? "🛡️ 将隐藏" : "✅ 将保留") + `（策略：${names[selected]} · ${ms} ms）`;
}

document.querySelector("fieldset").onchange = event => prefs.edit("riskMode", event.target.value);
$("apply").onclick = () => prefs.save();
$("sandboxBtn")?.addEventListener("click", runSandbox);
$("sandboxInput")?.addEventListener("keydown", event => {
  if (event.key === "Enter" && !event.isComposing && event.keyCode !== 229) {
    event.preventDefault();
    runSandbox();
  }
});

const {tasks,outcomes,ratings} = trial;
for (const [task,label] of Object.entries(tasks)) {
  const group = document.createElement("div");
  group.setAttribute("role","group");
  group.setAttribute("aria-label",label);
  group.textContent = label;
  for (const [value,name] of Object.entries(outcomes)) {
    const button = document.createElement("button");
    button.type = "button";
    button.dataset.task = task;
    button.dataset.outcome = value;
    button.textContent = name;
    button.onclick = () => act("watch",button.getAttribute("aria-pressed") === "true" ? null : value,task);
    group.append(button);
  }
  $("watchVotes").append(group);
}
function render() {
  const on = trial.active(state);
  $("begin").hidden = !!state;
  $("stop").hidden = !on;
  $("records").hidden = $("clear").hidden = $("export").hidden = !state;
  $("watchRating").hidden = !on;
  $("phase").textContent = !state ? "默认关闭" : on ? "第 " + (trial.day()-state.start+1) + " 天" :
    state.enabled ? "试用已结束" : "已停止";
  if (!state) {
    $("week").replaceChildren();
    $("totals").textContent = "";
    return;
  }
  const {days} = trial.report(state);
  const today = days[trial.day()-state.start];
  const sum = key => days.reduce((n,r) => n+r[key],0);
  $("totals").textContent = "填写追番评价 " + days.filter(r => Object.keys(r.watch || {}).length).length +
    " / 7 天　·　有弹幕请求的天数 " + days.filter(r => r.segments).length +
    " / 7　·　处理 " + sum("total") + " 条　·　隐藏 " + sum("hidden") + " 条　·　未完成 " + sum("pending") + " 条";
  $("week").replaceChildren(...days.map(row => {
    const cell = document.createElement("div");
    const value = document.createElement("b");
    const note = document.createElement("small");
    cell.textContent = "第 " + row.day + " 天";
    value.textContent = row.segments ? row.total + " 条" : "—";
    note.textContent = ratings[row.rating] || (row.segments ? "未评价" : "");
    cell.append(value, note);
    for (const [task,outcome] of Object.entries(row.watch || {})) {
      const item = document.createElement("small");
      item.textContent = tasks[task]+" · "+outcomes[outcome];
      cell.append(item);
    }
    if (today === row && on) cell.className = "today";
    return cell;
  }));
  $("rating").hidden = !on || !today?.segments;
  for (const button of $("watchVotes").querySelectorAll("button")) {
    button.setAttribute("aria-pressed",String(today?.watch?.[button.dataset.task] === button.dataset.outcome));
  }
  for (const button of document.querySelectorAll("[data-rate]")) {
    button.setAttribute("aria-pressed", String(today?.rating === button.dataset.rate));
  }
}

async function refresh() {
  state = (await chrome.storage.local.get("trial")).trial;
  render();
}

async function act(type, value, task) {
  $("notice").textContent = "";
  try {
    const res = await chrome.runtime.sendMessage({type:"TRIAL", payload:{type, value, task}});
    if (!res?.ok) throw new Error();
    await refresh();
    if (type === "rate") {
      $("notice").textContent = state?.days[trial.day()-state.start]?.rating === value ?
        "本次评价已保存在设备上。" : "当天尚无可评价的记录。";
    } else if (type === "watch") {
      const saved = state?.days?.[trial.day()-state.start]?.watch?.[task] ?? null;
      $("notice").textContent = trial.active(state) && saved === value ?
        tasks[task]+(value ? "评价已保存在本机。" : "评价已撤销。") : "试用状态已变化，请核对记录。";
    }
  } catch {
    $("notice").textContent = "操作失败，请重新打开本页。";
  }
}
$("begin").onclick = () => act("start");
$("stop").onclick = () => act("stop");
$("clear").onclick = () => {
  if (confirm("删除全部七天记录并停止统计？已导出的文件会保留。")) act("clear");
};
$("votes").onclick = event => {
  if (event.target.dataset.rate) act("rate", event.target.dataset.rate);
};
$("export").onclick = () => {
  const link = document.createElement("a");
  const file = new Blob([JSON.stringify(trial.report(state), null, 2)], {type:"application/json"});
  link.href = URL.createObjectURL(file);
  link.download = "spoilerlock-trial.json";
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 10000);
};
chrome.storage.onChanged.addListener((changes, area) => {
  if (area === "local" && changes.trial) refresh();
});
document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
setInterval(() => { if (!document.hidden) render(); }, 60000);
load().catch(() => { $("current").textContent = "读取设置失败，请重新打开本页。"; });
refresh();
