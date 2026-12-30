function syncVisibility(mode) {
  const wrap = document.getElementById("apiBaseWrap");
  wrap.hidden = mode !== "local_backend";
}

function mutateCustomPacks(updater) {
  const task = async () => {
    const stored = await chrome.storage.local.get({ customPacks: {} });
    const next = updater({ ...(stored.customPacks || {}) });
    await chrome.storage.local.set({ customPacks: next });
    return next;
  };
  return navigator.locks?.request ? navigator.locks.request("spoilerlock-custom-packs", task) : task();
}

function renderCustomPacks(customPacks) {
  const listEl = document.getElementById("customPacksList");
  const entries = Object.values(customPacks || {});
  if (!entries.length) {
    listEl.innerHTML = "<small>尚未导入自定义知识包。</small>";
    return;
  }
  listEl.innerHTML = "";
  for (const pack of entries) {
    const row = document.createElement("div");
    row.className = "custom-pack-item";

    const info = document.createElement("span");
    const factCount = Array.isArray(pack.facts) ? pack.facts.length : 0;
    info.textContent = `${pack.title} (${pack.total_episodes}集 · ${factCount}事实)`;

    const delBtn = document.createElement("button");
    delBtn.className = "danger-mini";
    delBtn.textContent = "移除";
    delBtn.addEventListener("click", async () => {
      await mutateCustomPacks(next => {
        delete next[pack.pack_id];
        return next;
      });
    });

    row.appendChild(info);
    row.appendChild(delBtn);
    listEl.appendChild(row);
  }
}

const el = id => document.getElementById(id);
const controls = {
  dock:"dock", compact:"compact", enabled:"chkEnabled", runMode:"selRunMode",
  apiBase:"inpApiBase", strict:"timeoutPolicy", offlineFallback:"offlineFallback",
  protection:"protection", riskMode:"riskMode", useContext:"useContext",
  useHistory:"useHistory", collectCorrections:"collectCorrections",
  shieldComments:"shieldComments", shieldRecommendations:"shieldRecommendations",
  shieldEpisodeTitles:"shieldEpisodeTitles"
};
const prefs = new PreferenceDraft(PREFERENCE_DEFAULTS, renderPreferences);
const renderActions = bindPreferenceActions(prefs, el("btnSave"));

for (const [key, id] of Object.entries(controls)) {
  const input = el(id);
  input.disabled = true;
  input.addEventListener(key === "apiBase" ? "input" : "change", () => {
    const value = input.type === "checkbox" ? input.checked :
      key === "strict" ? input.value === "strict" : input.value;
    prefs.edit(key, value);
  });
}

function renderPreferences(status, keys = []) {
  for (const [key, id] of Object.entries(controls)) {
    const input = el(id);
    const value = prefs.value(key);
    input.disabled = prefs.busy;
    if (input.type === "checkbox") input.checked = value;
    else {
      const display = key === "strict" ? (value ? "strict" : "balanced") : value;
      if (input.value !== display) input.value = display;
    }
  }
  el("useContext").disabled = prefs.busy || prefs.value("riskMode") === "off";
  el("useHistory").disabled = el("useContext").disabled || !prefs.value("useContext");
  el("shieldComments").disabled = prefs.busy || !prefs.value("enabled");
  el("shieldRecommendations").disabled = prefs.busy || !prefs.value("enabled");
  el("shieldEpisodeTitles").disabled = prefs.busy || !prefs.value("enabled");
  syncVisibility(prefs.value("runMode"));
  renderActions();
  const messages = {
    load:"保存后刷新播放页可重新过滤。",
    saving:"正在保存…", saved:"配置已保存 · 新弹幕请求生效",
    failed:"保存失败，请重试", sync:"已同步其他页面的设置"
  };
  const engineEdited = ["runMode","apiBase","offlineFallback"].some(key => prefs.pending.has(key));
  el("saveStatus").textContent = !prefs.busy && prefs.pending.size && status !== "failed"
    ? "有 " + prefs.pending.size + " 项未保存" + (engineEdited ? "，引擎状态以已保存设置为准" : "")
    : messages[status] || "当前设置已同步";
  if (status === "load" || status === "saved" ||
      keys.some(key => ["runMode","apiBase","offlineFallback"].includes(key))) ping();
}

