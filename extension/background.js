/**
 * SpoilerLock MV3 Background Service Worker：
 * 默认以「纯浏览器离线独立模式（standalone）」运行，内置 133KB INT8 TextCNN 与番剧知识包，
 * 无需启动 Python 后端即可直接在 B 站 0 闪烁拦截剧透弹幕；也支持切换为连接本地 Python 完整引擎。
 */
importScripts("textcnn_runtime.js");

const DEFAULT_CONFIG = {
  enabled: true,
  runMode: "standalone", // "standalone" | "local_backend"
  apiBase: "http://127.0.0.1:8000",
  packId: "steins_gate",
};

const tabBlockedCounts = new Map();
const standaloneEngine = new self.SpoilerLockStandalone.StandaloneEngine();
let packsBundle = null;
let initPromise = null;

async function ensureStandaloneLoaded() {
  if (standaloneEngine.loaded && packsBundle) return;
  if (initPromise) return initPromise;

  initPromise = (async () => {
    const [binResp, metaResp, packsResp] = await Promise.all([
      fetch(chrome.runtime.getURL("assets/textcnn_int8.bin")),
      fetch(chrome.runtime.getURL("assets/textcnn_meta.json")),
      fetch(chrome.runtime.getURL("assets/packs_bundle.json")),
    ]);
    const [binBuf, metaJson, packsJson] = await Promise.all([
      binResp.arrayBuffer(),
      metaResp.json(),
      packsResp.json(),
    ]);
    standaloneEngine.loadModel(binBuf, metaJson);
    packsBundle = packsJson;
  })();

  return initPromise;
}

async function getConfig() {
  const stored = await chrome.storage.local.get(DEFAULT_CONFIG);
  return { ...DEFAULT_CONFIG, ...stored };
}

function updateBadge(tabId, delta) {
  if (!tabId || !delta) return;
  const prev = tabBlockedCounts.get(tabId) || 0;
  const next = prev + delta;
  tabBlockedCounts.set(tabId, next);
  chrome.action.setBadgeText({ tabId, text: String(next) });
  chrome.action.setBadgeBackgroundColor({ tabId, color: "#f43f5e" });
}

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  (async () => {
    const cfg = await getConfig();

    if (message.type === "GET_CONFIG") {
      sendResponse({ ok: true, config: cfg });
      return;
    }

    if (message.type === "HEALTH_CHECK") {
      if (cfg.runMode === "standalone") {
        try {
          await ensureStandaloneLoaded();
          sendResponse({
            ok: true,
            data: {
              status: "ok",
              mode: "standalone",
              packs: Object.keys(packsBundle || {}),
              model_loaded: standaloneEngine.loaded,
            },
          });
        } catch (err) {
          sendResponse({ ok: false, error: String(err) });
        }
        return;
      }
      try {
        const r = await fetch(`${cfg.apiBase.replace(/\/$/, "")}/health`);
        const data = await r.json();
        sendResponse({ ok: r.ok, data });
      } catch (err) {
        sendResponse({ ok: false, error: String(err) });
      }
      return;
    }

    if (message.type === "FILTER_DANMAKU") {
      if (!cfg.enabled) {
        sendResponse({ ok: false, disabled: true });
        return;
      }
      const packId = message.payload.pack_id || cfg.packId;
      const tabId = sender?.tab?.id;

      if (cfg.runMode === "standalone") {
        try {
          await ensureStandaloneLoaded();
          const data = standaloneEngine.filterBatchStandalone(
            packId,
            message.payload.episode,
            message.payload.items,
            packsBundle
          );
          updateBadge(tabId, data.stats.blocked_count);
          sendResponse({ ok: true, data });
        } catch (err) {
          sendResponse({ ok: false, error: String(err) });
        }
        return;
      }

      try {
        const r = await fetch(`${cfg.apiBase.replace(/\/$/, "")}/api/danmaku/filter`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            pack_id: packId,
            episode: message.payload.episode,
            items: message.payload.items,
          }),
        });
        const data = await r.json();
        updateBadge(tabId, data?.stats?.blocked_count || 0);
        sendResponse({ ok: r.ok, data });
      } catch (err) {
        sendResponse({ ok: false, error: String(err) });
      }
      return;
    }

    if (message.type === "ASK_QA") {
      const packId = message.payload.pack_id || cfg.packId;

      if (cfg.runMode === "standalone") {
        try {
          await ensureStandaloneLoaded();
          const data = standaloneEngine.answerStandalone(
            packId,
            message.payload.episode,
            message.payload.query,
            packsBundle
          );
          sendResponse({ ok: true, data });
        } catch (err) {
          sendResponse({ ok: false, error: String(err) });
        }
        return;
      }

      try {
        const r = await fetch(`${cfg.apiBase.replace(/\/$/, "")}/api/qa`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            pack_id: packId,
            episode: message.payload.episode,
            query: message.payload.query,
            enable_masking: true,
          }),
        });
        const data = await r.json();
        sendResponse({ ok: r.ok, data });
      } catch (err) {
        sendResponse({ ok: false, error: String(err) });
      }
    }
  })();

  return true;
});

chrome.tabs.onRemoved.addListener((tabId) => {
  tabBlockedCounts.delete(tabId);
});
