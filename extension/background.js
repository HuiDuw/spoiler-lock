/**
 * SpoilerLock MV3 Background Service Worker：
 * 代理所有对本地 FastAPI 后端（http://127.0.0.1:8000）的请求，
 * 规避 HTTPS 页面的 Mixed Content 限制并更新标签页 Badge 拦截计数。
 */
const DEFAULT_CONFIG = {
  enabled: true,
  apiBase: "http://127.0.0.1:8000",
  packId: "steins_gate",
};

const tabBlockedCounts = new Map();

async function getConfig() {
  const stored = await chrome.storage.local.get(DEFAULT_CONFIG);
  return { ...DEFAULT_CONFIG, ...stored };
}

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  (async () => {
    const cfg = await getConfig();

    if (message.type === "GET_CONFIG") {
      sendResponse({ ok: true, config: cfg });
      return;
    }

    if (message.type === "HEALTH_CHECK") {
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
      try {
        const packId = message.payload.pack_id || cfg.packId;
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

        const tabId = sender?.tab?.id;
        if (tabId && data?.stats?.blocked_count) {
          const prev = tabBlockedCounts.get(tabId) || 0;
          const next = prev + data.stats.blocked_count;
          tabBlockedCounts.set(tabId, next);
          chrome.action.setBadgeText({ tabId, text: String(next) });
          chrome.action.setBadgeBackgroundColor({ tabId, color: "#f43f5e" });
        }

        sendResponse({ ok: r.ok, data });
      } catch (err) {
        sendResponse({ ok: false, error: String(err) });
      }
      return;
    }

    if (message.type === "ASK_QA") {
      try {
        const packId = message.payload.pack_id || cfg.packId;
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