const watchDefaults = {watchList:[],watchPlans:{},watchUpdates:{},watchSources:{},watchStatuses:{}};
let watchRead = 0;
async function refreshWatchList() {
  const request = ++watchRead;
  try {
    const state = await chrome.storage.local.get(watchDefaults);
    if (request !== watchRead) return;
    WatchShelf.validate(state.watchList);
    renderWatchList(state);
    el("reviewList").hidden = true;
  } catch {
    if (request !== watchRead) return;
    for (const id of ["lastShow","selectNext","todayHint","updatesHint","nextPlan","pickFirst","shelfHint"])
      el(id).hidden = true;
    el("lastShow").removeAttribute("href");
    el("selectNext").removeAttribute("href");
    el("shelfCount").textContent = "读取异常";
    el("reviewList").hidden = false;
  }
}
async function init() {
  await prefs.load();
  const [cfg] = await Promise.all([chrome.storage.local.get({customPacks:{},guideSeen:false}),refreshWatchList()]);
  el("firstRun").hidden = cfg.guideSeen;
  renderCustomPacks(cfg.customPacks);
}

function renderWatchList({watchList:rows,watchPlans:plans,watchSources,watchUpdates,watchStatuses = {}}) {
  const now = new Date();
  const {report,resume,following,missing,agenda} = WatchUpdates.dashboard(rows,watchSources,watchUpdates,plans,watchStatuses,now);
  const ready = resume.length+following.length;
  const today = el("todayHint");
  today.hidden = !ready && !missing && !agenda.length;
  today.textContent = ["今日追番",ready && `续看 ${ready} 部`,missing && `待补 ${missing} 集`,
    agenda.length && `排期 ${agenda.length} 部`].filter(Boolean).join(" · ")+" ↗";
  const updates = el("updatesHint");
  updates.hidden = !rows.length;
  updates.textContent = [
    report.added && "新增 "+report.added+" 集", report.unseen && "未看完 "+report.unseen+" 集",
    report.pending && "待看 "+report.pending+" 部", report.changes && "排期变动 "+report.changes
  ].filter(Boolean).join(" · ") || "查看追番更新 ↗";
  const next = WatchPlanner.nextPlan(rows,plans,now,watchStatuses);
  const hint = el("nextPlan");
  hint.hidden = !rows.length;
  hint.href = "shelf.html"+(next?.href || "#calendar");
  hint.textContent = next ? (next.changed ? "改期 " : "预计 ")+next.when+" · "+next.title :
    "设置追番日历和更新提醒 ↗";
  hint.title = hint.textContent;
  const first = resume[0];
  el("shelfCount").textContent = rows.length ? rows.length + " 部 · 本机" : "仅在本机";
  el("pickFirst").hidden = !!rows.length;
  const fallback = !ready && !missing && WatchUpdates.lastPicker(report);
  const select = el("selectNext");
  select.hidden = !fallback;
  if (fallback) {
    select.href = fallback.href;
    select.textContent = fallback.label+" · "+fallback.row.title+" ↗";
    select.title = "暂无下一集直达链接，可在 B 站查看选集";
  } else {
    select.removeAttribute("href");
    select.textContent = "";
  }
  el("shelfHint").hidden = !!ready || !!missing || !!fallback;
  el("shelfHint").textContent = report.pending ? "打开 B 站正片，点击护盾中的「关联待看并追番」。" :
    rows.length ? "暂无可续看的集数，可在追番中心管理。" : "也可以在播放页护盾点击「加入追番」，下次从这里续看。";
  const link = el("lastShow");
  link.hidden = !ready;
  if (!first && following.length) {
    const entry = following[0];
    link.href = entry.href;
    link.textContent = `接第 ${entry.number} 集 · ${entry.row.title} ↗`;
    link.title = "来自上次播放页的选集链接，观看权限以 B 站为准";
    return;
  }
  if (!first) {
    link.textContent = "";
    link.title = "";
    link.removeAttribute("href");
    return;
  }
  const {row,episode:ep} = first;
  link.href = WatchShelf.link(ep);
  link.textContent = `续看 · ${row.title}　第 ${ep.number} 集 ${WatchShelf.clock(ep.at)}`;
  const left = WatchUpdates.remaining(row,ep,watchUpdates?.[row.key]);
  if (left) link.textContent += " · 剩 "+WatchShelf.clock(left);
  link.title = link.textContent;
}

chrome.storage.onChanged.addListener((changes, area) => {
  if (area !== "local") return;
  if (changes.watchList || changes.watchPlans || changes.watchUpdates || changes.watchSources || changes.watchStatuses)
    refreshWatchList();
  if (changes.guideSeen) el("firstRun").hidden = !!changes.guideSeen.newValue;
  if (changes.customPacks) {
    renderCustomPacks(changes.customPacks.newValue || {});
    ping();
  }
  if (changes.feedback) renderFeedback();
});
setInterval(() => { if (!document.hidden) refreshWatchList(); },60000);
document.addEventListener("visibilitychange",() => { if (!document.hidden) refreshWatchList(); });

