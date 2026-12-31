importScripts("loopback.js", "shelf.js", "planner.js", "catalog.js", "seasons.js", "updates.js", "transfers.js", "transfer_worker.js", "watch_link.js", "recovery.js", "restore.js", "watch_worker.js", "updates_worker.js", "preferences.js", "trial.js", "semantic_data.js", "semantic.js", "context.js", "textcnn_runtime.js", "hub_core.js", "dossier_core.js", "assistant.js", "support_worker.js");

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
    if (!guide && (patch.runMode || patch.apiBase !== undefined)) {
      const next = {...current,...patch};
      if (!["local_backend","standalone"].includes(next.runMode)) return {ok:false};
      if (next.runMode === "local_backend") {
        const connection = await SpoilerLoopback.check(next.apiBase);
        if (!connection.ok) return {ok:false,connection:connection.error};
      }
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
let storageLoaded = false;
let storageLoadPromise = null;
/**
 * 加载本地自定义与 Hub 知识包；首次失败后不固化错误状态，允许后续请求重试。
 */
function loadStorage() {
  if (storageLoaded) return Promise.resolve();
  if (storageLoadPromise) return storageLoadPromise;
  storageLoadPromise = chrome.storage.local.get(["customPacks", "hubPacks"]).then(data => {
    storage = { ...data, ...storage };
    storageLoaded = true;
  }).catch(() => {
    // 读取失败时保留未就绪状态，待下次调用重试
  }).finally(() => {
    storageLoadPromise = null;
  });
  return storageLoadPromise;
}
loadStorage();
chrome.storage.onChanged.addListener((changes, area) => {
  if (area === "local" && (changes.runMode || changes.apiBase)) SpoilerLoopback.forget();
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
      loadStorage(),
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

// Answer with the same progress, evidence and guardrail checks as the assistant.
// Provider errors, audit traces and blocked previews never enter the player DOM.
async function companion(cfg,input,ask) {
  const {packId,position_ms:ms,query} = input;
  const episode = ask ? input.episode : input.to_ep;
  const from = ask ? 1 : input.from_ep;
  const offline = () => ask ? standaloneEngine.answerStandalone(packId,episode,query,packsBundle,ms) :
    standaloneEngine.recapStandalone(packId,from,episode,packsBundle,ms);
  await ensureStandaloneLoaded();
  if (cfg.runMode === "standalone" || Object.hasOwn(storage.hubPacks || {},packId) ||
      Object.hasOwn(storage.customPacks || {},packId)) return {ok:true,data:offline()};
  const base = SpoilerLoopback.endpoint(cfg.apiBase);
  if (!base) return {ok:false,error:"无效的本地服务地址"};
  const pack = Object.hasOwn(packsBundle || {},packId) && packsBundle[packId];
  if (!pack || episode > pack.total_episodes) return {ok:false,error:"无法核对本机知识包与集序"};
  const snap = DossierCore.buildDossierSnapshot(pack,episode,ms);
  const view = {pack,episode,ms,from,snap,facts:snap.facts.filter(f=>f.revealed_at_ep>=from)};
  const failure = error => cfg.offlineFallback === true ?
    {ok:true,fallback:true,data:offline()} : {ok:false,error};
  try {
    const response = await SpoilerLoopback.post(base,ask ? "/api/qa" : "/api/recap",
      WatchAssistant.payload(view,query),AbortSignal.timeout(15000));
    if (!response.ok) return failure("本地服务暂不可用");
    const data = await SpoilerLoopback.read(response,512*1024);
    const current = await getConfig();
    if (current.runMode !== "local_backend" || SpoilerLoopback.endpoint(current.apiBase) !== base ||
        packsBundle[packId] !== pack || !await SpoilerLoopback.allowed(base))
      return {ok:false,error:"服务或知识包已变化，请重试"};
    const text = WatchAssistant.checkedAnswer(view,query,data);
    if (!text) return failure("内容未通过进度核对，已隐藏");
    return {ok:true,data:ask ? {answer:text} : {summary:text}};
  } catch (err) {
    return failure(err.message === "pairing" || err.message?.includes("授权") ?
      "请在扩展弹窗重新连接本机服务" : "本地服务暂不可用");
  }
}

const EXT_BASE_URL = chrome.runtime.getURL("");
const FEEDBACK_ALLOWED_KEYS = new Set(["kind", "pack_id", "episode", "position_ms", "mode", "strict"]);
const PACK_ID_RE = /^(?!(?:constructor|prototype|__proto__)$)[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/;
const FILTER_MAX_ITEMS = 500;
const FILTER_MAX_TEXT = 2000;
const FILTER_MAX_ID = 128;
const QA_MAX_QUERY = 500;
const MAX_EPISODE = 9999;
const MAX_POSITION_MS = 2147483647;

/**
 * 判断消息是否来自受信任的扩展自身页面或 B 站页面。
 */
function isTrustedSender(sender) {
  const url = sender?.url;
  if (typeof url !== "string") return false;
  if (url.startsWith(EXT_BASE_URL)) return true;
  return Boolean(sender?.tab && url.startsWith("https://www.bilibili.com/"));
}

/**
 * 校验并提取无原文隐私的进度反馈白名单字段，限制序列化体积 <= 4096。
 */
function sanitizeLocalFeedback(payload) {
  if (!payload || typeof payload !== "object" || Array.isArray(payload)) return null;
  for (const key of Object.keys(payload)) {
    if (!FEEDBACK_ALLOWED_KEYS.has(key)) return null;
  }
  const { kind, pack_id, episode, position_ms = null, mode, strict } = payload;
  if (kind !== "fp" && kind !== "fn") return null;
  if (typeof pack_id !== "string" || !PACK_ID_RE.test(pack_id)) return null;
  if (!Number.isSafeInteger(episode) || episode < 0 || episode > 9999) return null;
  if (position_ms !== null && (!Number.isSafeInteger(position_ms) || position_ms < 0 || position_ms > 2147483647)) {
    return null;
  }
  if (mode !== "standalone" && mode !== "local_backend") return null;
  if (typeof strict !== "boolean") return null;
  const cleaned = { kind, pack_id, episode, position_ms, mode, strict };
  try {
    const serialized = JSON.stringify(cleaned);
    if (!serialized || serialized.length > 4096) return null;
  } catch {
    return null;
  }
  return cleaned;
}

/**
 * 校验 FILTER_DANMAKU 请求载荷及单条弹幕类型与规模上限。
 */
function sanitizeFilterPayload(payload) {
  if (!payload || typeof payload !== "object" || Array.isArray(payload)) return null;
  if (!Array.isArray(payload.items) || !payload.items.length || payload.items.length > FILTER_MAX_ITEMS) return null;
  const packId = payload.pack_id ?? "generic";
  if (typeof packId !== "string" || !PACK_ID_RE.test(packId)) return null;
  const episode = payload.episode ?? 0;
  if (!Number.isSafeInteger(episode) || episode < 0 || episode > 9999) return null;
  const positionMs = payload.position_ms ?? null;
  if (positionMs !== null && (!Number.isSafeInteger(positionMs) || positionMs < 0 || positionMs > 2147483647)) {
    return null;
  }
  const items = [];
  for (const row of payload.items) {
    if (!row || typeof row !== "object" || Array.isArray(row)) return null;
    if (typeof row.id !== "string" || row.id.length > FILTER_MAX_ID) return null;
    if (typeof row.text !== "string" || row.text.length > FILTER_MAX_TEXT) return null;
    const item = { id: row.id, text: row.text };
    if (row.video_time_sec !== undefined && row.video_time_sec !== null) {
      if (typeof row.video_time_sec !== "number" || !Number.isFinite(row.video_time_sec) ||
          row.video_time_sec < 0 || row.video_time_sec > 2147483) {
        return null;
      }
      item.video_time_sec = row.video_time_sec;
    }
    items.push(item);
  }
  return {
    packId,
    episode,
    position_ms: positionMs,
    riskMode: payload.riskMode,
    startedAt: typeof payload.startedAt === "number" && Number.isFinite(payload.startedAt) ? payload.startedAt : 0,
    offlineOnly: payload.offlineOnly === true,
    items,
  };
}

/**
 * 校验 ASK_QA 请求载荷的类型与边界上限。
 */
function sanitizeQaPayload(payload) {
  if (!payload || typeof payload !== "object" || Array.isArray(payload)) return null;
  const packId = payload.pack_id ?? "generic";
  if (typeof packId !== "string" || !PACK_ID_RE.test(packId)) return null;
  const episode = payload.episode;
  if (!Number.isSafeInteger(episode) || episode < 1 || episode > MAX_EPISODE) return null;
  const positionMs = payload.position_ms ?? null;
  if (positionMs !== null && (!Number.isSafeInteger(positionMs) || positionMs < 0 || positionMs > MAX_POSITION_MS)) {
    return null;
  }
  if (typeof payload.query !== "string" || payload.query.length > QA_MAX_QUERY) return null;
  const query = payload.query.trim();
  if (!query) return null;
  return { packId, episode, position_ms: positionMs, query };
}

/**
 * 校验 GET_RECAP 请求载荷的类型、集数区间与边界上限。
 */
function sanitizeRecapPayload(payload) {
  if (!payload || typeof payload !== "object" || Array.isArray(payload)) return null;
  const packId = payload.pack_id ?? "generic";
  if (typeof packId !== "string" || !PACK_ID_RE.test(packId)) return null;
  const fromEp = payload.from_ep ?? 1;
  const toEp = payload.to_ep;
  if (!Number.isSafeInteger(fromEp) || fromEp < 1 || fromEp > MAX_EPISODE) return null;
  if (!Number.isSafeInteger(toEp) || toEp < 1 || toEp > MAX_EPISODE || fromEp > toEp) return null;
  const positionMs = payload.position_ms ?? null;
  if (positionMs !== null && (!Number.isSafeInteger(positionMs) || positionMs < 0 || positionMs > MAX_POSITION_MS)) {
    return null;
  }
  return { packId, from_ep: fromEp, to_ep: toEp, position_ms: positionMs };
}

// A user-initiated disconnect must finish if the popup closes and must also
// work after an upgrade with no host grants left to trigger onRemoved.
async function disconnectLocal() {
  return navigator.locks.request("spoilerlock-preferences",async()=>{
    SpoilerLoopback.forget();
    // Attempt both operations even if one is unavailable. Verify the resulting
    // state instead of depending on a permissions event being delivered first.
    await chrome.storage.local.set({runMode:"standalone"}).catch(()=>{});
    const origins = await SpoilerLoopback.grants();
    if (origins.length) await chrome.permissions.remove({origins}).catch(()=>{});
    const saved = await getConfig();
    const revoked = !(await SpoilerLoopback.grants()).length;
    return {ok:revoked && saved.runMode === "standalone",revoked};
  });
}

// Revoking the saved loopback origin stops new requests. Only change the engine
// if the active service was affected. Never reset unrelated preferences.
chrome.permissions?.onRemoved?.addListener(change => {
  if (!change.origins?.some(origin=>SpoilerLoopback.origins.includes(origin))) return;
  SpoilerLoopback.forget();
  navigator.locks.request("spoilerlock-preferences",async()=>{
    const saved = await getConfig();
    if (saved.runMode === "local_backend" && !await SpoilerLoopback.allowed(saved.apiBase))
      await chrome.storage.local.set({runMode:"standalone"});
  }).catch(()=>{});
});

// A player can request an editor for one existing position. Neither the note
// nor the show's identifying information belongs in a page URL or the player.
const momentTargets = new Map();
async function openMoment(sender,input) {
  if (!sender.tab || sender.frameId !== 0 || !input || WatchShelf.pathFor(sender.url) !== input.path)
    return {ok:false};
  const {watchList,watchUpdates,watchStatuses} = await chrome.storage.local.get({
    watchList:[],watchUpdates:{},watchStatuses:{}});
  const row = WatchShelf.validate(watchList).find(r=>r.key === input.key);
  const ep = WatchShelf.episode(row,input.number);
  if (!row?.active || !ep || ep.path !== input.path || ep.at !== input.at || watchStatuses?.[row.key] ||
      ep.path.startsWith("/bangumi/play/ss") || row.episodes.some(other=>other !== ep && other.path === ep.path) ||
      !WatchShelf.visibleAt(WatchShelf.continuousPoint(row,watchUpdates?.[row.key]?.skipped),ep))
    return {ok:false};
  const now = Date.now();
  for (const [key,target] of momentTargets) if (target.until <= now) momentTargets.delete(key);
  if (momentTargets.size >= 16) return {ok:false};
  const token = crypto.randomUUID();
  momentTargets.set(token,{key:row.key,number:ep.number,at:ep.at,path:ep.path,until:now+60000});
  try {
    await chrome.tabs.create({url:chrome.runtime.getURL("shelf.html#assistant/write/"+token)});
    return {ok:true};
  } catch {
    momentTargets.delete(token);
    return {ok:false};
  }
}
chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  (async () => {
    if (!message || typeof message !== "object") {
      sendResponse({ ok: false, error: "invalid message" });
      return;
    }
    if (message.type === "WATCH_LIST") {
      sendResponse(await saveWatchList(sender, message.payload));
      return;
    }
    if (message.type === "OPEN_SUPPORT") {
      const popup = sender.url === chrome.runtime.getURL("popup.html");
      if (!popup && (!sender.tab || sender.frameId !== 0 || !sender.url?.startsWith("https://www.bilibili.com/")))
        return sendResponse({ok:false});
      const opener = popup ? (await chrome.tabs.query({active:true,currentWindow:true}))[0] : sender.tab;
      const target = {url:chrome.runtime.getURL("support.html")};
      if (opener?.id >= 0) Object.assign(target,{openerTabId:opener.id,windowId:opener.windowId});
      try { await chrome.tabs.create(target); }
      catch { await chrome.tabs.create({url:target.url}); }
      return sendResponse({ok:true});
    }
    if (message.type === "LOCAL_CHECKS" || message.type === "REPAIR_SCHEDULES") {
      if (sender.url?.split("#")[0] !== chrome.runtime.getURL("support.html")) return sendResponse({ok:false});
      try {
        if (message.type === "REPAIR_SCHEDULES") await SupportWorker.repair();
        sendResponse({ok:true,checks:await SupportWorker.inspect()});
      } catch { sendResponse({ok:false}); }
      return;
    }
    if (message.type === "OPEN_MOMENT") {
      sendResponse(await openMoment(sender,message.payload));
      return;
    }
    if (message.type === "TAKE_MOMENT" && sender.url?.split("#")[0] === chrome.runtime.getURL("shelf.html")) {
      const target = momentTargets.get(message.token);
      momentTargets.delete(message.token);
      sendResponse(target && target.until > Date.now() ? {ok:true,target} : {ok:false});
      return;
    }
    if (message.type === "OPEN_SHELF" && sender.tab && isTrustedSender(sender)) {
      const prior = message.payload?.prior;
      const route = typeof prior === "string" && prior.length <= 256 ? "#library/prior/"+encodeURIComponent(prior) : "";
      await chrome.tabs.create({url:chrome.runtime.getURL("shelf.html")+route});
      sendResponse({ok:true});
      return;
    }
    if (message.type === "SAVE_PREFERENCES") {
      sendResponse(await savePreferences(sender, message.edits));
      return;
    }
    if (message.type === "DISCONNECT_LOCAL") {
      if (sender.url?.split("#")[0] !== chrome.runtime.getURL("popup.html")) return sendResponse({ok:false});
      sendResponse(await disconnectLocal());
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
    if (message.type === "OPEN_HUB" && sender.tab && isTrustedSender(sender) && SpoilerHub.validId(message.id)) {
      await chrome.tabs.create({url:chrome.runtime.getURL("hub.html") + "#" + message.id});
      sendResponse({ok:true});
      return;
    }
    if (message.type === "OPEN_DOSSIER" && sender.tab && isTrustedSender(sender) && SpoilerHub.validId(message.pack_id)) {
      const params = new URLSearchParams({ pack: message.pack_id });
      if (Number.isInteger(message.ep) && message.ep >= 1) params.set("ep", String(message.ep));
      if (Number.isInteger(message.ms) && message.ms >= 0) params.set("ms", String(message.ms));
      else if (message.fullEpisode === true) params.set("end", "1");
      await chrome.tabs.create({url:chrome.runtime.getURL("dossier.html") + "?" + params.toString()});
      sendResponse({ok:true});
      return;
    }
    if (message.type === "OPEN_CORRECTIONS" && sender.tab?.id && isTrustedSender(sender)) {
      await chrome.tabs.create({url:chrome.runtime.getURL("corrections.html") + "?tab=" + sender.tab.id});
      sendResponse({ok:true});
      return;
    }
    if (message.type === "LOCAL_FEEDBACK" && sender.tab && isTrustedSender(sender)) {
      const cleaned = sanitizeLocalFeedback(message.payload);
      if (!cleaned) {
        sendResponse({ ok: false, error: "invalid payload" });
        return;
      }
      feedbackQueue = feedbackQueue.catch(() => {}).then(async () => {
        const {feedback} = await chrome.storage.local.get({feedback: []});
        await chrome.storage.local.set({feedback: [...feedback.slice(-499), cleaned]});
      });
      await feedbackQueue;
      sendResponse({ok:true});
      return;
    }
    if (message.type === "SET_BADGE" && sender.tab?.id && isTrustedSender(sender)) {
      const tabId = sender.tab.id;
      const rawCount = message.payload?.count;
      const n = Number.isInteger(rawCount) && rawCount > 0 ? rawCount : 0;
      const text = n ? (n > 999 ? "999+" : String(n)) : "";
      await chrome.action.setBadgeText({ tabId, text });
      sendResponse({ ok: true });
      return;
    }
    if (!isTrustedSender(sender)) {
      sendResponse({ ok: false, error: "unauthorized sender" });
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
      const result = await SpoilerLoopback.check(cfg.apiBase);
      sendResponse({...result,offlineFallback:cfg.offlineFallback});
      return;
    }

    if (message.type === "FILTER_DANMAKU") {
      const checked = sanitizeFilterPayload(message.payload);
      if (!checked) {
        sendResponse({ ok: false, error: "invalid payload" });
        return;
      }
      const override = checked.riskMode;
      const riskMode = ["protect", "balanced", "off"].includes(override) ? override : cfg.riskMode;
      if (!cfg.enabled) {
        sendResponse({ ok: false, disabled: true });
        return;
      }
      const { packId, items, episode, position_ms, startedAt, offlineOnly } = checked;
      await loadStorage();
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
          const apiBase = SpoilerLoopback.endpoint(cfg.apiBase);
          if (!apiBase) throw new Error("无效的本地服务地址");
          const r = await SpoilerLoopback.post(apiBase,"/api/danmaku/filter",{
            pack_id:packId, episode, position_ms, items, risk_mode:riskMode,
            use_context:false, // already evaluated on the full segment in content.js
          },AbortSignal.timeout(timeout));
          if (!r.ok) throw new Error("HTTP " + r.status);
          const {decisions} = await SpoilerLoopback.read(r);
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

    if (message.type === "ASK_QA" || message.type === "GET_RECAP") {
      const ask = message.type === "ASK_QA";
      const payload = ask ? sanitizeQaPayload(message.payload) : sanitizeRecapPayload(message.payload);
      sendResponse(payload ? await companion(cfg,payload,ask) : {ok:false,error:"invalid payload"});
      return;
    }
  })().catch(err => sendResponse({ ok: false, error: String(err) }));
  return true;
});
