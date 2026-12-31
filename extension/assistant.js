// A recommendation can point to a later playback record. It never sets the story boundary.
(function(root) {
  "use strict";
  const S = root.WatchShelf, P = root.WatchPlanner, H = root.SpoilerHub;
  const {isVisible,buildDossierSnapshot} = root.DossierCore;
  const engine = new root.SpoilerLockStandalone.StandaloneEngine();
  const dayGap = (key,activity,now) => {
    for (let i=0; i<30; i++) {
      const bucket = activity?.[P.dateKey(P.day(now,-i))];
      if (bucket && Object.hasOwn(bucket,key) && bucket[key] > 0) return i;
    }
    return null;
  };
  const safeHas = (obj,key) => Boolean(obj && typeof obj === "object" && Object.hasOwn(obj,key));
  function choices(state,packs,entries,now = new Date()) {
    const watchList = Array.isArray(state?.watchList) ? state.watchList : [];
    const safePacks = packs && typeof packs === "object" ? packs : {};
    const safeEntries = Array.isArray(entries) ? entries : [];
    const {watchSources={},watchStatuses={},watchUpdates={},watchActivity={}} = state || {};
    const trusted = new Map();
    for (const pack of Object.values(safePacks)) {
      if (!pack?.pack_id) continue;
      const cursor = S.dossierCursor(pack,state,safeEntries);
      if (cursor) trusted.set(cursor.key,{pack,point:cursor.point});
    }
    return watchList.filter(r => r && !(safeHas(watchStatuses,r.key) && watchStatuses[r.key])).map(row => {
      const {pack,point} = trusted.get(row.key) || {};
      const id = row.key.startsWith("pack:") ? row.key.slice(5) :
        H.matchWatchList([row],safeEntries,watchSources)[0]?.entry.id;
      const latest = S.episode(row), gap = dayGap(row.key,watchActivity,now);
      const highest = S.stats(row).highest;
      const missing = point && point.episode < highest ? point.episode+(point.ms === null ? 1 : 0) : 0;
      const rawSkipped = safeHas(watchUpdates,row.key) ? watchUpdates[row.key]?.skipped : null;
      const skipped = Array.isArray(rawSkipped) ? rawSkipped : [];
      let reason = "";
      if (!latest) reason = "待看还没有本机播放记录。开始观看并关联进度后即可回顾。";
      else if (!pack && id && !safeHas(safePacks,id)) reason = "此作品的知识包尚未启用，可到知识包中心核对版本。";
      else if (!pack && !id) reason = "暂无匹配的知识包。你仍可回看上次的片段，或给自己留一条便签。";
      else if (!pack) reason = "无法唯一确认作品和集序，请核对作品名称、总集数与知识包版本。";
      else if (!point) reason = skipped.includes(1) ? "第 1 集已跳过，回顾保持锁定。" : "缺少第 1 集的播放记录，回顾保持锁定。";
      else if (missing) reason = `第 ${missing} 集${skipped.includes(missing) ? "已跳过" :
        S.episode(row,missing) ? "仍按上次位置保护" : "缺少播放记录"}，后续剧情保持锁定。`;
      return {row,pack,point,latest,gap,reason,packId:id};
    });
  }
  function picks(board) {
    // Keep the first suggestion of each kind, but show the title only once.
    // Secondary actions cannot advance progress or manufacture episode links.
    const {resume,catchup,agenda,following=[]} = board;
    const selected = new Map();
    function add(pick,extra=false) {
      const current = selected.get(pick.row.key);
      if (current) {
        if (extra) current.extras.push(pick);
      } else if (selected.size < 3) selected.set(pick.row.key,{...pick,extras:[]});
    }
    const watch = ({row,episode,number,href}) => episode ?
      {row,label:"接着看",detail:`第 ${episode.number} 集 · ${S.clock(episode.at)}`,action:"继续观看 ↗",href:S.link(episode)} :
      {row,label:"上一集已看完",detail:"第 "+number+" 集 · 上次选集链接",action:"接下一集 ↗",href};
    const missing = ({item,numbers}) => ({row:item.row,label:"已核对待补",
      detail:`从第 ${numbers[0]} 集起 · 共 ${numbers.length} 集`,action:"去选集",href:"#queue/catchup"});
    const scheduled = ({row,plan,time,movedFrom}) => ({row,label:"今日排期",
      detail:plan ? `预计 ${time || plan.time} · ${movedFrom ? "本次改期" : "手动排期"}` : "全天 · 原始放送参考",
      action:"查排期",href:"#queue/agenda"});
    const primary = resume[0] || following[0];
    if (primary) add(watch(primary));
    if (catchup.length) add(missing(catchup[0]),true);
    if (agenda.length) add(scheduled(agenda[0]),true);
    for (const [entries,make] of [[following,watch],[agenda,scheduled],[resume,watch],[catchup,missing]]) {
      for (const entry of entries) {
        if (selected.size >= 3) break;
        add(make(entry));
      }
    }
    return [...selected.values()];
  }
  function windowFor(choice,span) {
    if (!choice?.point || !choice.pack) return null;
    const {pack,point:{episode,ms},gap} = choice;
    const isManual = [1,3,5].includes(span);
    const count = isManual ? span : gap >= 7 ? 5 : gap === 0 ? 1 : 3;
    const snap = buildDossierSnapshot(pack,episode,ms);
    const safeEp = snap.episode;
    let from = Math.max(1,safeEp-count+1);
    // A new episode may have no timed facts or the pack may have gaps. In automatic mode,
    // include the last available fact while keeping the upper boundary and manual ranges fixed.
    if (!isManual && snap.facts.length) from = Math.min(from,snap.facts.at(-1).revealed_at_ep);
    const facts = snap.facts.filter(f => f.revealed_at_ep >= from);
    const open = snap.foreshadowings.filter(f => f.status === "open");
    return {from,episode:safeEp,ms,pack,snap,facts,open};
  }
  function formatFactTime(ms) {
    if (ms == null || !Number.isFinite(ms) || ms < 0) return "";
    return ms >= 60000 ? S.clock(Math.floor(ms/1000)) : `${ms/1000} 秒`;
  }
  function formatRecapText(view) {
    if (!view?.pack) return "";
    const range = view.from === view.episode ? `第 ${view.from} 集` : `第 ${view.from}–${view.episode} 集`;
    const limit = `第 ${view.episode} 集` + (view.ms === null ? " · 已看完" : ` · ${S.clock(view.ms/1000)}`);
    const lines = [`《${view.pack.title}》${range}（看到${limit}）`];
    for (const f of view.facts || []) {
      const at = formatFactTime(f.revealed_at_ms);
      lines.push(`- [第 ${f.revealed_at_ep} 集${at ? " · "+at : ""}] ${f.summary}`);
    }
    if (!view.facts?.length) lines.push("- 这段进度内还没有可展示的剧情事实。");
    if (view.open?.length) {
      lines.push("【还有哪些疑问】");
      for (const f of view.open) lines.push(`- ${f.title}：${f.planted_desc}`);
    }
    return lines.join("\n");
  }
  function askLocal(view,query) {
    const {pack,episode,ms} = view;
    return engine.answerStandalone(pack.pack_id,episode,query,{[pack.pack_id]:pack},ms).answer;
  }
  function endpoint(settings) {
    if (!settings || settings.runMode !== "local_backend") return "";
    const loopback = root.SpoilerLoopback || (typeof require === "function" && require("./loopback"));
    return loopback ? loopback.endpoint(settings.apiBase) : "";
  }
  function payload(view,question) {
    const base = {pack_id:view.pack.pack_id,position_ms:view.ms};
    return question ? {...base,episode:view.episode,query:question,enable_masking:true} :
      {...base,from_ep:view.from,to_ep:view.episode};
  }
  // Only show the audited answer. Never render traces, provider errors or rejected previews.
  function checkedAnswer(view,question,data) {
    if (!view?.pack || !data || typeof data !== "object") return "";
    const {pack,episode,ms,from,snap} = view;
    const report = data.guardrail_report;
    const hasViolations = report?.violations != null &&
      (!Array.isArray(report.violations) || report.violations.length > 0);
    if (data.pack_id !== pack.pack_id || data.position_ms !== ms ||
        report?.passed !== true || report.risk_level !== "safe" || report.action_taken !== "pass" ||
        hasViolations || report.original_leaked_preview) return "";
    if (question ? data.episode !== episode || data.query !== question :
        data.from_ep !== from || data.to_ep !== episode || data.title !== pack.title) return "";
    const facts = question ? data.retrieved_facts : data.key_facts;
    const allowed = question ? snap.facts : view.facts;
    if (!Array.isArray(facts) || !facts.length || !facts.every(f => typeof f?.summary === "string" && allowed.some(a =>
      a.id === f.id && a.summary === f.summary && a.revealed_at_ep === f.revealed_at_ep &&
      a.revealed_at_ms === (f.revealed_at_ms ?? null)))) return "";
    const text = question ? data.answer : data.summary;
    if (typeof text !== "string" || !text.trim() || text.length > 12000) return "";
    // 拒绝隐蔽控制字符与双向文本覆写字符，防止伪造界面文本或绕过词表审计。
    if (/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u202a-\u202e\u2066-\u2069]/u.test(text)) return "";
    // 折叠连续分隔符与反引号混淆（不移除句号逗号等分句标点，避免跨句误拦）。
    const normalize = s => root.SpoilerLockStandalone.normalizeDanmakuText(String(s ?? ""))
      .toLowerCase()
      .replace(/\s+/gu,"")
      .replace(/(?<=[\u3400-\u9fff])[·•‧・._\-/|\\~*+—–`♡♥❤⭐★☆#@]+(?=[\u3400-\u9fff])/gu,"")
      .replace(/(?<=[a-z])[·•‧・._\-/|\\~*+`♡♥❤⭐★☆#@]+(?=[a-z0-9])/gu,"");
    const body = normalize(text);
    const contains = term => {
      const needle = normalize(term);
      return !!needle && body.includes(needle);
    };
    if (engine.getFutureTerms(pack,episode-1).some(t =>
      (t.category === "outside_edition" || !isVisible(t,episode,ms)) && contains(t.term))) return "";
    if ((pack.events || []).some(event => !isVisible(event,episode,ms) &&
        Array.isArray(event.groups) && event.groups.length &&
        event.groups.every(group => Array.isArray(group) && group.some(contains)))) return "";
    return text.trim();
  }
  const api = {choices,picks,windowFor,formatFactTime,formatRecapText,askLocal,endpoint,payload,checkedAnswer};
  root.WatchAssistant = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(globalThis);