let probe = 0;
function ping() {
  const ticket = ++probe;
  const statusEl = document.getElementById("statusText");
  statusEl.style.color = "#79521f";
  statusEl.textContent = "检测中...";
  chrome.runtime.sendMessage({ type: "HEALTH_CHECK" }, (res) => {
    if (ticket !== probe) return;
    if (res && res.ok) {
      statusEl.style.color = "#14644f";
      if (res.data?.mode === "standalone") {
        statusEl.textContent = `离线就绪 · ${(res.data.packs || []).length} 部作品 · INT8 模型`;
      } else {
        statusEl.textContent = `本地后端正常 (${res.data?.llm_mode || "ok"})`;
      }
    } else if (res?.offlineFallback) {
      statusEl.textContent = "本地服务不可用。通用弹幕将尝试离线检测，问答和前情提要可使用本机已有的知识包。";
    } else {
      statusEl.style.color = "#ac2434";
      statusEl.textContent = "引擎不可用。离线模式请重新加载扩展，本地模式请先启动服务。";
    }
  });
}

/**
 * 校验并规范化本地后端地址，仅允许回环地址（localhost / 127.0.0.1 / ::1）且禁止凭据、查询参数与锚点。
 */
function safeLoopbackUrl(raw) {
  try {
    const parsed = new URL(String(raw || "").trim());
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return "";
    if (!["localhost", "127.0.0.1", "[::1]", "::1"].includes(parsed.hostname.toLowerCase())) return "";
    if (parsed.username || parsed.password || parsed.search || parsed.hash) return "";
    return parsed.href.replace(/\/+$/u, "");
  } catch {
    return "";
  }
}

el("btnSave").onclick = () => {
  if (prefs.pending.has("apiBase")) {
    const raw = String(prefs.value("apiBase") || "").trim() || PREFERENCE_DEFAULTS.apiBase;
    const normalized = safeLoopbackUrl(raw);
    if (!normalized) {
      el("saveStatus").style.color = "#ac2434";
      el("saveStatus").textContent = "本地服务地址须为 http:// 或 https:// 开头，且仅限 localhost、127.0.0.1 或 [::1]（不含凭据/参数/锚点）";
      return;
    }
    prefs.edit("apiBase", normalized);
  }
  prefs.save();
};
document.getElementById("btnPing").addEventListener("click", ping);
document.getElementById("btnOpenDashboard").addEventListener("click", async () => {
  const cfg = await chrome.storage.local.get(PREFERENCE_DEFAULTS);
  const targetUrl = safeLoopbackUrl(cfg.apiBase) || PREFERENCE_DEFAULTS.apiBase;
  chrome.tabs.create({ url: targetUrl });
});

document.getElementById("btnImportPack").addEventListener("click", () => {
  document.getElementById("packFileInput").click();
});

document.getElementById("packFileInput").addEventListener("change", async (e) => {
  const file = e.target.files && e.target.files[0];
  const importStatus = document.getElementById("importStatus");
  if (!file) return;
  try {
    if (file.size > 4 * 1024 * 1024) throw Error("知识包文件过大（上限 4 MB）");
    const parsed = validatePack(JSON.parse(await file.text()));
    await mutateCustomPacks(next => ({ ...next, [parsed.pack_id]: parsed }));
    importStatus.style.color = "#14644f";
    importStatus.textContent = `已导入「${parsed.title}」(${parsed.pack_id})`;
  } catch (err) {
    importStatus.style.color = "#ac2434";
    importStatus.textContent = `导入失败: ${err.message || err}`;
  } finally {
    e.target.value = "";
  }
});

init().catch(() => { el("saveStatus").textContent = "读取设置失败，请重新打开弹窗。"; });

async function renderFeedback() {
  const {feedback} = await chrome.storage.local.get({feedback:[]});
  document.getElementById("feedbackCount").textContent = "进度反馈 · " + feedback.length;
  for (const id of ["downloadFeedback", "clearFeedback"]) document.getElementById(id).disabled = !feedback.length;
}
document.getElementById("downloadFeedback").onclick = async () => {
  const {feedback} = await chrome.storage.local.get({feedback:[]});
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([JSON.stringify(feedback,null,2)],{type:"application/json"}));
  link.download = "spoilerlock-feedback.json";
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href),10000);
};
document.getElementById("clearFeedback").onclick = async () => {
  if (confirm("删除全部本地反馈？")) {
    await chrome.storage.local.remove("feedback");
    await renderFeedback();
  }
};
renderFeedback();

document.getElementById("manageCorrections").onclick = () =>
  chrome.tabs.create({url:chrome.runtime.getURL("corrections.html")});
document.getElementById("openHub").onclick = () => chrome.runtime.openOptionsPage();
