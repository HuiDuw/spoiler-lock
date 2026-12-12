const DEFAULTS = {
  dock: "right",
  compact: false,
  enabled: true,
  runMode: "standalone",
  apiBase: "http://127.0.0.1:8000",
  strict: true,
  offlineFallback: false,
  protection: "auto",
  riskMode: "protect",
  useContext: true,
  useHistory: false,
  collectCorrections: false,
  customPacks: {},
};

function syncVisibility(mode) {
  const wrap = document.getElementById("apiBaseWrap");
  wrap.hidden = mode !== "local_backend";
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
      const stored = await chrome.storage.local.get({ customPacks: {} });
      const next = { ...(stored.customPacks || {}) };
      delete next[pack.pack_id];
      await chrome.storage.local.set({ customPacks: next });
      renderCustomPacks(next);
      ping();
    });

    row.appendChild(info);
    row.appendChild(delBtn);
    listEl.appendChild(row);
  }
}

function syncContextOptions() {
  const context = document.getElementById("useContext");
  context.disabled = document.getElementById("riskMode").value === "off";
  document.getElementById("useHistory").disabled = context.disabled || !context.checked;
}
for (const id of ["riskMode", "useContext"]) {
  document.getElementById(id).addEventListener("change", syncContextOptions);
}

async function init() {
  const cfg = await chrome.storage.local.get({...DEFAULTS, guideSeen:false});
  document.getElementById("firstRun").hidden = cfg.guideSeen;
  document.getElementById("dock").value = cfg.dock;
  document.getElementById("compact").checked = cfg.compact;
  document.getElementById("chkEnabled").checked = cfg.enabled;
  document.getElementById("selRunMode").value = cfg.runMode;
  document.getElementById("inpApiBase").value = cfg.apiBase;
  document.getElementById("offlineFallback").checked = cfg.offlineFallback;
  document.getElementById("protection").value = cfg.protection;
  document.getElementById("riskMode").value = cfg.riskMode;
  document.getElementById("useContext").checked = cfg.useContext;
  document.getElementById("useHistory").checked = cfg.useHistory;
  document.getElementById("collectCorrections").checked = cfg.collectCorrections;
  syncContextOptions();
  document.getElementById("timeoutPolicy").value = cfg.strict ? "strict" : "balanced";
  syncVisibility(cfg.runMode);
  renderCustomPacks(cfg.customPacks);
  document.getElementById("btnSave").disabled = false;
  ping();
}

async function save() {
  const dock = document.getElementById("dock").value;
  const compact = document.getElementById("compact").checked;
  const enabled = document.getElementById("chkEnabled").checked;
  const runMode = document.getElementById("selRunMode").value;
  const apiBase = document.getElementById("inpApiBase").value.trim() || DEFAULTS.apiBase;
  const offlineFallback = document.getElementById("offlineFallback").checked;
  const protection = document.getElementById("protection").value;
  const collectCorrections = document.getElementById("collectCorrections").checked;
  const useHistory = document.getElementById("useHistory").checked;
  const useContext = document.getElementById("useContext").checked;
  const riskMode = document.getElementById("riskMode").value;
  const strict = document.getElementById("timeoutPolicy").value === "strict";
  await chrome.storage.local.set({ dock, compact, enabled, runMode, apiBase, offlineFallback, protection, strict, riskMode, useContext, useHistory, collectCorrections });
  syncVisibility(runMode);
  document.getElementById("saveStatus").textContent = "配置已保存 · 新弹幕请求生效";
}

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
        statusEl.textContent = `离线引擎就绪 · 已加载 ${(res.data.packs || []).length} 部番剧 + INT8 模型`;
      } else {
        statusEl.textContent = `本地后端正常 (${res.data?.llm_mode || "ok"})`;
      }
    } else if (res?.offlineFallback) {
      statusEl.textContent = "本地服务不可用。通用弹幕将尝试离线检测，知识包和问答请先启动服务。";
    } else {
      statusEl.style.color = "#ac2434";
      statusEl.textContent = "引擎不可用。离线模式请重新加载扩展，本地模式请先启动服务。";
    }
  });
}

document.getElementById("selRunMode").addEventListener("change", (e) => {
  syncVisibility(e.target.value);
});
document.getElementById("btnSave").addEventListener("click", async () => {
  const button = document.getElementById("btnSave");
  button.disabled = true;
  try {
    await save();
    ping();
  } catch {
    document.getElementById("saveStatus").textContent = "保存失败，请重试";
  } finally {
    button.disabled = false;
  }
});
document.getElementById("btnPing").addEventListener("click", ping);
document.getElementById("btnOpenDashboard").addEventListener("click", async () => {
  const cfg = await chrome.storage.local.get(DEFAULTS);
  chrome.tabs.create({ url: cfg.apiBase });
});

document.getElementById("btnImportPack").addEventListener("click", () => {
  document.getElementById("packFileInput").click();
});

document.getElementById("packFileInput").addEventListener("change", async (e) => {
  const file = e.target.files && e.target.files[0];
  const importStatus = document.getElementById("importStatus");
  if (!file) return;
  try {
    const parsed = validatePack(JSON.parse(await file.text()));
    const stored = await chrome.storage.local.get({ customPacks: {} });
    const next = { ...(stored.customPacks || {}), [parsed.pack_id]: parsed };
    await chrome.storage.local.set({ customPacks: next });
    renderCustomPacks(next);
    importStatus.style.color = "#14644f";
    importStatus.textContent = `已导入「${parsed.title}」(${parsed.pack_id})`;
    ping();
  } catch (err) {
    importStatus.style.color = "#ac2434";
    importStatus.textContent = `导入失败: ${err.message || err}`;
  } finally {
    e.target.value = "";
  }
});

init();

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
  link.click();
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
