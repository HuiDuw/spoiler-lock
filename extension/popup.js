const DEFAULTS = {
  enabled: true,
  runMode: "standalone",
  apiBase: "http://127.0.0.1:8000",
  strict: true,
  protection: "auto",
};

function syncVisibility(mode) {
  const wrap = document.getElementById("apiBaseWrap");
  wrap.style.display = mode === "local_backend" ? "flex" : "none";
}

async function init() {
  const cfg = await chrome.storage.local.get(DEFAULTS);
  document.getElementById("chkEnabled").checked = cfg.enabled;
  document.getElementById("selRunMode").value = cfg.runMode;
  document.getElementById("inpApiBase").value = cfg.apiBase;
  document.getElementById("protection").value = cfg.protection;
  document.getElementById("timeoutPolicy").value = cfg.strict ? "strict" : "balanced";
  syncVisibility(cfg.runMode);
  ping();
}

async function save() {
  const enabled = document.getElementById("chkEnabled").checked;
  const runMode = document.getElementById("selRunMode").value;
  const apiBase = document.getElementById("inpApiBase").value.trim() || DEFAULTS.apiBase;
  const protection = document.getElementById("protection").value;
  const strict = document.getElementById("timeoutPolicy").value === "strict";
  await chrome.storage.local.set({ enabled, runMode, apiBase, protection, strict });
  syncVisibility(runMode);
  document.getElementById("statusText").style.color = "#34d399";
  document.getElementById("statusText").textContent = "配置已保存";
}

function ping() {
  const statusEl = document.getElementById("statusText");
  statusEl.style.color = "#facc15";
  statusEl.textContent = "检测中...";
  chrome.runtime.sendMessage({ type: "HEALTH_CHECK" }, (res) => {
    if (res && res.ok) {
      statusEl.style.color = "#34d399";
      if (res.data?.mode === "standalone") {
        statusEl.textContent = `离线引擎就绪 · 已加载 ${(res.data.packs || []).length} 部番剧 + INT8 模型`;
      } else {
        statusEl.textContent = `本地后端正常 (模式: ${res.data?.llm_mode || "ok"})`;
      }
    } else {
      statusEl.style.color = "#f43f5e";
      statusEl.textContent = "连接失败：若为本地后端模式请先运行 spoiler-lock serve";
    }
  });
}

document.getElementById("selRunMode").addEventListener("change", (e) => {
  syncVisibility(e.target.value);
});
document.getElementById("btnSave").addEventListener("click", async () => {
  await save();
  ping();
});
document.getElementById("btnPing").addEventListener("click", ping);
document.getElementById("btnOpenDashboard").addEventListener("click", async () => {
  const cfg = await chrome.storage.local.get(DEFAULTS);
  chrome.tabs.create({ url: cfg.apiBase });
});

init();
