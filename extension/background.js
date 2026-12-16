importScripts("shelf.js", "planner.js", "catalog.js", "updates.js", "watch_worker.js", "updates_worker.js", "preferences.js", "trial.js", "semantic_data.js", "semantic.js", "context.js", "textcnn_runtime.js", "hub_core.js");

// Finish submitted saves in the worker even if the extension popup closes.
// An edit is conditional on the value the user originally saw.
async function savePreferences(sender, edits) {
  const url = sender.url?.split("#")[0];
  const guide = url === chrome.runtime.getURL("start.html");
  if (!guide && url !== chrome.runtime.getURL("popup.html")) return {ok:false};
  return navigator.locks.request("spoilerlock-preferences", async () => {
    const current = await chrome.storage.local.get(PREFERENCE_DEFAULTS);
    const patch = guide ? {guideSeen:true} : {};
    for (const [key, {base, value}] of Object.entries(edits)) {
      if (!Object.hasOwn(PREFERENCE_DEFAULTS, key) || (guide && key !== "riskMode") ||
          typeof value !== typeof PREFERENCE_DEFAULTS[key]) return {ok:false};
      if (current[key] === value) continue;
      if (current[key] !== base) return {ok:true, conflict:true};
      patch[key] = value;
    }
    if (Object.keys(patch).length) await chrome.storage.local.set(patch);
    return {ok:true};
  });
}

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
  return chrome.storage.local.get(PREFERENCE_DEFAULTS);
}

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  (async () => {
    if (message.type === "WATCH_LIST") {
      sendResponse(await saveWatchList(sender, message.payload));
      return;
    }
    if (message.type === "OPEN_SHELF" && sender.tab) {
      await chrome.tabs.create({url:chrome.runtime.getURL("shelf.html")});
      sendResponse({ok:true});
      return;
    }
    if (message.type === "SAVE_PREFERENCES") {
      sendResponse(await savePreferences(sender, message.edits));
      return;
    }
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
    if (message.type === "OPEN_DOSSIER" && sender.tab && /^[A-Za-z0-9_-]{1,64}$/.test(message.pack_id)) {
      const params = new URLSearchParams({ pack: message.pack_id });
      if (Number.isInteger(message.ep) && message.ep >= 1) params.set("ep", String(message.ep));
      if (Number.isInteger(message.ms) && message.ms >= 0) params.set("ms", String(message.ms));
      await chrome.tabs.create({url:chrome.runtime.getURL("dossier.html") + "?" + params.toString()});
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
        sendResponse({ ok: r.ok, data, offlineFallback: cfg.offlineFallback });
      } catch (err) {
        sendResponse({ ok: false, error: String(err), offlineFallback: cfg.offlineFallback });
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

      const {items, episode, position_ms, startedAt, offlineOnly} = message.payload;
      async function offline(batch) {
        await ensureStandaloneLoaded();
        const data = standaloneEngine.filterBatchStandalone(
          packId, episode, batch, packsBundle, false, position_ms, true, riskMode, false
        );
        return data.decisions.map(({id, blocked}) => ({id, blocked}));
      }

      if (cfg.runMode === "standalone" || Object.hasOwn(storage.hubPacks || {},packId) || Object.hasOwn(storage.customPacks || {},packId)) {
        sendResponse({ok:true, data:{decisions:await offline(items)}});
        return;
      }

      // A server's knowledge pack can have a newer timeline. Only generic batches
      // may switch engines, and the budget is shared by all chunks of the segment.
      const backup = packId === "generic" && cfg.offlineFallback === true;
      const elapsed = startedAt ? Math.max(0, Date.now() - startedAt) : 0;
      const timeout = backup ? 450 - elapsed : 850;
      const confirmed = new Map();
      if (timeout > 0 && !(backup && offlineOnly)) {
        try {
          const r = await fetch(`${cfg.apiBase.replace(/\/$/, "")}/api/danmaku/filter`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            signal: AbortSignal.timeout(timeout),
            body: JSON.stringify({
              pack_id: packId, episode, position_ms, items, risk_mode: riskMode,
              use_context: false,  // already evaluated on the full segment in content.js
            }),
          });
          if (!r.ok) throw new Error("HTTP " + r.status);
          const {decisions} = await r.json();
          if (!Array.isArray(decisions)) throw new Error("Invalid backend response");
          // Never infer "safe" from a missing flag or an ambiguous duplicate.
          for (const row of decisions) {
            if (typeof row?.id !== "string") continue;
            if (confirmed.get(row.id) === true) continue;
            if (row.blocked === true) confirmed.set(row.id, true);
            else if (row.blocked === false && !confirmed.has(row.id)) confirmed.set(row.id, false);
            else confirmed.set(row.id, null);
          }
        } catch (err) {
          if (!backup) throw err;
        }
      }
      const decisions = [], missing = [];
      for (const item of items) {
        const blocked = confirmed.get(item.id);
        if (typeof blocked === "boolean") decisions.push({id:item.id, blocked});
        else missing.push(item);
      }
      if (backup && missing.length) {
        try {
          for (const d of await offline(missing)) decisions.push({...d, fallback:true});
        } catch {
          // Keep confirmed results. The page's timeout policy handles the rest.
        }
      }
      sendResponse({ok:true, data:{decisions}});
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
      return;
    }

    if (message.type === "GET_RECAP") {
      const packId = message.payload.pack_id || "generic";
      await loadStorage;

      if (cfg.runMode === "standalone" || Object.hasOwn(storage.hubPacks || {},packId) || Object.hasOwn(storage.customPacks || {},packId)) {
        try {
          await ensureStandaloneLoaded();
          const data = standaloneEngine.recapStandalone(
            packId,
            message.payload.from_ep || 1,
            message.payload.to_ep || 1,
            packsBundle,
            message.payload.position_ms ?? null
          );
          sendResponse({ ok: true, data });
        } catch (err) {
          sendResponse({ ok: false, error: String(err) });
        }
        return;
      }

      try {
        const r = await fetch(`${cfg.apiBase.replace(/\/$/, "")}/api/recap`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            pack_id: packId,
            from_ep: message.payload.from_ep || 1,
            to_ep: message.payload.to_ep || 1,
            position_ms: message.payload.position_ms ?? null,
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
