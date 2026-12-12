importScripts("trial.js", "semantic_data.js", "semantic.js", "context.js", "textcnn_runtime.js", "hub_core.js");

const DEFAULT_CONFIG = {
  enabled: true,
  runMode: "standalone", // "standalone" | "local_backend"
  apiBase: "http://127.0.0.1:8000",
  strict: true,
  protection: "auto",
  riskMode: "protect",
};

let feedbackQueue = Promise.resolve();
let trialQueue = Promise.resolve();

async function recordTrial(action) {
  const {trial = null} = await chrome.storage.local.get("trial");
  const next = SpoilerTrial.update(trial, action);
  if (next === trial) return;
  if (next) await chrome.storage.local.set({trial:next});
  else await chrome.storage.local.remove("trial");
}
const standaloneEngine = new self.SpoilerLockStandalone.StandaloneEngine();
let packsBundle = null;
let bundled = {}, localRegistry;
let storage = {};
const loadStorage = chrome.storage.local.get(["customPacks","hubPacks"]).then(data => {
  storage = {...data,...storage};
});
chrome.storage.onChanged.addListener((changes, area) => {
  if (area !== "local" || !(changes.customPacks || changes.hubPacks)) return;
  for (const key of ["customPacks","hubPacks"]) if (changes[key]) storage[key] = changes[key].newValue || {};
  if (packsBundle) packsBundle = SpoilerHub.merge(bundled,storage,localRegistry);
});
let initPromise = null;

async function ensureStandaloneLoaded() {
  if (standaloneEngine.loaded && packsBundle) return;
  if (initPromise) return initPromise;

  initPromise = (async () => {
    const [binResp, metaResp, packsResp, registry] = await Promise.all([
      fetch(chrome.runtime.getURL("assets/textcnn_int8.bin")),
      fetch(chrome.runtime.getURL("assets/textcnn_meta.json")),
      fetch(chrome.runtime.getURL("assets/packs_bundle.json")).catch(() => null),
      fetch(chrome.runtime.getURL("assets/registry.json")).then(r => r.json()),
      loadStorage,
    ]);
    const [binBuf, metaJson, packsJson] = await Promise.all([
      binResp.arrayBuffer(),
      metaResp.json(),
      packsResp?.json().catch(() => ({})) ?? {},
    ]);
    standaloneEngine.loadModel(binBuf, metaJson);
    bundled = packsJson;
    localRegistry = registry;
    packsBundle = SpoilerHub.merge(bundled,storage,localRegistry);
  })();

  try { await initPromise; } finally { initPromise = null; }
}

async function getConfig() {
  const stored = await chrome.storage.local.get(DEFAULT_CONFIG);
  return { ...DEFAULT_CONFIG, ...stored };
}

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  (async () => {
    if (message.type === "TRIAL") {
      const fromGuide = sender.url?.split("#")[0] === chrome.runtime.getURL("start.html");
      const action = message.payload;
      if (action?.type === "segment" ? !sender.tab || fromGuide : !fromGuide) {
        sendResponse({ok:false});
        return;
      }
      trialQueue = trialQueue.catch(() => {}).then(() => recordTrial(action));
      await trialQueue;
      sendResponse({ok:true});
      return;
    }
    if (message.type === "OPEN_HUB" && sender.tab && /^[A-Za-z0-9_-]{1,64}$/.test(message.id)) {
      await chrome.tabs.create({url:chrome.runtime.getURL("hub.html") + "#" + message.id});
      sendResponse({ok:true});
      return;
    }
    if (message.type === "OPEN_CORRECTIONS" && sender.tab?.id) {
      await chrome.tabs.create({url:chrome.runtime.getURL("corrections.html") + "?tab=" + sender.tab.id});
      sendResponse({ok:true});
      return;
    }
    if (message.type === "LOCAL_FEEDBACK" && sender.tab) {
      feedbackQueue = feedbackQueue.catch(() => {}).then(async () => {
        const {feedback} = await chrome.storage.local.get({feedback: []});
        await chrome.storage.local.set({feedback: [...feedback.slice(-499), message.payload]});
      });
      await feedbackQueue;
      sendResponse({ok:true});
      return;
    }
    if (message.type === "SET_BADGE" && sender.tab?.id) {
      const tabId = sender.tab.id;
      const count = message.payload.count;
      await chrome.action.setBadgeText({ tabId, text: count ? String(count) : "" });
      sendResponse({ ok: true });
      return;
    }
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
        const r = await fetch(`${cfg.apiBase.replace(/\/$/, "")}/health`, {signal: AbortSignal.timeout(3500)});
        const data = await r.json();
        sendResponse({ ok: r.ok, data });
      } catch (err) {
        sendResponse({ ok: false, error: String(err) });
      }
      return;
    }

    if (message.type === "FILTER_DANMAKU") {
      const override = message.payload.riskMode;
      const riskMode = ["protect", "balanced", "off"].includes(override) ? override : cfg.riskMode;
      if (!cfg.enabled) {
        sendResponse({ ok: false, disabled: true });
        return;
      }
      const packId = message.payload.pack_id || "generic";
      await loadStorage;

      if (cfg.runMode === "standalone" || Object.hasOwn(storage.hubPacks || {},packId) || Object.hasOwn(storage.customPacks || {},packId)) {
        try {
          await ensureStandaloneLoaded();
          const data = standaloneEngine.filterBatchStandalone(
            packId,
            message.payload.episode,
            message.payload.items,
            packsBundle, false, message.payload.position_ms, true, riskMode, false
          );
          sendResponse({ ok: true, data: {
            decisions: data.decisions.map(({ id, blocked }) => ({ id, blocked })),
          } });
        } catch (err) {
          sendResponse({ ok: false, error: String(err) });
        }
        return;
      }

      try {
        const r = await fetch(`${cfg.apiBase.replace(/\/$/, "")}/api/danmaku/filter`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          signal: AbortSignal.timeout(850),
          body: JSON.stringify({
            pack_id: packId,
            episode: message.payload.episode,
            position_ms: message.payload.position_ms,
            items: message.payload.items,
            risk_mode: riskMode,
            use_context: false,  // already evaluated on the full segment in content.js
          }),
        });
        const data = await r.json();
        sendResponse({ ok: r.ok, data });
      } catch (err) {
        sendResponse({ ok: false, error: String(err) });
      }
      return;
    }

    if (message.type === "ASK_QA") {
      const packId = message.payload.pack_id || "generic";
      await loadStorage;

      if (cfg.runMode === "standalone" || Object.hasOwn(storage.hubPacks || {},packId) || Object.hasOwn(storage.customPacks || {},packId)) {
        try {
          await ensureStandaloneLoaded();
          const data = standaloneEngine.answerStandalone(
            packId,
            message.payload.episode,
            message.payload.query,
            packsBundle, message.payload.position_ms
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
            position_ms: message.payload.position_ms,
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
  })().catch(err => sendResponse({ ok: false, error: String(err) }));
  return true;
});
