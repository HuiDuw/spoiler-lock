/** ISOLATED world. Register the bridge at document_start, mount the panel later. */
(function () {
  const engine = new SpoilerLockStandalone.StandaloneEngine();
  const jobs = new Map();
  // Only the opt-in correction flow keeps recent decisions in this isolated world.
  let recent = [];
  const session = crypto.randomUUID();
  let sequence = 0;
  const videoElement = () => document.querySelector(".bpx-player-video-wrap video, #bilibili-player video, video");
  const defaults = { enabled: true, strict: true, riskMode: "protect", useContext: true, useHistory: false, collectCorrections: false, protection: "auto", runMode: "standalone" };
  let config = { ...defaults };
  let packs = {};
  let bundled = {}, localRegistry, catalog = [], storage = {};
  let manualEpisode = null;
  let selectedPack = "";
  let lastPage = "";
  let count = 0;
  let warning = "";
  let generation = 0;
  const $ = id => document.getElementById("sl-" + id);
  const ready = Promise.all([
    chrome.storage.local.get(defaults).then(value => { config = value; }),
    chrome.storage.local.get(["customPacks","hubPacks","hubCatalog"]),
    fetch(chrome.runtime.getURL("assets/registry.json")).then(r => r.json()),
    fetch(chrome.runtime.getURL("assets/packs_bundle.json"))
      .then(r => r.json()).catch(() => ({})),
  ]).then(([, stored, registry, builtIn]) => {
    bundled = builtIn;
    storage = {...stored,...storage};
    localRegistry = registry;
    catalog = SpoilerHub.latest(registry,storage.hubCatalog).packs;
    packs = SpoilerHub.merge(bundled,storage,registry);
    refresh();
  });

  function send(type, payload) {
    return chrome.runtime.sendMessage({ type, payload }).catch(() => ({ ok: false }));
  }

  function context() {
    const title = document.title.normalize("NFKC").toLowerCase();
    const epItem = document.querySelector("[class*='ep-item'][class*='cursor'], [class*='numberListItem'][class*='select']");
    const match = title.match(/第\s*(\d{1,3})\s*[话集]/) || title.match(/\bEP\s*(\d{1,3})\b/i) || epItem?.textContent.match(/^\s*(\d{1,3})\b/);
    const playing = Number(match?.[1]) || 0;
    // Avoid binding sequels, unrelated videos and unrecognised titles to the original series.
    const auto = config.protection === "auto";
    let pack = auto ? SpoilerHub.match(title,Object.values(packs)) : null;
    const suggestion = auto && !pack ? SpoilerHub.match(title,catalog) : null;
    if (pack && playing > pack.total_episodes) pack = null;
    const page = [location.pathname, new URLSearchParams(location.search).get("p"), pack?.pack_id, playing].join("|");
    if (lastPage !== page) {
      lastPage = page;
      recent = [];
      manualEpisode = null;
      selectedPack = "";
      count = 0;
      if ($("feedback")) $("feedback").textContent = "";
      warning = "";
      clearAnswer();
      send("SET_BADGE", { count });
    }
    if (selectedPack) pack = packs[selectedPack] || null;
    const timed = manualEpisode === null && pack && playing && playing <= pack.total_episodes;
    const video = videoElement();
    const position_ms = timed ? Math.max(0, Math.floor((video?.currentTime || 0) * 1000)) : null;
    return {
      suggestion: !selectedPack && playing <= suggestion?.episodes ? suggestion : null,
      pack, pack_id: pack?.pack_id || "generic", playing, position_ms,
      episode: manualEpisode ?? (pack && playing > pack.total_episodes ? 0 : Math.max(0, playing - 1)),
    };
  }

  function clearAnswer() {
    generation++;
    if ($("answer")) $("answer").textContent = "";
    if ($("query")) $("query").value = "";
  }

  function refresh() {
    const ctx = context();
    if (!$("fab")) return;
    $("fab").textContent = !config.enabled ? "护盾已关闭" : "🛡 " + (ctx.pack ? "进度保护" : "通用保护") + " · 已隐藏 " + count;
    $("mode").textContent = !config.enabled ? "护盾已关闭" : ctx.pack
      ? "《" + ctx.pack.title + "》 · " + (ctx.playing ? "正在播放第 " + ctx.playing + " 集" : "未识别集数")
      : "通用模式 · 识别剧透措辞和暗示，无法核实剧情";
    if ($("pack").options.length !== Object.keys(packs).length + 2) {
      $("pack").replaceChildren(new Option("跟随扩展设置", ""), new Option("通用模式", "generic"),
        ...Object.values(packs).map(p => new Option(p.title, p.pack_id)));
    }
    $("pack").value = selectedPack;
    $("hub").hidden = !config.enabled || !ctx.suggestion;
    if (ctx.suggestion) $("hub").textContent = "查看《" + ctx.suggestion.title + "》知识包 ↗";
    $("progress").hidden = !ctx.pack;
    if (document.activeElement !== $("episode")) $("episode").value = ctx.episode;
    $("episode").max = ctx.pack?.total_episodes || 999;
    $("auto").disabled = manualEpisode === null;
    const hasTimeline = ctx.position_ms != null && ctx.pack.facts.some(f =>
      f.revealed_at_ep === ctx.playing && f.revealed_at_ms != null);
    $("clock").textContent = hasTimeline ? "本集按播放进度解锁 · " + Math.floor(ctx.position_ms / 1000) + " 秒" : "";
    $("correct").hidden = !config.enabled || !config.collectCorrections || !!ctx.pack;
    $("qa").hidden = !config.enabled || !ctx.pack || (!ctx.episode && !hasTimeline);
    $("notice").textContent = warning || (ctx.pack && !ctx.episode && !hasTimeline
      ? "尚未解锁剧情。确认已看完的集数后可提问。" : config.collectCorrections && !ctx.pack ? "已开启本页临时纠错。仅手动确认的原文会保存到设备。" : "仅统计隐藏数量，不保存弹幕原文。");
  }

  chrome.storage.onChanged.addListener((changes, area) => {
    if (area !== "local" || Object.keys(changes).every(key => key === "feedback" || key === "corrections")) return;
    for (const key in defaults) if (key in changes) config[key] = changes[key].newValue ?? defaults[key];
    for (const key of ["customPacks","hubPacks","hubCatalog"]) {
      if (changes[key]) storage[key] = changes[key].newValue;
    }
    if (changes.hubCatalog && localRegistry) {
      catalog = SpoilerHub.latest(localRegistry,storage.hubCatalog).packs;
      if (Object.keys(changes).length === 1) return refresh();
    }
    if ((changes.customPacks || changes.hubPacks) && localRegistry) {
      packs = SpoilerHub.merge(bundled,storage,localRegistry);
      $("pack")?.replaceChildren();
      lastPage = "";
    }
    if (!config.enabled || !config.collectCorrections || changes.protection) {
      recent = [];
      for (const job of jobs.values()) job.items = job.capture = null;
    }
    if (changes.protection) {
      selectedPack = "";
      manualEpisode = null;
    }
    clearAnswer();
    refresh();
  });

  chrome.runtime.onMessage.addListener((message, sender, respond) => {
    if (sender.url?.split("?")[0] !== chrome.runtime.getURL("corrections.html") ||
        message.type !== "RECENT_DECISIONS") return;
    const ctx = context();
    const video = videoElement();
    if (!config.enabled || !config.collectCorrections || ctx.pack || !video) {
      respond({available:false});
      return;
    }
    const now = Math.floor(video.currentTime * 1000);
    const rows = recent.filter(r => r.position_ms <= now && r.position_ms >= now - 30000)
      .sort((a,b) => b.position_ms - a.position_ms);
    // The list contains no text. Recheck playback on individual reveal and save.
    if (message.id != null) respond(rows.find(r => r.id === message.id) || null);
    else respond({available:true, rows:rows.map(({id, kind, position_ms}) => ({id, kind, position_ms}))});
  });

  function reply(requestId, patch) {
    window.postMessage({ type: "SPOILER_LOCK_FILTER_RESULT", requestId, strict: config.strict, ...patch }, location.origin);
  }

  async function run(requestId, items) {
    await ready;
    if (!config.enabled) return reply(requestId, { disabled: true });
    if (!document.title && document.readyState === "loading") {
      // Early player requests can precede the title; bound the wait within the segment budget.
      await new Promise(resolve => {
        const timer = setTimeout(done, 120);
        function done() {
          clearTimeout(timer);
          document.removeEventListener("DOMContentLoaded", done);
          resolve();
        }
        document.addEventListener("DOMContentLoaded", done);
      });
    }
    const ctx = context();
    const { pack_id } = ctx;
    // The first pass sees the original segment. Never rebuild a window from worker chunks.
    const genericTimed = !ctx.pack && manualEpisode === null && ctx.playing && config.useContext && config.riskMode !== "off";
    const position_ms = genericTimed ? 0 : ctx.position_ms;
    const episode = position_ms == null ? ctx.episode : ctx.playing;
    const current = generation;
    const capture = config.collectCorrections && !ctx.pack ? new Map() : null;
    jobs.set(requestId, {current, capture, items: capture ? items : null, episode: ctx.playing,
      risk_mode: config.riskMode, mode: config.runMode});
    // A discarded page request may never send an acknowledgement.
    if (capture) setTimeout(() => jobs.delete(requestId), 5000);
    const groups = new Map();
    const byId = new Map();
    for (const item of items) {
      // Identical text before and after a reveal can have opposite decisions.
      const key = position_ms == null ? item.text : JSON.stringify([item.text, item.video_time_sec]);
      if (!groups.has(key)) groups.set(key, { item, ids: [] });
      groups.get(key).ids.push(item.id);
      byId.set(item.id, groups.get(key));
    }
    const unique = Array.from(groups.values(), g => g.item);
    const pending = new Map(unique.map(item => [item.id, item]));
    function publish(decisions) {
      const blockedIds = [], safeIds = [];
      for (const d of decisions) {
        const item = pending.get(d.id);
        if (!item) continue;
        pending.delete(d.id);
        const target = d.blocked ? blockedIds : safeIds;
        for (const id of byId.get(item.id).ids) {
          target.push(id);
          if (capture) capture.set(id, d.blocked ? "fp" : "fn");
        }
      }
      reply(requestId, { blockedIds, safeIds, done: !pending.size });
    }

    // Finish cheap decisions across the entire segment before the first model call.
    const fast = engine.filterBatchStandalone(
      pack_id, episode, genericTimed && config.useHistory ? items : unique, packs, true,
      position_ms, true, config.riskMode, config.useContext, config.useHistory
    );
    publish(fast.decisions);
    const remaining = [...pending.values()];
    for (let i = 0; i < remaining.length; i += 96) {
      const result = await send("FILTER_DANMAKU", { pack_id, episode, position_ms, items: remaining.slice(i, i + 96) });
      if (!jobs.has(requestId)) return;
      if (!config.enabled) {
        jobs.delete(requestId);
        return reply(requestId, { disabled: true });
      }
      if (current !== generation || !result?.ok || !result.data?.decisions) break;
      publish(result.data.decisions);
    }
    if (pending.size) reply(requestId, { done: true });
  }

  window.addEventListener("message", event => {
    if (event.source !== window || !event.data) return;
    const { type, requestId, items } = event.data;
    if (type === "SPOILER_LOCK_DECODE_ERROR") {
      warning = "无法解析弹幕，此段未过滤。";
      refresh();
    } else if (type === "SPOILER_LOCK_FILTER_REQUEST" && Array.isArray(items)) {
      run(requestId, items).catch(() => reply(requestId, { done: true }));
    } else if (type === "SPOILER_LOCK_APPLIED" && jobs.has(requestId)) {
      const job = jobs.get(requestId);
      jobs.delete(requestId);
      if (job.current !== generation) return;
      if (job.capture && config.collectCorrections && !event.data.undecided) {
        for (const item of job.items) {
          const kind = job.capture.get(item.id);
          if (!kind || !Number.isFinite(item.video_time_sec) || typeof item.text !== "string" ||
              item.text.length > 192) continue;
          recent.push({id:session + '-' + (++sequence), kind, episode:job.episode, position_ms:Math.round(item.video_time_sec * 1000),
            mode:job.mode, risk_mode:job.risk_mode, text:item.text.trim()});
        }
        recent = recent.slice(-4000);
      }
      count += event.data.count;
      if (event.data.undecided) {
        warning = "部分弹幕未完成检测，已" + (event.data.strict ? "隐藏" : "放行") + " " + event.data.undecided + " 条。";
      }
      send("SET_BADGE", { count });
      refresh();
    }
  });

  function mount() {
    const root = document.createElement("div");
    root.id = "sl-overlay-root";
    root.innerHTML = '<style>' +
      '#sl-overlay-root{position:fixed;right:20px;bottom:24px;z-index:99999;font:13px/1.6 system-ui;color:#e6edf7;text-align:right}' +
      '#sl-overlay-root [hidden]{display:none!important}#sl-overlay-root button,#sl-overlay-root input{border-radius:7px;padding:6px 10px;font:inherit}' +
      '#sl-overlay-root button{background:#ffac49;color:#211404;cursor:pointer;border:0}#sl-overlay-root button:disabled{opacity:.5}' +
      '#sl-overlay-root input{background:#090b10;color:white;border:1px solid #394356}#sl-episode{width:52px}' +
      '#sl-overlay-root #sl-fab{border-radius:20px;background:#19150f;color:#ffac49;border:1px solid #ffac49}' +
      '#sl-drawer{width:min(330px,85vw);background:#11151f;text-align:left;border:1px solid #313b4e;border-radius:14px;padding:16px;margin-bottom:10px;box-shadow:0 8px 30px #0005}' +
      '#sl-progress,#sl-qa,#sl-notice{margin-top:12px}#sl-notice{color:#b2bfd1}#sl-query{width:68%}#sl-answer{max-height:28vh;overflow:auto;white-space:pre-wrap}</style>' +
      '<div id="sl-drawer" hidden><strong id="sl-mode"></strong>' +
      '<div style="margin-top:8px"><label>当前页面 <select id="sl-pack" style="max-width:75%;color:#e6edf7;background:#171d2b;border:1px solid #394356;padding:5px"></select></label></div>' +
      '<button hidden id="sl-hub" style="margin-top:10px"></button>' +
      '<div id="sl-progress"><label>已看完 <input id="sl-episode" type="number" min="0"> 集 </label><button id="sl-auto">恢复自动</button><div id="sl-clock"></div></div>' +
      '<div id="sl-qa"><input id="sl-query" placeholder="询问已看完的剧情" maxlength="500"> <button id="sl-ask">提问</button><div id="sl-answer"></div></div>' +
      '<div style="margin-top:10px"><button id="sl-fp">反馈误拦</button> <button id="sl-fn">反馈漏拦</button> <span id="sl-feedback" role="status"></span></div>' +
      '<button id="sl-correct" hidden style="margin-top:10px">逐条纠错 · 最近 30 秒</button>' +
      '<div id="sl-notice"></div></div><button id="sl-fab">护盾加载中</button>';
    document.body.appendChild(root);
    for (const id of ["fp", "fn"]) $(id).onclick = async event => {
      if (!event.isTrusted) return;
      const ctx = context();
      const row = {kind: id, pack_id: ctx.pack_id, episode: ctx.position_ms == null ? ctx.episode : ctx.playing,
        position_ms: ctx.position_ms, mode: config.runMode, strict: config.strict};
      const result = await send("LOCAL_FEEDBACK", row);
      $("feedback").textContent = result.ok ? "已记录进度，不含原文" : "保存失败";
    };
    $("correct").onclick = event => {
      if (event.isTrusted && config.collectCorrections) send("OPEN_CORRECTIONS", {});
    };
    $("hub").onclick = event => {
      const entry = context().suggestion;
      if (event.isTrusted && entry) chrome.runtime.sendMessage({type:"OPEN_HUB",id:entry.id});
    };
    $("fab").onclick = () => { refresh(); $("drawer").hidden = !$("drawer").hidden; };
    $("pack").onchange = e => {
      selectedPack = e.target.value;
      manualEpisode = null;
      clearAnswer();
      refresh();
    };
    $("episode").onchange = e => {
      const n = e.target.valueAsNumber;
      if (Number.isInteger(n) && n >= 0 && n <= Number(e.target.max)) manualEpisode = n;
      e.target.blur();
      clearAnswer();
      refresh();
    };
    $("auto").onclick = () => { manualEpisode = null; clearAnswer(); refresh(); };
    $("ask").onclick = async () => {
      const ctx = context();
      const { pack, position_ms } = ctx;
      const episode = position_ms == null ? ctx.episode : ctx.playing;
      const query = $("query").value.trim();
      if (!query || !pack || !episode || !config.enabled) return;
      const version = generation;
      $("answer").textContent = "查询中…";
      const result = await send("ASK_QA", { pack_id: pack.pack_id, episode, position_ms, query });
      refresh();
      if (version === generation && (position_ms == null || context().position_ms >= position_ms)) $("answer").textContent = result?.data?.answer || "暂时无法查询，请检查引擎连接。";
    };
    refresh();
    // Bilibili switches episodes without a full navigation.
    document.addEventListener("seeking", event => {
      if (event.target instanceof HTMLVideoElement) clearAnswer();
    }, true);
    setInterval(() => {
      const before = lastPage;
      context();
      if (before !== lastPage || !$("drawer").hidden) refresh();
    }, 500);
  }

  if (document.body) mount();
  else document.addEventListener("DOMContentLoaded", mount, { once: true });
})();
