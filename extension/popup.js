const DEFAULTS = {
  enabled: true,
  apiBase: "http://127.0.0.1:8000",
  packId: "steins_gate",
};

async function init() {
  const cfg = await chrome.storage.local.get(DEFAULTS);
  document.getElementById("chkEnabled").checked = cfg.enabled;
  document.getElementById("inpApiBase").value = cfg.apiBase;
  document.getElementById("inpPackId").value = cfg.packId;
}

async function save() {
  const enabled = document.getElementById("chkEnabled").checked;
  const apiBase = document.getElementById("inpApiBase").value.trim() || DEFAULTS.apiBase;
  const packId = document.getElementById("inpPackId").value.trim() || DEFAULTS.packId;
  await chrome.storage.local.set({ enabled, apiBase, packId });
  document.getElementById("statusText").textContent = "配置已保存";
}

function ping() {
  const statusEl = document.getElementById("statusText");
  statusEl.style.color = "#facc15";
  statusEl.textContent = "检测中...";
  chrome.runtime.sendMessage({ type: "HEALTH_CHECK" }, (res) => {
    if (res && res.ok) {
      statusEl.style.color = "#34d399";
      statusEl.textContent = `连接正常 (模式: ${res.data?.llm_mode || "ok"})`;
    } else {
      statusEl.style.color = "#f43f5e";
      statusEl.textContent = "连接失败：请先运行 spoiler-lock serve";
    }
  });
}

document.getElementById("btnSave").addEventListener("click", save);
document.getElementById("btnPing").addEventListener("click", ping);
document.getElementById("btnOpenDashboard").addEventListener("click", async () => {
  const cfg = await chrome.storage.local.get(DEFAULTS);
  chrome.tabs.create({ url: cfg.apiBase });
});

init();
