importScripts("shelf.js", "planner.js", "catalog.js", "seasons.js", "updates.js", "transfers.js", "transfer_worker.js", "watch_worker.js", "updates_worker.js", "preferences.js", "trial.js", "semantic_data.js", "semantic.js", "context.js", "textcnn_runtime.js", "hub_core.js");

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
}).catch(() => {});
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

/**
 * 在开启离线兜底时，为本地服务不可用/5xx 的 QA/Recap 请求尝试切换内置离线知识包引擎。
 */
async function tryOfflineCompanionFallback(cfg, packId, runOffline) {
  if (cfg.offlineFallback !== true) return null;
  await ensureStandaloneLoaded();
  if (!packsBundle || !Object.hasOwn(packsBundle, packId)) return null;
  return { ok: true, data: runOffline(), fallback: true };
}

/**
 * 校验并规范化本地后端 API 基址，仅允许 http/https 协议。
 */
function safeApiBase(raw) {
  try {
    const parsed = new URL(String(raw || ""));
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return "";
    return parsed.href.replace(/\/$/, "");
  } catch {
    return "";
  }
}

/**
 * 安全读取 JSON 响应，避免非 JSON 错误页面直接抛出解析异常。
 */
async function readJsonSafe(resp) {
  const text = await resp.text();
  try {
    return JSON.parse(text);
  } catch {
    return { detail: text.slice(0, 200) || `HTTP ${resp.status}` };
  }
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
      const fromPlayer = sender.tab && sender.url?.startsWith("https://www.bilibili.com/");
      if (action?.type === "segment" ? !fromPlayer :
          !fromGuide || !["watch","rate","start","stop","clear"].includes(action?.type)) {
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
      else if (message.fullEpisode === true) params.set("end", "1");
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
      const payload = message.payload;
      let serialized = "";
      if (payload && typeof payload === "object" && !Array.isArray(payload)) {
        try {
          serialized = JSON.stringify(payload);
        } catch {
          serialized = "";
        }
      }
      if (!serialized || serialized.length > 4096) {
        sendResponse({ ok: false, error: "invalid payload" });
        return;
      }
      feedbackQueue = feedbackQueue.catch(() => {}).then(async () => {
        const {feedback} = await chrome.storage.local.get({feedback: []});
        await chrome.storage.local.set({feedback: [...feedback.slice(-499), payload]});
      });
      await feedbackQueue;
      sendResponse({ok:true});
      return;
    }
    if (message.type === "SET_BADGE" && sender.tab?.id) {
      const tabId = sender.tab.id;
      const rawCount = message.payload?.count;
      const n = Number.isInteger(rawCount) && rawCount > 0 ? rawCount : 0;
      const text = n ? (n > 999 ? "999+" : String(n)) : "";
      await chrome.action.setBadgeText({ tabId, text });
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
      const apiBase = safeApiBase(cfg.apiBase);
      if (!apiBase) {
        sendResponse({ ok: false, error: "无效的本地服务地址", offlineFallback: cfg.offlineFallback });
        return;
      }
      try {
        const r = await fetch(`${apiBase}/health`, {signal: AbortSignal.timeout(3500)});
        const data = await readJsonSafe(r);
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
          const apiBase = safeApiBase(cfg.apiBase);
          if (!apiBase) throw new Error("无效的本地服务地址");
          const r = await fetch(`${apiBase}/api/danmaku/filter`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            signal: AbortSignal.timeout(timeout),
            body: JSON.stringify({
              pack_id: packId, episode, position_ms, items, risk_mode: riskMode,
              use_context: false,  // already evaluated on the full segment in content.js
            }),
          });
          if (!r.ok) throw new Error("HTTP " + r.status);
          const {decisions} = await readJsonSafe(r);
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

      const apiBase = safeApiBase(cfg.apiBase);
      if (!apiBase) {
        sendResponse({ ok: false, error: "无效的本地服务地址" });
        return;
      }
      try {
        const r = await fetch(`${apiBase}/api/qa`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          signal: AbortSignal.timeout(15000),
          body: JSON.stringify({
            pack_id: packId,
            episode: message.payload.episode,
            position_ms: message.payload.position_ms,
            query: message.payload.query,
            enable_masking: true,
          }),
        });
        if (r.status >= 500) {
          const fb = await tryOfflineCompanionFallback(cfg, packId, () =>
            standaloneEngine.answerStandalone(
              packId,
              message.payload.episode,
              message.payload.query,
              packsBundle,
              message.payload.position_ms,
            )
          );
          if (fb) {
            sendResponse(fb);
            return;
          }
        }
        const data = await readJsonSafe(r);
        sendResponse({ ok: r.ok, data });
      } catch (err) {
        try {
          const fb = await tryOfflineCompanionFallback(cfg, packId, () =>
            standaloneEngine.answerStandalone(
              packId,
              message.payload.episode,
              message.payload.query,
              packsBundle,
              message.payload.position_ms,
            )
          );
          if (fb) {
            sendResponse(fb);
            return;
          }
        } catch {
          // 离线兜底失败时保留原始网络异常
        }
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

      const apiBase = safeApiBase(cfg.apiBase);
      if (!apiBase) {
        sendResponse({ ok: false, error: "无效的本地服务地址" });
        return;
      }
      try {
        const r = await fetch(`${apiBase}/api/recap`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          signal: AbortSignal.timeout(15000),
          body: JSON.stringify({
            pack_id: packId,
            from_ep: message.payload.from_ep || 1,
            to_ep: message.payload.to_ep || 1,
            position_ms: message.payload.position_ms ?? null,
          }),
        });
        if (r.status >= 500) {
          const fb = await tryOfflineCompanionFallback(cfg, packId, () =>
            standaloneEngine.recapStandalone(
              packId,
              message.payload.from_ep || 1,
              message.payload.to_ep || 1,
              packsBundle,
              message.payload.position_ms ?? null,
            )
          );
          if (fb) {
            sendResponse(fb);
            return;
          }
        }
        const data = await readJsonSafe(r);
        sendResponse({ ok: r.ok, data });
      } catch (err) {
        try {
          const fb = await tryOfflineCompanionFallback(cfg, packId, () =>
            standaloneEngine.recapStandalone(
              packId,
              message.payload.from_ep || 1,
              message.payload.to_ep || 1,
              packsBundle,
              message.payload.position_ms ?? null,
            )
          );
          if (fb) {
            sendResponse(fb);
            return;
          }
        } catch {
          // 离线兜底失败时保留原始网络异常
        }
        sendResponse({ ok: false, error: String(err) });
      }
    }
  })().catch(err => sendResponse({ ok: false, error: String(err) }));
  return true;
});
