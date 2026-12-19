// A recommendation can point to a later playback record. It never sets the story boundary.
(function(root) {
  "use strict";
  const S = root.WatchShelf, P = root.WatchPlanner, H = root.SpoilerHub;
  const {isVisible,buildDossierSnapshot} = root.DossierCore;
  const engine = new root.SpoilerLockStandalone.StandaloneEngine();
  const dayGap = (key,activity,now) => {
    for (let i=0; i<30; i++) {
      if (activity?.[P.dateKey(P.day(now,-i))]?.[key] > 0) return i;
    }
    return null;
  };
  function choices(state,packs,entries,now = new Date()) {
    const {watchList,watchSources={},watchStatuses={},watchUpdates={},watchActivity={}} = state;
    const trusted = new Map();
    for (const pack of Object.values(packs)) {
      const cursor = S.dossierCursor(pack,state,entries);
      if (cursor) trusted.set(cursor.key,{pack,point:cursor.point});
    }
    return watchList.filter(r => !watchStatuses[r.key]).map(row => {
      const {pack,point} = trusted.get(row.key) || {};
      const id = row.key.startsWith("pack:") ? row.key.slice(5) :
        H.matchWatchList([row],entries,watchSources)[0]?.entry.id;
      const latest = S.episode(row), gap = dayGap(row.key,watchActivity,now);
      const highest = S.stats(row).highest;
      const missing = point && point.episode < highest ? point.episode+(point.ms === null ? 1 : 0) : 0;
      const skipped = watchUpdates[row.key]?.skipped || [];
      let reason = "";
      if (!latest) reason = "待看还没有本机播放记录。开始观看并关联进度后即可回顾。";
      else if (!pack && id && !Object.hasOwn(packs,id)) reason = "此作品的知识包尚未启用，可到知识包中心核对版本。";
      else if (!pack && !id) reason = "暂无匹配的知识包。仍可续看和管理进度。";
      else if (!pack) reason = "无法唯一确认作品和集序，请核对作品名称、总集数与知识包版本。";
      else if (!point) reason = skipped.includes(1) ? "第 1 集已跳过，回顾保持锁定。" : "缺少第 1 集的播放记录，回顾保持锁定。";
      else if (missing) reason = `第 ${missing} 集${skipped.includes(missing) ? "已跳过" :
        S.episode(row,missing) ? "仍按上次位置保护" : "缺少播放记录"}，后续剧情保持锁定。`;
      return {row,pack,point,latest,gap,reason,packId:id};
    });
  }
  function picks(board) {
    const {resume,catchup,agenda} = board;
    const options = [];
    if (resume.length) {
      const {row,episode} = resume[0];
      options.push({row,label:"接着看",detail:`第 ${episode.number} 集 · ${S.clock(episode.at)}`,
        action:"继续观看 ↗",href:S.link(episode)});
    }
    if (catchup.length) {
      const {item,numbers} = catchup[0];
      options.push({row:item.row,label:"已核对待补",detail:`从第 ${numbers[0]} 集起 · 共 ${numbers.length} 集`,
        action:"去选集",href:"#queue/catchup"});
    }
    if (agenda.length) {
      const {row,plan} = agenda[0];
      options.push({row,label:"今日排期",detail:plan ? `预计 ${plan.time} · 手动排期` : "全天 · 原始放送参考",
        action:"查排期",href:"#queue/agenda"});
    }
    return options;
  }
  function windowFor(choice,span) {
    if (!choice?.point || !choice.pack) return null;
    const {pack,point:{episode,ms},gap} = choice;
    const count = [1,3,5].includes(span) ? span : gap >= 7 ? 5 : gap === 0 ? 1 : 3;
    const snap = buildDossierSnapshot(pack,episode,ms);
    let from = Math.max(1,episode-count+1);
    // A new episode may have no timed facts or the pack may have gaps. In automatic mode,
    // include the last available fact while keeping the upper boundary and manual ranges fixed.
    if (!span && snap.facts.length) from = Math.min(from,snap.facts.at(-1).revealed_at_ep);
    const facts = snap.facts.filter(f => f.revealed_at_ep >= from);
    const open = snap.foreshadowings.filter(f => f.status === "open");
    return {from,episode,ms,pack,snap,facts,open};
  }
  function askLocal(view,query) {
    const {pack,episode,ms} = view;
    return engine.answerStandalone(pack.pack_id,episode,query,{[pack.pack_id]:pack},ms).answer;
  }
  function endpoint(settings) {
    if (settings.runMode !== "local_backend") return "";
    try {
      const url = new URL(settings.apiBase);
      if (!["http:","https:"].includes(url.protocol) || !["localhost","127.0.0.1"].includes(url.hostname) ||
          url.username || url.password || url.search || url.hash) return "";
      return url.href.replace(/\/+$/u,"");
    } catch { return ""; }
  }
  function payload(view,question) {
    const base = {pack_id:view.pack.pack_id,position_ms:view.ms};
    return question ? {...base,episode:view.episode,query:question,enable_masking:true} :
      {...base,from_ep:view.from,to_ep:view.episode};
  }
  // Only show the audited answer. Never render traces, provider errors or rejected previews.
  function checkedAnswer(view,question,data) {
    const {pack,episode,ms,from,snap} = view;
    const report = data?.guardrail_report;
    if (data?.pack_id !== pack.pack_id || data.position_ms !== ms ||
        report?.passed !== true || report.risk_level !== "safe" || report.action_taken !== "pass" ||
        report.violations?.length || report.original_leaked_preview) return "";
    if (question ? data.episode !== episode || data.query !== question :
        data.from_ep !== from || data.to_ep !== episode || data.title !== pack.title) return "";
    const facts = question ? data.retrieved_facts : data.key_facts;
    const allowed = question ? snap.facts : view.facts;
    if (!Array.isArray(facts) || !facts.length || !facts.every(f => allowed.some(a =>
      a.id === f?.id && a.summary === f.summary && a.revealed_at_ep === f.revealed_at_ep &&
      a.revealed_at_ms === (f.revealed_at_ms ?? null)))) return "";
    const text = question ? data.answer : data.summary;
    if (typeof text !== "string" || !text.trim() || text.length > 12000) return "";
    const normalize = s => root.SpoilerLockStandalone.normalizeDanmakuText(s).toLowerCase().replace(/\s+/gu,"");
    const body = normalize(text);
    const contains = term => !!term && body.includes(normalize(term));
    if (engine.getFutureTerms(pack,episode-1).some(t => !isVisible(t,episode,ms) && contains(t.term))) return "";
    if ((pack.events || []).some(event => !isVisible(event,episode,ms) &&
        event.groups?.length && event.groups.every(group => group.some(contains)))) return "";
    return text.trim();
  }
  const api = {choices,picks,windowFor,askLocal,endpoint,payload,checkedAnswer};
  root.WatchAssistant = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(globalThis);
