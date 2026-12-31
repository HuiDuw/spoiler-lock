/** ISOLATED world. Register the bridge at document_start, mount the panel later. */
(function () {
  const engine = new SpoilerLockStandalone.StandaloneEngine();
  const jobs = new Map();
  const inFlight = new Set();
  const MAX_ACTIVE_JOBS = 16;
  const MAX_BRIDGE_ITEMS = 5000;
  // Only the opt-in correction flow keeps recent decisions in this isolated world.
  let recent = [];
  let pageRisk = "";
  let total = 0, incomplete = 0;
  let trial = null;
  let watchList = [];
  let watchUnavailable = false;
  let skippedByWork = new Map();
  let linkStates = new Map(), episodeRoutes = new Map();
  let receivedRows = false, receivedUpdates = false;
  let gapMemo = null;
  let trustedGap = 0;
  let lastBoundary = "";
  let watchMeter = false;
  let viewing = null;
  const session = crypto.randomUUID();
  let sequence = 0;
  let sawPlayer = false;
  function videoElement() {
    const player = document.querySelector("#bilibili-player") || document.querySelector(".bpx-player-video-wrap");
    if (player) {
      sawPlayer = true;
      return player.querySelector(".bpx-player-video-wrap video") || player.querySelector("video");
    }
    // During a player swap the only remaining video may be an unrelated preview.
    if (sawPlayer) return null;
    const videos = document.querySelectorAll("video");
    return videos.length === 1 ? videos[0] : null;
  }

  function forgetRecent() {
    recent = [];
    for (const job of jobs.values()) job.items = job.capture = null;
  }

  const defaults = { dock: "right", compact: false, enabled: true, strict: true, offlineFallback: false, riskMode: "protect", useContext: true, useHistory: false, collectCorrections: false, protection: "auto", runMode: "standalone", shieldComments: true, shieldRecommendations: true, shieldEpisodeTitles: true };
  let config = { ...defaults };
  let packs = {};
  let bundled = {}, localRegistry, catalog = [], storage = {};
  let customKeywords = { global: [], works: {} };
  let manualEpisode = null;
  let selectedPack = "";
  let lastPage = "";
  let syncBookmark = () => {};
  let playbackCheck = () => ({record:"starting"});
  let lastVideo = null;
  let lastRoute = "", lastEvidence = "", staleEvidence = "";
  let question = 0;
  let count = 0;
  let pageHiddenCount = 0;
  let blockedBuckets = new Map();
  let heatmapNote = "";
  let warning = "";
  let generation = 0;
  const $ = id => document.getElementById("sl-" + id);
  function activeKeywords(ctx = context()) {
    if (typeof PageShield === "undefined" || !PageShield.collectActiveKeywords) return [];
    return PageShield.collectActiveKeywords(customKeywords, ctx.work?.key, ctx.pack_id);
  }
  async function mutateCustomKeywords(transform) {
    const runUpdate = async () => {
      const stored = await chrome.storage.local.get({ customKeywords: { global: [], works: {} } });
      const base = stored.customKeywords || { global: [], works: {} };
      const next = transform(base);
      customKeywords = next;
      await chrome.storage.local.set({ customKeywords: next });
      return next;
    };
    if (navigator.locks?.request) {
      return navigator.locks.request("spoilerlock-keywords", runUpdate);
    }
    return runUpdate();
  }
  const pageShield = typeof SpoilerLockPageShield === "undefined"
    ? (typeof PageShield !== "undefined" ? PageShield.createController({
        engine,
        getPacks: () => packs,
        getContext: () => {
          const ctx = context();
          return { ...ctx, manualEpisode, config, pageRisk, customKeywords: activeKeywords(ctx) };
        },
        filterChunks: payload => send("FILTER_DANMAKU", payload),
        onCountChange: n => {
          pageHiddenCount = n;
          if ($("page-shield")) renderPageShieldLine();
        },
      }) : null)
    : null;
  function renderHeatmap(ctx = context()) {
    const box = $("heatmap");
    const barsEl = $("hm-bars");
    const detailEl = $("hm-detail");
    if (!box || !barsEl) return;
    if (!config.enabled || !blockedBuckets.size) {
      box.hidden = true;
      return;
    }
    box.hidden = false;
    const video = videoElement();
    const videoDurMin = Math.floor((video?.duration || 0) / 60);
    const curMin = video && Number.isFinite(video.currentTime) ? Math.floor(video.currentTime / 60) : -1;
    const maxMinInData = Math.max(0, ...blockedBuckets.keys());
    const span = Math.max(maxMinInData + 1, videoDurMin + 1, 12);
    const bucketCount = Math.min(24, span);
    const binSize = Math.ceil(span / bucketCount);
    const bins = Array.from({ length: bucketCount }, () => ({ hits: 0, startMin: 0 }));
    for (let i = 0; i < bucketCount; i++) bins[i].startMin = i * binSize;

    let peakMin = 0, peakHits = 0, totalHits = 0;
    for (const [minute, hits] of blockedBuckets.entries()) {
      totalHits += hits;
      if (hits > peakHits) {
        peakHits = hits;
        peakMin = minute;
      }
      const b = Math.min(bucketCount - 1, Math.floor(minute / binSize));
      bins[b].hits += hits;
    }
    const maxBinHits = Math.max(1, ...bins.map(b => b.hits));
    if ($("hm-title")) $("hm-title").textContent = `本集剧透分布 (${totalHits} 条)`;
    if ($("hm-peak")) $("hm-peak").textContent = peakHits ? `峰值 ${String(peakMin).padStart(2, "0")}:00 (${peakHits} 条)` : "";
    if (detailEl) {
      detailEl.hidden = !heatmapNote;
      detailEl.textContent = heatmapNote;
    }
    barsEl.replaceChildren();
    for (const b of bins) {
      const endMin = b.startMin + binSize - 1;
      const isCurrent = curMin >= b.startMin && curMin <= endMin;
      const bar = document.createElement("button");
      bar.type = "button";
      bar.className = "sl-hm-bar" + (b.hits > 0 ? " hit" : "") + (isCurrent ? " current" : "");
      bar.dataset.startMin = String(b.startMin);
      bar.style.height = (b.hits ? Math.max(22, Math.round((b.hits / maxBinHits) * 100)) : 12) + "%";
      const rangeText = binSize === 1 ? `第 ${b.startMin} 分钟` : `第 ${b.startMin}~${endMin} 分钟`;
      const desc = `${rangeText}：拦截 ${b.hits} 条剧透`;
      bar.title = desc;
      bar.setAttribute("aria-label", desc);
      bar.addEventListener("click", () => {
        const v = videoElement();
        if (v && Number.isFinite(v.duration) && v.duration > 0) {
          v.currentTime = Math.min(b.startMin * 60, Math.max(0, v.duration - 1));
          heatmapNote = `已定位第 ${String(b.startMin).padStart(2, "0")}:00 附近 · 本段拦截 ${b.hits} 条剧透`;
        } else {
          heatmapNote = `${rangeText} · 本段拦截 ${b.hits} 条剧透`;
        }
        renderHeatmap(context());
      });
      barsEl.appendChild(bar);
    }
  }
  function renderPageShieldLine(ctx = context()) {
    const line = $("page-shield");
    if (!line) return;
    const anyPageShield = config.shieldComments || config.shieldRecommendations || config.shieldEpisodeTitles !== false;
    if (!config.enabled || !anyPageShield) {
      line.hidden = true;
      return;
    }
    line.hidden = false;
    if (typeof PageShield !== "undefined" && PageShield.shouldAutoPause({ ...ctx, manualEpisode })) {
      line.textContent = "已看完本剧 · 评论与推荐防护已自动暂停";
      return;
    }
    line.textContent = "页面已遮罩 " + pageHiddenCount + " 条剧透内容";
  }
  function readRows(value = []) {
    try {
      watchList = WatchShelf.validate(value);
      watchUnavailable = false;
    } catch {
      watchList = [];
      watchUnavailable = true;
      trustedGap = 0;
      manualEpisode = null;
    }
  }
  function readPlaybackHints(value) {
    skippedByWork = new Map();
    linkStates = new Map();
    if (!value || typeof value !== "object") return;
    for (const [key,state] of Object.entries(value)) {
      if (Array.isArray(state?.skipped)) skippedByWork.set(key,state.skipped);
      if (state?.nextLink) linkStates.set(key,{nextLink:state.nextLink,skipped:state.skipped});
    }
  }
  const ready = Promise.all([
    chrome.storage.local.get(defaults).then(value => { config = value; }),
    chrome.storage.local.get(["customPacks","hubPacks","hubCatalog","trial","watchList","watchUpdates","watchMeter","customKeywords"]),
    fetch(chrome.runtime.getURL("assets/registry.json")).then(r => r.json()),
    fetch(chrome.runtime.getURL("assets/packs_bundle.json"))
      .then(r => r.json()).catch(() => ({})),
  ]).then(([, stored, registry, builtIn]) => {
    bundled = builtIn;
    trial = stored.trial;
    if (!receivedRows) readRows(stored.watchList);
    if (!receivedUpdates) readPlaybackHints(stored.watchUpdates);
    episodeRoutes = WatchShelf.episodeRoutes(watchList,linkStates);
    watchMeter = stored.watchMeter;
    customKeywords = stored.customKeywords || { global: [], works: {} };
    storage = {customPacks:stored.customPacks,hubPacks:stored.hubPacks,hubCatalog:stored.hubCatalog,...storage};
    localRegistry = registry;
    catalog = SpoilerHub.latest(registry,storage.hubCatalog).packs;
    packs = SpoilerHub.merge(bundled,storage,registry);
    refresh();
  });

  function send(type, payload) {
    return chrome.runtime.sendMessage({ type, payload }).catch(() => ({ ok: false }));
  }

  function priorGap(follow,playing) {
    if (!follow || playing < 2) return null;
    const skipped = skippedByWork.get(follow.key);
    if (gapMemo?.follow !== follow || gapMemo.playing !== playing || gapMemo.skipped !== skipped)
      gapMemo = {follow,playing,skipped,value:WatchShelf.playbackGap(follow,playing,skipped)};
    return gapMemo.value;
  }

  function context() {
    const title = document.title.normalize("NFKC").toLowerCase().trim();
    const selected = document.querySelectorAll(
      "[class*='ep-item'][class*='cursor'], [class*='numberListItem'][class*='select']");
    const labels = Array.from(selected,node => node.textContent);
    const info = SpoilerHub.playback(title,labels);
    const watch = SpoilerHub.playback(title,labels,true);
    const route = location.pathname + "|" + (new URLSearchParams(location.search).get("p") || "");
    // The router can switch episode URLs before the old title/selection disappears.
    // Never use that earlier episode to unlock the new page, even on the first fetch.
    const evidence = JSON.stringify([title, info.episode, info.conflict, watch.episode, watch.conflict]);
    if (lastRoute && route !== lastRoute && evidence === lastEvidence) staleEvidence = evidence;
    lastRoute = route;
    lastEvidence = evidence;
    if (staleEvidence !== evidence) staleEvidence = "";
    const auto = config.protection === "auto";
    const matched = SpoilerHub.match(title,Object.values(packs));
    const work = WatchShelf.identify(document.title, matched, staleEvidence || watchUnavailable ? 0 : watch.episode, location.href,watchList,episodeRoutes);
    const routeConflict = !work && watch.episode && episodeRoutes.has(location.pathname.replace(/\/$/,""));
    const playing = watchUnavailable || staleEvidence || watch.conflict || routeConflict ? 0 : info.episode;
    const follow = work && watchList.find(row => row.key === work.key);
    let pack = auto ? matched : null;
    const suggestion = auto && !staleEvidence && !pack ? SpoilerHub.match(title,catalog) : null;
    const outOfRange = pack && playing > pack.total_episodes;
    if (outOfRange) pack = null;
    const page = [route, pack?.pack_id, playing, info.conflict, work?.key, work?.number, !!staleEvidence,watchUnavailable].join("|");
    if (lastPage !== page) {
      lastPage = page;
      lastBoundary = "";
      trustedGap = 0;
      gapMemo = null;
      forgetRecent();
      manualEpisode = null;
      selectedPack = "";
      count = total = incomplete = 0;
      pageRisk = "";
      if ($("policy-note")) $("policy-note").textContent = "";
      if ($("feedback")) $("feedback").textContent = "";
      if ($("watch-note")) $("watch-note").textContent = "";
      clearAnswer();
      send("SET_BADGE", { count });
      pageHiddenCount = 0;
      blockedBuckets = new Map();
      heatmapNote = "";
      pageShield?.resetCache();
      pageShield?.clearMasks();
    }
    if (selectedPack) pack = packs[selectedPack] || null;
    const prior = manualEpisode === null ? priorGap(follow,playing) : null;
    if (trustedGap !== prior?.number) trustedGap = 0;
    const gap = trustedGap ? null : prior;
    let progressNote = "";
    if (manualEpisode === null) {
      if (watchUnavailable) progressNote = "本机片单读取异常，暂停记录与自动解锁。请打开追番中心核对记录。";
      else if (staleEvidence) progressNote = "切集后仍显示旧标题，按未看完任何一集保护。请确认作品和集号。";
      else if (info.conflict) progressNote = "检测到多个集号，已暂停按集号解锁。请核对已看完的集数。";
      else if (routeConflict) progressNote = "分集地址与本机记录冲突，已暂停记录和自动解锁。请核对作品和集号。";
      else if (outOfRange && !selectedPack) progressNote = "当前集数超出知识包范围，已使用通用保护。";
      else if (pack && playing > pack.total_episodes) progressNote = "当前集数超出知识包范围，请手动确认进度。";
      else if (gap) {
        const status = {missing:"没有观看记录",unfinished:"还没看完",skipped:"已跳过"}[gap.reason];
        const limit = gap.number > 1 ? "剧情只解锁到第 "+(gap.number-1)+" 集。" : "剧情保持锁定。";
        progressNote = "第 "+gap.number+" 集"+status+"。"+(pack ? limit : "按较早进度保护选集和后续弹幕。");
      } else if (trustedGap) progressNote = "仅本页确认已看过前 "+(playing-1)+" 集，片单进度未改变。";
    }
    const timed = manualEpisode === null && !gap && pack && playing && playing <= pack.total_episodes;
    const episode = manualEpisode ?? (pack && playing > pack.total_episodes ? 0 :
      Math.max(0,(gap?.number ?? playing)-1));
    // A completion/undo in another tab can change the safe prefix mid-page. Ordinary
    // position writes must not cancel answers, player tracking or in-flight filtering.
    const boundary = [pack?.pack_id,episode,manualEpisode,gap?.number,trustedGap].join("|");
    if (lastBoundary && boundary !== lastBoundary) {
      forgetRecent();
      clearAnswer();
      pageShield?.resetCache(true);
    }
    lastBoundary = boundary;
    const video = videoElement();
    if (lastVideo && video !== lastVideo) {
      clearAnswer(false);
      forgetRecent();
    }
    lastVideo = video;
    if (timed && !video && sawPlayer && !progressNote) {
      progressNote = "等待正片播放器就绪，本集进度暂按 0 秒保护。";
    }
    const position_ms = timed ? Math.max(0, Math.floor((video?.currentTime || 0) * 1000)) : null;
    return {
      suggestion: !selectedPack && playing <= suggestion?.episodes ? suggestion : null,
      work, follow, pack, pack_id: pack?.pack_id || "generic", playing, position_ms, progressNote,
      episode, gap, prior, watchUnavailable,
    };
  }

  let copyAnswerResetTimer = null;

  function setAnswerDisplay(text, copyable = false) {
    if (copyAnswerResetTimer) {
      clearTimeout(copyAnswerResetTimer);
      copyAnswerResetTimer = null;
    }
    if ($("answer")) $("answer").textContent = text;
    if ($("answer-tools")) $("answer-tools").hidden = !copyable || !text;
    if ($("copy-answer")) $("copy-answer").textContent = "复制安全回答";
  }

  function clearAnswer(resetBatch = true) {
    if (resetBatch) {
      generation++;
      warning = "";
    }
    question++;
    setAnswerDisplay("", false);
    if ($("query")) $("query").value = "";
  }

  function renderKeywords(ctx = context()) {
    const box = $("keywords-box");
    if (!box) return;
    const workKey = ctx.work?.key || (ctx.pack_id && ctx.pack_id !== "generic" ? "pack:" + ctx.pack_id : "");
    const scopeEl = $("kw-scope");
    if (scopeEl && scopeEl.options[0]) {
      scopeEl.options[0].disabled = !workKey;
      if (!workKey && scopeEl.value === "work") scopeEl.value = "global";
    }
    const norm = list => (typeof PageShield !== "undefined" && PageShield.normalizeKeywordList
      ? PageShield.normalizeKeywordList(list) : (Array.isArray(list) ? list : []));
    const globalList = norm(customKeywords?.global);
    const workList = workKey ? norm(customKeywords?.works?.[workKey]) : [];
    const activeTotal = activeKeywords(ctx).length;
    if ($("kw-count")) $("kw-count").textContent = String(activeTotal);
    const listEl = $("kw-list");
    if (!listEl) return;
    const items = [
      ...workList.map(word => ({ word, scope: "work", key: workKey })),
      ...globalList.map(word => ({ word, scope: "global", key: "" })),
    ];
    listEl.replaceChildren();
    if (!items.length) {
      const empty = document.createElement("small");
      empty.textContent = "添加后将同时拦截弹幕、评论、推荐与未解锁选集标题。";
      listEl.appendChild(empty);
      return;
    }
    for (const item of items) {
      const tag = document.createElement("span");
      tag.className = "sl-kw-tag";
      tag.textContent = (item.scope === "global" ? "[全局] " : "[本番] ") + item.word;
      const del = document.createElement("button");
      del.type = "button";
      del.textContent = "×";
      del.setAttribute("aria-label", "删除屏蔽词 " + item.word);
      del.onclick = async () => {
        await mutateCustomKeywords(base => {
          const next = {
            global: [...(base.global || [])],
            works: { ...(base.works || {}) },
          };
          if (item.scope === "global") {
            next.global = next.global.filter(w => w.toLowerCase() !== item.word.toLowerCase());
          } else if (item.key && next.works[item.key]) {
            next.works[item.key] = next.works[item.key].filter(w => w.toLowerCase() !== item.word.toLowerCase());
            if (!next.works[item.key].length) delete next.works[item.key];
          }
          return next;
        });
        pageShield?.resetCache();
        refresh();
      };
      tag.appendChild(del);
      listEl.appendChild(tag);
    }
  }
  // Only look for a matching edition while the viewer has opened the controls.
  // Keep the match in the isolated world and confirm its name outside the page DOM.
  let pendingLookup = null, linking = false;
  function pendingRequest(ctx) {
    if (!ctx.work || ctx.follow || !watchList.length || !ctx.work.path.startsWith("/bangumi/play/") ||
        (!ctx.work.path.startsWith("/bangumi/play/ep") && !watchList.some(WatchShelf.pending))) return null;
    const raw = WatchShelf.identify(document.title,null,ctx.work.number,location.href,watchList,episodeRoutes);
    if (!raw || raw.path !== ctx.work.path) return null;
    return {...ctx.work,detected:raw.title};
  }
  function showPendingLink(ctx) {
    const button = $("link-pending");
    if (!button) return;
    const request = !$("drawer").hidden && pendingRequest(ctx);
    if (!request) { pendingLookup = null; button.hidden = true; return; }
    const signature = JSON.stringify(request);
    if (pendingLookup?.signature !== signature) {
      const lookup = pendingLookup = {signature,checking:true};
      const finish = result => {
        if (pendingLookup !== lookup) return;
        lookup.checking = false;
        lookup.candidate = result?.ok ? result.candidate : null;
        refresh();
      };
      const timeout = setTimeout(()=>finish(null),2500);
      send("WATCH_LIST",{...request,type:"pendingMatch"}).then(result => {
        clearTimeout(timeout);
        if (lookup.checking) finish(result);
      });
    }
    button.hidden = !pendingLookup.candidate;
    button.disabled = linking;
    const label = pendingLookup.candidate?.kind === "continue" ? "接到已有追番" : "关联待看并追番";
    if (button.textContent !== label) button.textContent = label;
    return !button.hidden;
  }
  function refresh(ctx = context()) {
    if (!$("fab")) return;
    const root = $("overlay-root");
    root.dataset.dock = config.dock === "left" ? "left" : "right";
    root.dataset.enabled = String(config.enabled);
    const label = !config.enabled ? "护盾已关闭" : (ctx.gap ? "跳集保护" : ctx.pack ? "进度保护" : "通用保护") + " · 已隐藏 " + count;
    $("fab-label").textContent = label;
    $("fab-label").hidden = config.compact;
    $("fab").setAttribute("aria-label", label);
    $("fab").title = label;
    $("checked").textContent = total;
    $("hidden").textContent = count;
    $("pending").textContent = incomplete;
    renderHeatmap(ctx);
    renderPageShieldLine(ctx);
    pageShield?.schedule();
    $("quick").hidden = !config.enabled || !!ctx.pack;
    const policy = ctx.follow?.policy;
    const globalLabel = (policy ? "作品设置 · " : "跟随全局 · ") +
      ({protect:"保护优先", balanced:"平衡", off:"基础"})[policy || config.riskMode];
    const candidate = showPendingLink(ctx);
    $("follow").disabled = linking || !!pendingLookup?.checking || !ctx.work || ctx.follow?.active === false;
    const followLabel = pendingLookup?.checking ? "核对片单中…" : candidate ? "单独加入" : watchUnavailable ? "片单待核对" : !ctx.work ? "未识别作品或集号" :
      !ctx.follow ? "＋ 加入追番" : ctx.follow.active ? "记录到这里" : "记录已暂停";
    if ($("follow").textContent !== followLabel) $("follow").textContent = followLabel;
    const saved = ctx.follow && WatchShelf.episode(ctx.follow,ctx.work.number);
    $("resume").hidden = !saved?.at;
    if (saved?.at) $("resume").textContent = "跳到 " + WatchShelf.clock(saved.at);
    const momentButton = $("write-moment");
    const media = videoElement();
    momentButton.hidden = !saved || !ctx.follow.active || !!ctx.prior || !media ||
      !Number.isFinite(media.currentTime) || media.currentTime < saved.at ||
      saved.path !== ctx.work.path || saved.path.startsWith("/bangumi/play/ss") ||
      ctx.follow.episodes.some(ep=>ep !== saved && ep.path === saved.path) ||
      !WatchShelf.visibleAt(WatchShelf.continuousPoint(ctx.follow,skippedByWork.get(ctx.follow.key)),saved);
    if (!momentButton.hidden) {
      const label = media.paused ? "写便签 · "+WatchShelf.clock(saved.at)+" ↗" : "暂停并写便签 ↗";
      if (momentButton.textContent !== label) momentButton.textContent = label;
    }
    renderKeywords(ctx);
    if ($("risk").options[0].text !== globalLabel) $("risk").options[0].text = globalLabel;
    if ($("risk").value !== pageRisk) $("risk").value = pageRisk;
    $("mode").textContent = !config.enabled ? "护盾已关闭" : ctx.pack
      ? "《" + ctx.pack.title + "》 · " + (manualEpisode !== null ? "手动确认已看完 " + manualEpisode + " 集" :
        ctx.playing ? "正在播放第 " + ctx.playing + " 集" : "未识别集数")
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
    $("auto").disabled = manualEpisode === null && !trustedGap;
    const hasTimeline = ctx.position_ms != null && (ctx.pack?.facts || []).some(f =>
      f.revealed_at_ep === ctx.playing && f.revealed_at_ms != null);
    $("clock").textContent = hasTimeline ? "本集按播放进度解锁 · " + Math.floor(ctx.position_ms / 1000) + " 秒" : "";
    $("correct").hidden = !config.enabled || !config.collectCorrections || !!ctx.pack;
    $("qa").hidden = !config.enabled || !ctx.pack || (!ctx.episode && !hasTimeline);
    if ($("dossier")) $("dossier").disabled = !config.enabled || !ctx.pack || (!ctx.episode && !hasTimeline);
    $("progress-note").hidden = !ctx.progressNote || !config.enabled;
    if ($("progress-note").textContent !== ctx.progressNote) $("progress-note").textContent = ctx.progressNote;
    showGapActions(ctx);
    syncBookmark(ctx);
    $("notice").textContent = warning || (ctx.pack && !ctx.episode && !hasTimeline
      ? "尚未解锁剧情。确认已看完的集数后可提问。" : config.collectCorrections && !ctx.pack ? "已开启本页临时纠错。仅手动确认的原文会保存到设备。" : "弹幕统计不保存原文。");
  }

  chrome.storage.onChanged.addListener((changes, area) => {
    if (area !== "local") return;
    if (changes.trial) trial = changes.trial.newValue;
    if (changes.watchMeter) {
      watchMeter = changes.watchMeter.newValue;
      viewing = null;
    }
    if (changes.watchList || changes.watchSources || changes.watchStatuses || changes.watchUpdates) {
      if (changes.watchList) { receivedRows = true; readRows(changes.watchList.newValue); }
      if (changes.watchUpdates) { receivedUpdates = true; readPlaybackHints(changes.watchUpdates.newValue); }
      if (changes.watchUpdates || changes.watchList) episodeRoutes = WatchShelf.episodeRoutes(watchList,linkStates);
      gapMemo = null;
      pendingLookup = null;
      if (viewing && !watchList.some(r => r.key === viewing.key && r.active)) viewing = null;
      refresh();
    }
    if (changes.customKeywords) {
      customKeywords = changes.customKeywords.newValue || { global: [], works: {} };
      pageShield?.resetCache();
      refresh();
    }
    // Feedback, trial counters and visual preferences must not invalidate in-flight filtering.
    const keys = Object.keys(changes).filter(k => Object.hasOwn(defaults, k) ||
      ["customPacks","hubPacks","hubCatalog"].includes(k));
    if (!keys.length) return;
    for (const key in defaults) if (key in changes) config[key] = changes[key].newValue ?? defaults[key];
    if (keys.every(k => k === "dock" || k === "compact")) return refresh();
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
      forgetRecent();
    }
    if (changes.protection) {
      selectedPack = "";
      manualEpisode = null;
    }
    clearAnswer();
    pageShield?.resetCache();
    refresh();
  });

  chrome.runtime.onMessage.addListener((message, sender, respond) => {
    if (message?.type === "CHECK_PLAYBACK" && sender.id === chrome.runtime.id &&
        sender.url?.split("#")[0] === chrome.runtime.getURL("support.html")) {
      respond(playbackCheck());
      return;
    }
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

  // For episode-only packs the result is constant across the entire episode.
  // Keep all timestamps for backend packs: their local timeline may be newer.
  function hasTimedRules(pack, episode) {
    const timed = row => row.revealed_at_ep === episode && row.revealed_at_ms != null;
    return (pack.spoiler_lexicon || []).some(timed) || (pack.facts || []).some(timed) ||
      (pack.events || []).some(timed) || (pack.entities || []).some(entity =>
        timed(entity) || (entity.aliases || []).some(timed));
  }

  async function run(requestId, items) {
    const startedAt = Date.now();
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
    const riskMode = ctx.pack ? config.riskMode : pageRisk || ctx.follow?.policy || config.riskMode;
    const genericTimed = !ctx.pack && !ctx.gap && manualEpisode === null && ctx.playing && config.useContext && riskMode !== "off";
    const position_ms = genericTimed ? 0 : ctx.position_ms;
    const episode = position_ms == null ? ctx.episode : ctx.playing;
    const current = generation;
    const capture = config.collectCorrections && !ctx.pack ? new Map() : null;
    const job = {current, capture, items: capture ? items : null, episode: ctx.playing,
      risk_mode: riskMode, size: items.length, mode: config.runMode, fallback: 0,
      blockedMinutes: new Map()};
    jobs.set(requestId, job);
    // A discarded page request may never send an acknowledgement.
    setTimeout(() => jobs.delete(requestId), 5000);
    const groups = new Map();
    const byId = new Map();
    const timeSensitive = position_ms != null && (ctx.pack
      ? config.runMode !== "standalone" || hasTimedRules(ctx.pack, episode)
      : config.useHistory);
    for (const item of items) {
      // Missing timestamps abstain from episode review. Never merge with timed copies.
      const key = timeSensitive ? JSON.stringify([item.text, item.video_time_sec])
        : genericTimed ? Number.isFinite(item.video_time_sec) + ":" + item.text : item.text;
      if (!groups.has(key)) groups.set(key, { item, ids: [], itemsMap: new Map() });
      groups.get(key).ids.push(item.id);
      groups.get(key).itemsMap.set(item.id, item);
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
          if (d.blocked) {
            const orig = byId.get(item.id).itemsMap?.get(id) || item;
            if (Number.isFinite(orig.video_time_sec) && orig.video_time_sec >= 0) {
              const minute = Math.min(240, Math.floor(orig.video_time_sec / 60));
              job.blockedMinutes.set(minute, (job.blockedMinutes.get(minute) || 0) + 1);
            }
          }
          if (d.fallback) job.fallback++;
          if (job.capture) job.capture.set(id, {
            kind: d.blocked ? "fp" : "fn", mode: d.fallback ? "standalone" : job.mode
          });
        }
      }
      reply(requestId, { blockedIds, safeIds, done: !pending.size });
    }

    // 优先应用自定义屏蔽词（全局 + 当前作品），命中即在两端一致拦截，跳过后续模型。
    const kws = activeKeywords(ctx);
    if (kws.length && typeof PageShield !== "undefined" && PageShield.matchCustomKeyword) {
      const customBlocked = [];
      for (const item of unique) {
        if (PageShield.matchCustomKeyword(item.text, kws)) {
          customBlocked.push({ id: item.id, blocked: true });
        }
      }
      if (customBlocked.length) publish(customBlocked);
    }

    // Finish cheap decisions across the entire remaining segment before the first model call.
    const remainingFastInput = genericTimed && config.useHistory
      ? items.filter(item => {
          const grp = byId.get(item.id);
          return grp && pending.has(grp.item.id);
        })
      : [...pending.values()];
    if (remainingFastInput.length) {
      const fast = engine.filterBatchStandalone(
        pack_id, episode, remainingFastInput, packs, true,
        position_ms, true, riskMode, config.useContext, config.useHistory
      );
      publish(fast.decisions);
    }
    const remaining = [...pending.values()];
    for (let i = 0; i < remaining.length; i += 96) {
      const result = await send("FILTER_DANMAKU", {
        pack_id, episode, position_ms, riskMode, items: remaining.slice(i, i + 96),
        startedAt, offlineOnly: job.fallback > 0
      });
      if (!jobs.has(requestId)) return;
      if (!config.enabled) {
        jobs.delete(requestId);
        return reply(requestId, { disabled: true });
      }
      // The route can change before the periodic UI refresh sees it.
      context();
      if (current !== generation || !result?.ok || !result.data?.decisions) break;
      publish(result.data.decisions);
    }
    if (pending.size) reply(requestId, { done: true });
  }

  window.addEventListener("message", event => {
    if (event.source !== window || event.origin !== location.origin || !event.data || typeof event.data !== "object") return;
    const { type, requestId, items } = event.data;
    if (type === "SPOILER_LOCK_DECODE_ERROR") {
      warning = "无法解析弹幕，此段未过滤。";
      refresh();
    } else if (type === "SPOILER_LOCK_FILTER_REQUEST" && Array.isArray(items)) {
      if (typeof requestId !== "string" || !requestId || requestId.length > 64) return;
      if (jobs.has(requestId) || inFlight.has(requestId)) return;
      if (jobs.size + inFlight.size >= MAX_ACTIVE_JOBS || items.length > MAX_BRIDGE_ITEMS) {
        reply(requestId, { done: true });
        return;
      }
      const validItems = items.every(it =>
        it && typeof it === "object" && typeof it.id === "string" && it.id.length <= 128 &&
        typeof it.text === "string" && it.text.length <= 2000 &&
        (it.video_time_sec === undefined || it.video_time_sec === null ||
          (typeof it.video_time_sec === "number" && Number.isFinite(it.video_time_sec) &&
            it.video_time_sec >= 0 && it.video_time_sec <= 2147483))
      );
      if (!validItems) {
        reply(requestId, { done: true });
        return;
      }
      inFlight.add(requestId);
      run(requestId, items)
        .catch(() => reply(requestId, { done: true }))
        .finally(() => inFlight.delete(requestId));
    } else if (type === "SPOILER_LOCK_APPLIED" && typeof requestId === "string" && requestId.length <= 64 && jobs.has(requestId)) {
      const job = jobs.get(requestId);
      jobs.delete(requestId);
      context();
      if (job.current !== generation) {
        refresh();
        return;
      }
      if (job.capture && config.collectCorrections && !event.data.undecided) {
        for (const item of job.items) {
          const {kind, mode} = job.capture.get(item.id) || {};
          if (!kind || !Number.isFinite(item.video_time_sec) || typeof item.text !== "string" ||
              item.text.length > 192) continue;
          recent.push({id:session + '-' + (++sequence), kind, episode:job.episode, position_ms:Math.round(item.video_time_sec * 1000),
            mode, risk_mode:job.risk_mode, text:item.text.trim()});
        }
        recent = recent.slice(-4000);
      }
      for (const [minute, hits] of (job.blockedMinutes || new Map()).entries()) {
        blockedBuckets.set(minute, (blockedBuckets.get(minute) || 0) + hits);
      }
      const {count:hidden, undecided:pending} = event.data;
      if (![hidden,pending].every(n => Number.isInteger(n) && n >= 0 && n <= job.size)) return;
      total += job.size;
      incomplete += pending;
      count += hidden;
      if (SpoilerTrial.active(trial)) send("TRIAL", {type:"segment", total:job.size, hidden, pending});
      if (pending) {
        warning = "部分弹幕未完成检测，已" + (event.data.strict ? "隐藏" : "放行") + " " + pending + " 条。";
      } else {
        warning = job.fallback ? "本段有 " + job.fallback + " 条弹幕改用离线模型检测。下一段会重试本地服务。" : "";
      }
      send("SET_BADGE", { count });
      refresh();
    }
  });

  function showGapActions(ctx) {
    const actions = $("gap-actions");
    actions.hidden = !config.enabled || !ctx.prior;
    if (actions.hidden) return;
    const back = WatchShelf.returnToGap(ctx.follow,ctx.gap,ctx.work);
    const button = $("gap-back");
    button.hidden = !back;
    $("gap-edit").hidden = ctx.gap?.reason !== "missing" || ctx.gap.number >= WatchShelf.stats(ctx.follow).highest;
    const label = back ? "回第 "+back.number+" 集 · "+WatchShelf.clock(back.at) : "";
    if (button.textContent !== label) button.textContent = label;
    const confirm = trustedGap ? "恢复跳集保护" : "我已看过前 "+(ctx.playing-1)+" 集";
    if ($("gap-confirm").textContent !== confirm) $("gap-confirm").textContent = confirm;
  }

  function bindWatchList() {
    const note = text => { $("watch-note").textContent = text; };
    let lastWrite = 0;
    let cursor, pendingTimer;
    const banner = $("bookmark");
    function resetCursor(ctx,video) {
      dismiss();
      const row = ctx.follow;
      cursor = {page:lastPage,video,row,before:WatchShelf.bookmark(row,ctx.work.number),
        saved:WatchShelf.episode(row,ctx.work.number),live:false,hold:false};
      return cursor;
    }
    function active(ctx,video) {
      return !!cursor && cursor.page === lastPage && cursor.video === video &&
        ctx.follow?.active && cursor.row.key === ctx.follow.key;
    }
    function dismiss() {
      clearTimeout(pendingTimer);
      banner.hidden = true;
      $("bookmark-note").hidden = true;
      if (cursor) cursor.hold = false;
    }
    syncBookmark = ctx => {
      if (!cursor?.hold) return;
      const video = videoElement();
      if (!active(ctx,video) || cursor.before !== WatchShelf.bookmark(ctx.follow,ctx.work.number)) {
        dismiss();
        return;
      }
      if (video.currentTime >= cursor.saved.at) return dismiss();
      banner.hidden = !$("drawer").hidden || !cursor.show || cursor.quiet;
      $("bookmark-note").hidden = $("drawer").hidden || !cursor.show;
    };
    function offer(state) {
      state.hold = true;
      $("bookmark-jump").textContent = "跳回 "+WatchShelf.clock(state.saved.at);
      // A native seek may arrive just after 'playing'. Avoid a flashing banner.
      pendingTimer = setTimeout(()=>{
        if (cursor !== state || !state.hold) return;
        state.show = true;
        syncBookmark(context());
      },500);
    }
    function point(ctx, video) {
      if (!ctx.work || !video || !Number.isFinite(video.currentTime)) return null;
      const result = {...ctx.work, at:Math.max(0, Math.floor(video.currentTime))};
      if (Number.isFinite(video.duration) && video.duration >= 30 && video.duration <= 21600)
        result.duration = Math.ceil(video.duration);
      return result;
    }
    async function record(action, manual = false, state = null) {
      const page = lastPage;
      lastWrite = Date.now();
      if (state) {
        if (state.stale) return;
        action.before = state.before;
        // A pause can follow playing in the same turn. Project our own queued
        // write so it isn't mistaken for a newer position from another player.
        try {
          state.row = WatchShelf.update([state.row],action)[0];
          state.before = WatchShelf.bookmark(state.row,action.number);
        } catch {
          note("无法保存本集进度，请核对播放器和集号。");
          return;
        }
      }
      const nextLink = readAdjacent(action);
      if (nextLink) action.nextLink = nextLink;
      const result = await send("WATCH_LIST", action);
      if (page !== lastPage || (state && state !== cursor)) return;
      if (state && !result?.ok) {
        state.stale = true;
        state.failed = !result?.stale;
      }
      if (!result?.ok) note(result?.error || "记录失败，请检查扩展存储空间。");
      else if (manual) note(action.type === "join" ? "已加入追番，可在追番中心暂停记录。" :
        "已记录第 " + action.number + " 集 · " + WatchShelf.clock(action.at));
      return !!result?.ok;
    }
    function readAdjacent(work) {
      if (!work?.path?.startsWith("/bangumi/play/ep") || location.pathname.replace(/\/$/,"") !== work.path) return null;
      // A partially rendered or redesigned episode list must never block ordinary bookmarking.
      try { return EpisodeNav.nextLink(document,work); } catch { return null; }
    }
    // Do not give a support page the title, DOM, pack ID, URL, times or counts.
    playbackCheck = () => {
      const ctx = context(), media = videoElement(), saved = ctx.follow && WatchShelf.episode(ctx.follow,ctx.work.number);
      const live = active(ctx,media);
      const record = watchUnavailable ? "blocked" : staleEvidence ? "switching" : !media ? "video" :
        !ctx.work ? "unrecognized" : !ctx.follow ? "join" : !ctx.follow.active ? "paused" :
        live && cursor.failed ? "failed" : live && cursor.stale ? "conflict" :
        live && cursor.hold ? "preserved" : !saved ? "waiting" : live && cursor.live ? "tracking" : "saved";
      const shield = !config.enabled ? "off" : ctx.gap ? "gap" : trustedGap || manualEpisode !== null ? "manual" :
        !ctx.pack ? "generic" : !ctx.playing ? "uncertain" : "pack";
      const segments = !config.enabled ? "off" : incomplete ? "partial" : total ? "seen" : "waiting";
      const next = !ctx.work?.path.startsWith("/bangumi/play/ep") ? "unsupported" :
        !ctx.follow?.active ? "inactive" : ctx.prior ? "gap" :
        ctx.follow.total && ctx.work.number >= ctx.follow.total ? "last" :
        readAdjacent(ctx.work) ? "available" : "absent";
      return {record,shield,segments,next};
    };
    $("check").onclick = event => { if (event.isTrusted) send("OPEN_SUPPORT"); };
    $("shelf").onclick = event => { if (event.isTrusted) send("OPEN_SHELF"); };
    $("write-moment").onclick = async event => {
      if (!event.isTrusted) return;
      const page = lastPage, ctx = context(), video = videoElement();
      const ep = ctx.follow && WatchShelf.episode(ctx.follow,ctx.work.number);
      if (!ep || !ctx.follow.active || !video || video.currentTime < ep.at || ctx.prior || page !== lastPage ||
          ep.path !== ctx.work.path || $("write-moment").hidden) return refresh(ctx);
      let at = ep.at;
      if (!video.paused) {
        // Keep the scene from running on after changing tabs. Flush through
        // the existing player cursor, so an older tab can't win this race.
        if (!active(ctx,video) || !cursor.live || cursor.stale || video.seeking)
          return note("请等播放位置稳定后再试，或先核对上次进度。");
        try { video.pause(); } catch { return note("请先暂停播放，再写便签。"); }
        const current = point(ctx,video);
        if (!video.paused || !current || current.at < at) return note("请先确认播放位置。");
        cursor.live = false;
        dismiss();
        if (!await record({...current,type:"track"},false,cursor)) return;
        at = current.at;
      }
      const result = await send("OPEN_MOMENT",{key:ctx.follow.key,number:ep.number,path:ep.path,at});
      if (page === lastPage && !result?.ok) note("进度已变化，请核对记录后再试。");
    };
    $("gap-edit").onclick = event => {
      if (!event.isTrusted || !config.enabled) return;
      const page = lastPage, ctx = context();
      if (page !== lastPage || ctx.gap?.reason !== "missing") return refresh(ctx);
      send("OPEN_SHELF",{prior:ctx.follow.key});
    };
    $("gap-back").onclick = event => {
      if (!event.isTrusted || !config.enabled) return;
      const page = lastPage, ctx = context();
      const target = WatchShelf.returnToGap(ctx.follow,ctx.gap,ctx.work);
      if (page !== lastPage || !target) return refresh(ctx);
      location.assign(target.href);
    };
    $("gap-confirm").onclick = event => {
      if (!event.isTrusted || !config.enabled) return;
      const page = lastPage, ctx = context();
      if (page !== lastPage || !ctx.prior) return refresh(ctx);
      if (trustedGap) trustedGap = 0;
      else {
        if (!confirm("确认已看完前 "+(ctx.playing-1)+" 集？\n仅在本页按当前集保护，可能看到之前的剧情。切集或刷新后恢复，不会补写观看记录。")) return;
        const current = context();
        if (page !== lastPage || current.gap?.number !== ctx.prior.number) return refresh(current);
        trustedGap = ctx.prior.number;
      }
      refresh();
    };
    $("link-pending").onclick = async event => {
      if (!event.isTrusted || linking) return;
      await ready;
      const matched = pendingLookup, before = matched?.candidate;
      const ctx = context(), request = pendingRequest(ctx);
      if (!before || !request || matched.signature !== JSON.stringify(request))
        return note("播放页或片单已变化，请重新核对。");
      const continuing = before.kind === "continue";
      const alias = before.label === before.edition ? "" : "（"+before.edition+"）";
      const prompt = continuing ?
        "把《"+request.detected+"》第 "+request.number+" 集接到已有追番《"+before.label+"》？\n"+
        "上次记录在第 "+before.latest+" 集。请确认是同一季、同一集序。"+
        (before.saved !== null ? "只更新本集的分集地址，保留原位置 "+WatchShelf.clock(before.saved)+" 和看完状态。" :
          "从当前画面记录本集，不会把之前的集数标为看完。") :
        "关联待看《"+before.label+"》"+alias+" · Bangumi #"+before.id+"？\n"+
          "请确认是同一季、同一集序。从第 "+request.number+" 集开始在本机记录播放位置、可读到的分集片长、续看地址和可识别的下一集链接。保留排期和笔记，此前集数不会标为看完。";
      if (!confirm(prompt)) return;
      const current = context(), pointNow = point(current,videoElement());
      if (!pointNow || pendingLookup !== matched || JSON.stringify(pendingRequest(current)) !== matched.signature)
        return note("播放器或片单已变化，请重试。");
      const page = lastPage;
      linking = true;
      refresh(current);
      try {
        const result = await send("WATCH_LIST",{...request,type:"joinPending",at:pointNow.at,
          duration:pointNow.duration,before,nextLink:readAdjacent(request)});
        const currentWork = context().work;
        const linked = result?.continued && currentWork?.path === request.path &&
          currentWork.number === request.number && currentWork.key === before.from;
        if (page === lastPage || linked) {
          const saved = before.saved !== null && continuing;
          note(!result?.ok ? result?.error || "关联失败，请到追番中心核对。" :
            continuing ? saved ? "已关联分集地址，保留上次位置 "+WatchShelf.clock(before.saved)+"。" :
              "已接到原追番，记录第 "+request.number+" 集。" : "已关联待看，从第 "+request.number+" 集开始记录。");
        }
      } finally {
        linking = false;
        pendingLookup = null;
        refresh();
      }
    };
    $("follow").onclick = async event => {
      if (!event.isTrusted || linking) return;
      await ready;
      const ctx = context();
      const current = point(ctx,videoElement());
      if (!current) return note("请在正片播放器就绪后重试。");
      if (ctx.follow?.active === false) return note("请先在追番中心恢复记录。");
      if (!ctx.follow && !confirm("加入《" + current.title + "》第 " + current.number +
        " 集？之后将在本机记录这部作品的集号、播放位置、可读到的分集片长、续看地址和可识别的下一集链接。关闭护盾仍会记录，可在追番中心暂停或删除。")) return;
      if (!ctx.follow) return record({...current,type:"join"},true);
      await recordHere(ctx,current,videoElement());
    };
    function recordHere(ctx,current,video) {
      const state = resetCursor(ctx,video);
      state.live = !video.paused;
      return record({...current,type:"track"},true,state);
    }
    function bannerTarget() {
      const ctx = context(), video = videoElement();
      syncBookmark(ctx);
      if (!cursor?.hold || banner.hidden || !active(ctx,video)) return null;
      return {ctx,video};
    }
    function jumpBack(ctx,video) {
      const ep = ctx.follow && WatchShelf.episode(ctx.follow,ctx.work.number);
      if (!ep || !video || (Number.isFinite(video.duration) && ep.at > video.duration))
        return note("暂时无法续看，请确认正片已加载。");
      try { video.currentTime = ep.at; }
      catch { return note("播放器尚未就绪，请稍后再试。"); }
      dismiss();
      clearAnswer(false);
      note("已跳到 " + WatchShelf.clock(ep.at));
    }
    $("resume").onclick = event => {
      if (event.isTrusted) jumpBack(context(),videoElement());
    };
    $("bookmark-jump").onclick = event => {
      const target = event.isTrusted && bannerTarget();
      if (target) jumpBack(target.ctx,target.video);
    };
    $("bookmark-start").onclick = event => {
      const target = event.isTrusted && bannerTarget();
      if (!target) return;
      const current = point(target.ctx,target.video);
      if (current) recordHere(target.ctx,current,target.video);
    };
    $("bookmark-close").onclick = event => {
      if (event.isTrusted && cursor) {
        cursor.quiet = true;
        banner.hidden = true;
      }
    };
    function flushTime() {
      if (viewing?.ms) send("WATCH_LIST", {type:"view",key:viewing.key,
        ms:viewing.ms,date:viewing.date,token:watchMeter});
      viewing = null;
    }
    function measure(event) {
      if (!watchMeter || !watchList.length) return;
      const video = event.target;
      if (video !== videoElement()) return;
      if (document.hidden || video.paused || video.seeking ||
          !["playing","timeupdate"].includes(event.type)) return flushTime();
      const {follow,work} = context();
      if (!follow?.active || !work) return flushTime();
      const today = new Date();
      const date = [today.getFullYear(),String(today.getMonth()+1).padStart(2,"0"),
        String(today.getDate()).padStart(2,"0")].join("-");
      if (viewing && (viewing.video !== video || viewing.page !== lastPage ||
          viewing.key !== follow.key || viewing.date !== date)) flushTime();
      const sample = {now:performance.now(),at:video.currentTime,rate:video.playbackRate};
      viewing ||= {key:follow.key,video,page:lastPage,date,ms:0};
      viewing.ms += WatchShelf.elapsed(viewing.sample,sample);
      viewing.sample = sample;
      if (viewing.ms >= 15000) {
        const current = viewing;
        flushTime();
        viewing = {...current,ms:0};
      }
    }
    for (const type of ["playing","timeupdate","seeking","waiting","pause","ended","ratechange","emptied"])
      document.addEventListener(type,measure,true);
    document.addEventListener("visibilitychange",flushTime);
    window.addEventListener("pagehide",flushTime);

    // A preloaded segment or a paused seek must not move a bookmark. Only
    // flush a pause/end if this exact page and video were actually playing.
    function observe(event) {
      if (!watchList.length) return;
      const video = videoElement();
      if (!video || (event.type !== "pagehide" && event.target !== video)) return;
      if (event.type === "timeupdate" && (video.paused || video.seeking ||
          (cursor?.live && !cursor.hold && cursor.page === lastPage && cursor.video === video &&
            Date.now() - lastWrite < 15000))) return;
      const ctx = context();
      if (!ctx.follow?.active) return;
      const current = point(ctx,video);
      if (!current) return;
      if (event.type === "playing" || event.type === "timeupdate") {
        if (document.hidden) return;
        const changed = !active(ctx,video) || !cursor.live;
        if (changed) {
          const state = resetCursor(ctx,video);
          state.live = true;
          const saved = state.saved;
          if (saved) {
            lastWrite = Date.now();
            // Small lead-ins are intentional on many players. Preserve a
            // stalled start or a large backward jump, not a short replay.
            if (!saved.done && saved.at > current.at && (current.at <= 5 || saved.at-current.at >= 30))
              offer(state);
            return;
          }
        }
        if (cursor.hold) syncBookmark(ctx);
        if (!changed && Date.now()-lastWrite < 15000) return;
      } else if (!active(ctx,video) || !cursor.live) return;
      if (event.type === "ended" || (event.type === "pause" && !video.ended)) cursor.live = false;
      if (cursor.hold && current.at < cursor.saved.at) return;
      dismiss();
      record({...current,type:"track",ended:event.type === "ended"},false,cursor);
    }
    for (const type of ["playing","timeupdate","pause","ended"]) document.addEventListener(type, observe, true);
    window.addEventListener("pagehide",observe);
  }

  function mount() {
    const root = document.createElement("div");
    root.id = "sl-overlay-root";
    root.innerHTML = `
      <div id="sl-bookmark" role="group" aria-label="上次的播放位置" hidden>
        <span>已保留上次进度</span>
        <button id="sl-bookmark-jump" type="button">跳回</button>
        <button id="sl-bookmark-start" type="button">从这里记</button>
        <button id="sl-bookmark-close" type="button" aria-label="收起提示，保留上次进度">×</button>
      </div>
      <section id="sl-drawer" role="region" aria-label="防剧透设置" hidden>
        <div class="sl-line"><b>SpoilerLock</b><button id="sl-close" aria-label="收起护盾">×</button></div>
        <div id="sl-watch"><button id="sl-link-pending" hidden>关联待看并追番</button><button id="sl-follow" disabled>＋ 加入追番</button>
          <button id="sl-resume" hidden></button><button id="sl-write-moment" hidden>写便签 ↗</button>
          <button id="sl-shelf">追番中心 ↗</button></div>
        <div id="sl-bookmark-note" role="status" hidden>已保留上次进度。可跳回原位置，或点「记录到这里」从当前时间重新记。</div>
        <div id="sl-watch-note" role="status"></div>
        <strong id="sl-mode"></strong>
        <div id="sl-progress-note" role="status" hidden></div>
        <div id="sl-gap-actions" hidden>
          <button type="button" id="sl-gap-back" hidden></button>
          <button type="button" id="sl-gap-edit" hidden>在片单补记 ↗</button>
          <button type="button" id="sl-gap-confirm"></button>
        </div>
        <div id="sl-stats">
          <div><b id="sl-checked">0</b>本页处理</div>
          <div><b id="sl-hidden">0</b>已隐藏</div>
          <div><b id="sl-pending">0</b>未完成</div>
        </div>
        <div id="sl-heatmap" hidden>
          <div class="sl-hm-head"><span id="sl-hm-title"></span><span id="sl-hm-peak"></span></div>
          <div id="sl-hm-bars" aria-label="本集剧透拦截分布"></div>
          <div id="sl-hm-detail" hidden></div>
        </div>
        <div id="sl-page-shield" hidden></div>
        <label class="sl-line">当前页面<select id="sl-pack"></select></label>
        <div id="sl-quick"><label class="sl-line">本页策略<select id="sl-risk">
          <option value="">跟随全局</option><option value="protect">保护优先</option>
          <option value="balanced">平衡</option><option value="off">基础</option>
        </select></label><div id="sl-policy-note" role="status"></div></div>
        <button hidden id="sl-hub"></button>
        <div id="sl-progress"><label>已看完 <input id="sl-episode" type="number" min="0"> 集 </label>
          <button id="sl-auto">恢复自动</button><button id="sl-dossier" type="button">剧情档案 ↗</button><div id="sl-clock"></div></div>
        <div id="sl-qa"><div class="sl-line"><input id="sl-query" aria-label="剧情问题" placeholder="询问已看完的剧情" maxlength="500">
          <button id="sl-ask">提问</button><button id="sl-recap" type="button">前情提要</button></div>
          <div id="sl-qa-chips" class="sl-qa-chips">
            <button type="button" class="sl-chip" data-q="当前已登场的角色有哪些？">当前登场角色</button>
            <button type="button" class="sl-chip" data-q="帮我梳理截至目前看过的核心主线">梳理已看主线</button>
            <button type="button" class="sl-chip" data-q="有哪些目前还悬而未决的伏笔？">有哪些待解伏笔</button>
          </div>
          <div id="sl-answer" role="status"></div>
          <div id="sl-answer-tools" hidden><button type="button" id="sl-copy-answer">复制安全回答</button></div></div>
        <details id="sl-keywords-box">
          <summary>自定义防剧透词 (<span id="sl-kw-count">0</span>)</summary>
          <div class="sl-kw-form">
            <select id="sl-kw-scope" aria-label="屏蔽词范围">
              <option value="work">仅当前作品</option>
              <option value="global">全局生效</option>
            </select>
            <input id="sl-kw-input" type="text" maxlength="40" placeholder="输入不想看到的词/角色/梗">
            <button id="sl-kw-add" type="button">添加</button>
          </div>
          <div id="sl-kw-list"></div>
        </details>
        <div id="sl-signals"><button id="sl-fp">反馈误拦</button> <button id="sl-fn">反馈漏拦</button>
          <button id="sl-check" type="button">追番自检 ↗</button>
          <span id="sl-feedback" role="status"></span></div>
        <button id="sl-correct" hidden>逐条纠错 · 最近 30 秒</button>
        <div id="sl-notice"></div>
      </section>
      <button id="sl-fab" aria-controls="sl-drawer" aria-expanded="false">
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <path d="M12 2 21 5v6q-1 7-9 11-8-4-9-11V5Z" stroke="currentColor" stroke-width="2"/>
          <path d="m8 12 3 3 5-6" stroke="currentColor" stroke-width="2"/>
        </svg><span id="sl-fab-label">护盾加载中</span>
      </button>`;
    // Only descendants of the fullscreen element are painted. Keep one live
    // drawer (including drafts and listeners) when the player enters or leaves.
    function placeShield() {
      const full = document.fullscreenElement;
      const player = full instanceof HTMLElement && !(full instanceof HTMLVideoElement) &&
        full !== document.documentElement && full !== document.body && full.contains(videoElement());
      const host = player ? full : document.body;
      if (!host || host === root.parentNode) return;
      const focused = root.contains(document.activeElement) ? document.activeElement : null;
      const scroll = root.querySelector("#sl-drawer").scrollTop;
      if (root.isConnected && host.moveBefore) host.moveBefore(root, null);
      else host.appendChild(root);
      root.toggleAttribute("data-fullscreen", player);
      $("drawer").scrollTop = scroll;
      focused?.focus({preventScroll:true});
    }
    placeShield();
    document.addEventListener("fullscreenchange", placeShield);
    bindWatchList();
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
      if (event.isTrusted && entry) chrome.runtime.sendMessage({type:"OPEN_HUB",id:entry.id}).catch(() => {});
    };
    const kwWorkKey = (ctx = context()) => {
      if (ctx.work?.key) return ctx.work.key;
      if (ctx.pack_id && ctx.pack_id !== "generic") return "pack:" + ctx.pack_id;
      return "";
    };
    async function addCustomKeyword() {
      const input = $("kw-input");
      if (!input) return;
      const clean = (typeof PageShield !== "undefined" ? PageShield.normalizeText(input.value) : input.value.trim())
        .replace(/[\p{Cc}\p{Cf}]/gu, "");
      if (!clean || clean.length > 40) return;
      const ctx = context();
      const workKey = kwWorkKey(ctx);
      const scope = $("kw-scope")?.value === "work" && workKey ? "work" : "global";
      const norm = list => PageShield.normalizeKeywordList(list);
      input.value = "";
      await mutateCustomKeywords(base => {
        const next = {
          global: norm(base.global),
          works: { ...(base.works || {}) },
        };
        if (scope === "work") {
          next.works[workKey] = norm([...(next.works[workKey] || []), clean]);
        } else {
          next.global = norm([...next.global, clean]);
        }
        return next;
      });
      pageShield?.resetCache();
      refresh();
    }
    if ($("kw-add")) $("kw-add").onclick = () => addCustomKeyword().catch(() => {});
    if ($("kw-input")) {
      $("kw-input").addEventListener("keydown", event => {
        if (event.key === "Enter" && !event.isComposing && event.keyCode !== 229) {
          event.preventDefault();
          addCustomKeyword().catch(() => {});
        }
      });
    }
    function expand(open) {
      $("drawer").hidden = !open;
      $("fab").setAttribute("aria-expanded", String(open));
      if (open) refresh();
      else { pendingLookup = null; syncBookmark(context()); }
      (open ? $("close") : $("fab")).focus({preventScroll:true});
    }
    $("fab").onclick = () => expand($("drawer").hidden);
    $("close").onclick = () => expand(false);
    // 播放页全局快捷键：Alt+Shift+S 开关护盾抽屉；Alt+Shift+M 切换当前页面遮罩显影。
    document.addEventListener("keydown", event => {
      if (!event.altKey || !event.shiftKey || event.isComposing || event.keyCode === 229) return;
      const target = event.target;
      const inDrawer = target instanceof Node && root.contains(target);
      if (target instanceof HTMLElement && !inDrawer &&
          (["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName) || target.isContentEditable)) {
        return;
      }
      if (inDrawer && target instanceof HTMLElement && ["INPUT", "TEXTAREA"].includes(target.tagName)) {
        return;
      }
      if (event.code === "KeyS") {
        event.preventDefault();
        expand($("drawer").hidden);
      } else if (event.code === "KeyM") {
        event.preventDefault();
        const res = pageShield?.toggleAllRevealed?.();
        if ($("watch-note")) {
          $("watch-note").textContent = !res || !res.count
            ? "当前页面暂无遮罩内容。"
            : res.revealed
              ? `已临时显影 ${res.count} 条遮罩，再按 Alt+Shift+M 恢复。`
              : `已重新隐藏 ${res.count} 条遮罩。`;
        }
      }
    }, true);
    // Keep drawer interactions out of the player's bubbling shortcut handlers.
    // Native selection, text editing, scrolling and browser shortcuts still work.
    for (const type of ["pointerdown", "pointerup", "mousedown", "mouseup", "click", "dblclick", "wheel"]) {
      root.addEventListener(type, event => event.stopPropagation());
    }
    for (const type of ["keydown", "keypress", "keyup"]) {
      root.addEventListener(type, event => {
        if ($("drawer").hidden && !["Enter", " ", "Escape"].includes(event.key)) return;
        event.stopPropagation();
        if (type !== "keydown" || event.isComposing || event.keyCode === 229) return;
        if (event.key === "Escape" && !$("drawer").hidden) expand(false);
        if (event.key === "Enter" && !event.repeat && event.target === $("query")) $("ask").click();
      });
    }
    $("risk").onchange = event => {
      if (!event.isTrusted || context().pack) return;
      pageRisk = event.target.value;
      $("policy-note").textContent = pageRisk ? "仅对后续弹幕生效，刷新或切集后重置。" : "已恢复全局设置。";
      pageShield?.resetCache();
      refresh();
    };
    $("pack").onchange = e => {
      selectedPack = e.target.value;
      forgetRecent();
      manualEpisode = null;
      trustedGap = 0;
      pageShield?.resetCache();
      clearAnswer();
      refresh();
    };
    $("episode").onchange = e => {
      if (!e.isTrusted) return refresh();
      const n = e.target.valueAsNumber;
      if (Number.isInteger(n) && n >= 0 && n <= Number(e.target.max)) manualEpisode = n;
      e.target.blur();
      pageShield?.resetCache();
      clearAnswer();
      refresh();
    };
    $("auto").onclick = () => {
      manualEpisode = null;
      trustedGap = 0;
      pageShield?.resetCache();
      clearAnswer();
      refresh();
    };
    if ($("dossier")) {
      $("dossier").onclick = event => {
        if (!event.isTrusted) return;
        const ctx = context();
        if (!ctx.pack) return;
        const ep = ctx.position_ms == null ? ctx.episode : ctx.playing;
        if (!ep) return;
        chrome.runtime.sendMessage({
          type: "OPEN_DOSSIER",
          pack_id: ctx.pack.pack_id,
          ep,
          ms: ctx.position_ms ?? undefined,
          fullEpisode: (manualEpisode !== null || !!ctx.gap) && ctx.position_ms == null,
        }).catch(() => {});
      };
    }
    if ($("qa-chips")) {
      $("qa-chips").onclick = event => {
        const chip = event.target?.closest?.(".sl-chip");
        if (!chip || !chip.dataset.q) return;
        $("query").value = chip.dataset.q;
        $("ask").click();
      };
    }
    const isStaleAnswer = (expectedPackId, expectedEp, startedMs) => {
      const now = context();
      refresh(now);
      const nowEp = startedMs == null ? now.episode : now.playing;
      if (now.pack?.pack_id !== expectedPackId || !nowEp || nowEp < expectedEp) return true;
      if (startedMs != null && (now.position_ms == null || now.position_ms < startedMs)) return true;
      return false;
    };
    if ($("copy-answer")) {
      $("copy-answer").onclick = async () => {
        const answerText = ($("answer")?.textContent || "").trim();
        if (!answerText) return;
        try {
          await navigator.clipboard.writeText(answerText);
          $("copy-answer").textContent = "已复制 ✓";
        } catch {
          $("copy-answer").textContent = "复制失败";
        }
        if (copyAnswerResetTimer) clearTimeout(copyAnswerResetTimer);
        copyAnswerResetTimer = setTimeout(() => {
          copyAnswerResetTimer = null;
          if ($("copy-answer")) $("copy-answer").textContent = "复制安全回答";
        }, 1800);
      };
    }
    function companionError(result) {
      if (result?.ok) return "";
      if (result?.error === "无效的本地服务地址")
        return "本地服务地址配置无效，请在扩展弹窗检查设置。";
      if (["内容未通过进度核对，已隐藏","服务或知识包已变化，请重试","请在扩展弹窗重新连接本机服务",
          "无法核对本机知识包与集序"].includes(result?.error)) return result.error+"。";
      return "暂时无法获取回答，请检查引擎连接。";
    }
    $("ask").onclick = async () => {
      const ctx = context();
      const { pack, position_ms } = ctx;
      const episode = position_ms == null ? ctx.episode : ctx.playing;
      const query = $("query").value.trim();
      if (!query || !pack || !episode || !config.enabled) return;
      const version = ++question;
      setAnswerDisplay("查询中…", false);
      const result = await send("ASK_QA", { pack_id: pack.pack_id, episode, position_ms, query });
      if (isStaleAnswer(pack.pack_id, episode, position_ms)) {
        if (version === question) clearAnswer(false);
        return;
      }
      if (version !== question) return;
      if (!result?.ok) return setAnswerDisplay(companionError(result),false);
      const text = result?.data?.answer;
      const rendered = text && result?.fallback
        ? "[未采用服务结果，已切至离线防剧透引擎]\n" + text
        : text;
      setAnswerDisplay(rendered || "暂时无法查询，请检查引擎连接。", Boolean(text));
    };
    $("recap").onclick = async () => {
      const ctx = context();
      const { pack, position_ms } = ctx;
      const toEp = position_ms == null ? ctx.episode : ctx.playing;
      if (!pack || !toEp || !config.enabled) return;
      const version = ++question;
      setAnswerDisplay("生成前情提要中…", false);
      const result = await send("GET_RECAP", { pack_id: pack.pack_id, from_ep: 1, to_ep: toEp, position_ms });
      if (isStaleAnswer(pack.pack_id, toEp, position_ms)) {
        if (version === question) clearAnswer(false);
        return;
      }
      if (version !== question) return;
      if (!result?.ok) return setAnswerDisplay(companionError(result),false);
      const summary = result?.data?.summary;
      const rendered = summary && result?.fallback
        ? "[未采用服务结果，已切至离线防剧透引擎]\n" + summary
        : summary;
      setAnswerDisplay(rendered || "暂时无法生成前情提要。", Boolean(summary));
    };
    refresh();
    // Bilibili switches episodes without a full navigation.
    document.addEventListener("seeking", event => {
      // Seeking invalidates an answer. In-flight filters still use each comment's own timestamp.
      if (event.target instanceof HTMLVideoElement && event.target === videoElement()) clearAnswer(false);
    }, true);
    const syncDrawer = () => {
      if (!root.isConnected || document.fullscreenElement) placeShield();
      const before = lastPage;
      const ctx = context();
      if (before !== lastPage || !$("drawer").hidden) refresh(ctx);
      else syncBookmark(ctx);
    };
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) syncDrawer();
    });
    setInterval(() => {
      // A SPA can replace the fullscreen container and detach our entire subtree.
      if (document.hidden && root.isConnected) return;
      syncDrawer();
    }, 500);
  }

  if (document.body) mount();
  else document.addEventListener("DOMContentLoaded", mount, { once: true });
})();
