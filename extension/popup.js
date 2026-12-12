const DEFAULTS = {
  enabled: true,
  runMode: "standalone",
  apiBase: "http://127.0.0.1:8000",
  strict: true,
  protection: "auto",
  riskMode: "protect",
  useContext: true,
  useHistory: false,
  collectCorrections: false,
  customPacks: {},
};

function syncVisibility(mode) {
  const wrap = document.getElementById("apiBaseWrap");
  wrap.style.display = mode === "local_backend" ? "flex" : "none";
}

function renderCustomPacks(customPacks) {
  const listEl = document.getElementById("customPacksList");
  const entries = Object.values(customPacks || {});
  if (!entries.length) {
    listEl.innerHTML = `<span style="color:#64748b; font-size:11px;">尚未导入自定义知识包（可直接用 spoiler-lock build-pack 生成）</span>`;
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
  const cfg = await chrome.storage.local.get(DEFAULTS);
  document.getElementById("chkEnabled").checked = cfg.enabled;
  document.getElementById("selRunMode").value = cfg.runMode;
  document.getElementById("inpApiBase").value = cfg.apiBase;
  document.getElementById("protection").value = cfg.protection;
  document.getElementById("riskMode").value = cfg.riskMode;
  document.getElementById("useContext").checked = cfg.useContext;
  document.getElementById("useHistory").checked = cfg.useHistory;
  document.getElementById("collectCorrections").checked = cfg.collectCorrections;
  syncContextOptions();
  document.getElementById("timeoutPolicy").value = cfg.strict ? "strict" : "balanced";
  syncVisibility(cfg.runMode);
  renderCustomPacks(cfg.customPacks);
  ping();
}

async function save() {
  const enabled = document.getElementById("chkEnabled").checked;
  const runMode = document.getElementById("selRunMode").value;
  const apiBase = document.getElementById("inpApiBase").value.trim() || DEFAULTS.apiBase;
  const protection = document.getElementById("protection").value;
  const collectCorrections = document.getElementById("collectCorrections").checked;
  const useHistory = document.getElementById("useHistory").checked;
  const useContext = document.getElementById("useContext").checked;
  const riskMode = document.getElementById("riskMode").value;
  const strict = document.getElementById("timeoutPolicy").value === "strict";
  await chrome.storage.local.set({ enabled, runMode, apiBase, protection, strict, riskMode, useContext, useHistory, collectCorrections });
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
    importStatus.style.color = "#34d399";
    importStatus.textContent = `已导入「${parsed.title}」(${parsed.pack_id})`;
    ping();
  } catch (err) {
    importStatus.style.color = "#f43f5e";
    importStatus.textContent = `导入失败: ${err.message || err}`;
  } finally {
    e.target.value = "";
  }
});

init();

async function renderFeedback() {
  const {feedback} = await chrome.storage.local.get({feedback:[]});
  document.getElementById("feedbackCount").textContent = "本地反馈 · " + feedback.length;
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
