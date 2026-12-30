// A broadcast date is only a schedule. Only explicit platform evidence enters the watch queue.
(function(root) {
  "use strict";
  const asObj = v => v && typeof v === "object" && !Array.isArray(v) ? v : {};
  const asArray = v => Array.isArray(v) ? v : [];
  const hasOwn = (obj, key) => Object.hasOwn(obj, key);
  const isoDay = s => typeof s === "string" && /^\d{4}-\d{2}-\d{2}$/.test(s) &&
    Number.isFinite(Date.parse(s)) && new Date(s).toISOString().slice(0,10) === s;
  const sorted = values => [...new Set(values)].sort((a,b) => a-b);
  function ranges(numbers) {
    if (!Array.isArray(numbers) || !numbers.length) return "";
    const values = sorted(numbers.filter(n => Number.isInteger(n) && n >= 1)), parts = [];
    for (let i=0; i<values.length; i++) {
      const start = values[i];
      while (values[i+1] === values[i]+1) i++;
      parts.push(start === values[i] ? String(start) : start+"-"+values[i]);
    }
    return parts.join(", ");
  }
  function parseRanges(text,max = 9999) {
    if (typeof text !== "string") throw Error("请填写有效的集号列表");
    const limit = Number.isInteger(max) && max > 0 ? Math.min(max,9999) : 9999;
    const result = new Set();
    if (!text.trim()) return [];
    if (text.length > 50000) throw Error("集号列表过长");
    for (const part of text.trim().replace(/\s*[-~至]\s*/gu,"-").split(/[,，、\s]+/u)) {
      const m = /^([1-9]\d{0,3})(?:-([1-9]\d{0,3}))?$/.exec(part);
      if (!m || +m[1] > +(m[2] || m[1]) || +(m[2] || m[1]) > limit)
        throw Error("请填写 1 至 "+limit+" 内的集号，如 1-3, 5");
      for (let i=+m[1]; i<=+(m[2] || m[1]); i++) {
        if (result.has(i)) throw Error("请去掉重复集号 "+i);
        result.add(i);
      }
    }
    return sorted(result);
  }
  // Import only explicit, published main episodes of this exact season. Ignore all descriptive fields.
  function releases(data,row,now = Date.now()) {
    if (!Number.isFinite(now)) throw Error("当前时间无效");
    if (!row || typeof row !== "object" || data?.format !== "spoilerlock-releases-v1" ||
        !/^ss:[1-9]\d{0,15}$/.test(row.key) || !Number.isSafeInteger(data.season_id) ||
        data.season_id < 1 || "ss:"+data.season_id !== row.key ||
        !Array.isArray(data.episodes) || data.episodes.length > 20000)
      throw Error("请选择这部作品对应的 B 站季发布文件");
    const maxEp = Number.isInteger(row.total) && row.total > 0 ? Math.min(row.total,9999) : 9999;
    const numbers = new Map(), ids = new Map();
    for (const e of data.episodes) {
      if (e?.kind !== "main" || e.published !== true || e.delayed === true) continue;
      if (!Number.isSafeInteger(e.publishedAt) || e.publishedAt < 100000000000 || e.publishedAt > now) continue;
      if (!Number.isSafeInteger(e.id) || e.id < 1 || !Number.isInteger(e.number) ||
          e.number < 1 || e.number > maxEp) throw Error("正片编号无效");
      if ((ids.has(e.id) && ids.get(e.id) !== e.number) ||
          (numbers.has(e.number) && numbers.get(e.number) !== e.id)) throw Error("文件存在分集编号冲突");
      ids.set(e.id,e.number);
      numbers.set(e.number,e.id);
    }
    if (!numbers.size) throw Error("没有可核对的已发布正片");
    return sorted(numbers.keys());
  }
  function checkIn(row,state,action) {
    if (!row || typeof row !== "object") throw Error("作品记录无效");
    const safeState = asObj(state);
    const episodes = asArray(row.episodes);
    const maxEp = Number.isInteger(row.total) && row.total > 0 ? Math.min(row.total,9999) : 9999;
    const confirmed = parseRanges(action?.confirmed ?? "",maxEp);
    const skipped = parseRanges(action?.skipped ?? "",maxEp);
    const priorConfirmed = asArray(safeState.confirmed);
    const before = new Set(priorConfirmed), current = new Set(confirmed);
    for (const e of episodes) if (e && Number.isInteger(e.number)) before.add(e.number);
    const added = safeState.confirmed ? sorted([...asArray(safeState.added).filter(n => current.has(n)),
      ...confirmed.filter(n => !before.has(n))]) : [];
    const known = new Set([...confirmed,...episodes.filter(e => e && Number.isInteger(e.number)).map(e => e.number)]);
    const prior = new Set(asArray(row.priorDone));
    if (skipped.some(n=>prior.has(n))) throw Error("该集已补记看完，请先在管理进度中取消补记");
    if (skipped.some(n => !known.has(n))) throw Error("跳过的集号须在已核对或播放过的集数中");
    return {...safeState,confirmed,skipped,added};
  }
  function queue(row,state = {}) {
    const safeState = asObj(state);
    const episodes = asArray(row?.episodes);
    const seen = new Set([...asArray(safeState.skipped),...asArray(row?.priorDone)]);
    for (const e of episodes) if (e?.done) seen.add(e.number);
    const known = sorted([...asArray(safeState.confirmed),...episodes.filter(e => e && Number.isInteger(e.number)).map(e => e.number)]);
    return {
      unseen:known.filter(n => !seen.has(n)),
      added:sorted(asArray(safeState.added).filter(n => Number.isInteger(n) && n >= 1 && !seen.has(n))),
    };
  }

  const identity = v => v.ep+"-"+v.sort;
  const sameEpisode = (a,b) => Boolean(a && b) && (a.eid && b.eid ? a.eid === b.eid : identity(a) === identity(b));
  function schedule(item,state,today) {
    if (!item?.checked || !isoDay(today)) return {changes:[],batches:[],due:[],gap:false};
    const old = asArray(state?.baseline).filter(p => p && typeof p === "object" && isoDay(p.day));
    const changes = [], groups = new Map(), due = [];
    const previous = v => old.find(p => sameEpisode(p,v));
    const unique = new Map();
    for (const v of asArray(item.dates)) {
      if (!v || typeof v !== "object" || !isoDay(v.day)) continue;
      unique.set(identity(v),v);
    }
    const dates = [...unique.values()];
    for (const v of dates) {
      const prior = previous(v);
      if (v.day >= today) groups.set(v.day,(groups.get(v.day) || 0)+1);
      if (v.day === today) due.push(v);
      if (!old.length || (v.day < today && (!prior || prior.day < today))) continue;
      if (!prior || prior.day !== v.day) changes.push({...v,from:prior?.day || "",
        kind:!prior ? "新增排期" : prior.day < v.day ? "延期" : "提前"});
    }
    const seenUndated = new Set();
    for (const v of asArray(item.undated)) {
      if (!v || typeof v !== "object") continue;
      const uid = v.eid ? "e:"+v.eid : "i:"+identity(v);
      if (seenUndated.has(uid)) continue;
      seenUndated.add(uid);
      const prior = previous(v);
      if (prior && prior.day >= today) changes.push({...v,kind:"日期待定",from:prior.day,day:""});
    }
    const batches = [...groups].filter(([,count]) => count>1);
    // A gap after two weekly intervals is a clue, never evidence of cancellation.
    const days = [...new Set(dates.map(v => v.day))].sort();
    const prior = days.filter(d => d<=today).slice(-3).map(Date.parse);
    const future = days.find(d => d>today);
    const week = 7*86400000;
    const gap = prior.length === 3 && prior.every(Number.isFinite) &&
      prior[1]-prior[0] === week && prior[2]-prior[1] === week &&
      !(item.end && isoDay(item.end) && item.end <= today) &&
      (!item.eps || !dates.some(v => (v.ep || v.sort) === item.eps && v.day<=today)) &&
      (future ? Date.parse(future) : Date.parse(today))-prior[2] >= 2*week;
    return {changes,batches,due,gap};
  }
  // Only propose a one-to-one schedule change. Never infer a cancellation from a gap,
  // reassign a double episode, or replace a manual exception, even if both dates match.
  function proposal(item,state,plan,change,today) {
    if (!plan || !item?.id || !isoDay(item.checked) || !isoDay(today) ||
        !isoDay(change?.from) || !isoDay(change.day) || change.day < today ||
        change.from === change.day || (!change.ep && !change.sort) ||
        hasOwn(plan.exceptions || {},change.from) || hasOwn(plan.exceptions || {},change.day)) return null;
    const old = asArray(state?.baseline), dates = asArray(item.dates);
    const unique = (list,day) => {
      const match = list.filter(v => v?.day === day || sameEpisode(v,change));
      return match.length === 1 && match[0].day === day && sameEpisode(match[0],change);
    };
    if (!unique(old,change.from) || !unique(dates,change.day) ||
        dates.some(v => v?.day === change.from) || old.some(v => v?.day === change.day) ||
        asArray(item.undated).some(v => sameEpisode(v,change))) return null;
    try {
      // Reuse exactly the same bounds, weekday and collision checks as a manual move.
      const p = WatchPlanner.schedule(plan);
      WatchPlanner.schedule({...p,exceptions:{...p.exceptions,[change.from]:{day:change.day,time:p.time}}});
    } catch { return null; }
    return {id:item.id,eid:change.eid || 0,ep:change.ep || 0,sort:change.sort || 0,
      from:change.from,day:change.day};
  }
  function summary(rows,sources,states,today,statuses = {}) {
    const safeRows = asArray(rows).filter(Boolean);
    const safeSources = asObj(sources);
    const safeStates = asObj(states);
    const safeStatuses = asObj(statuses);
    const items = safeRows.map(row => {
      const state = hasOwn(safeStates,row.key) ? asObj(safeStates[row.key]) : {};
      const source = hasOwn(safeSources,row.key) ? safeSources[row.key] : undefined;
      const paused = hasOwn(safeStatuses,row.key) && Boolean(safeStatuses[row.key]);
      const calendar = WatchShelf.stats(row).finished || paused ? null : source;
      return {row,state,source,paused,...queue(row,state),...schedule(calendar,state,today)};
    });
    const total = field => items.reduce((n,i) => n + (i.paused ? 0 : i[field].length),0);
    return {items,changes:total("changes"),added:total("added"),unseen:total("unseen"),
      due:total("due"),pending:safeRows.filter(r => !(hasOwn(safeStatuses,r.key) && safeStatuses[r.key]) && WatchShelf.pending(r)).length};
  }

  const biliEpisode = path => typeof path === "string" && /^\/bangumi\/play\/ep[1-9]\d{0,15}$/.test(path);
  // Player durations are local display hints. A season link, a clip in a
  // different part or a repeated path cannot establish this episode's length.
  function validLength(ep,hint) {
    return ep && hint && hint.number === ep.number && hint.path === ep.path &&
      (biliEpisode(ep.path) || (typeof ep.path === "string" && ep.path.startsWith("/video/") &&
        WatchShelf.pathFor("https://www.bilibili.com"+ep.path) === ep.path)) &&
      Number.isInteger(hint.seconds) && hint.seconds >= 30 && hint.seconds <= 21600 &&
      hint.seconds >= ep.peak && hint.seconds >= ep.at;
  }
  function rememberLength(row,state,action) {
    const ep = WatchShelf.episode(row,action.number);
    const hint = {number:action.number,path:action.path,seconds:action.duration};
    if (!validLength(ep,hint) || row.episodes.some(e=>e!==ep && e.path===ep.path)) return null;
    const saved = asArray(state?.lengths);
    if (saved.some(h=>validLength(ep,h) && hint.seconds === h.seconds)) return null;
    return [hint,...saved.filter(h=>h && h.number !== ep.number && h.path !== ep.path)].slice(0,12);
  }
  function remaining(row,ep,state) {
    if (!ep || ep.done || asArray(state?.skipped).includes(ep.number)) return null;
    const hint = asArray(state?.lengths).find(h=>validLength(ep,h));
    if (!hint || hint.seconds <= ep.at || row.episodes.some(e=>e.number !== ep.number && e.path === ep.path)) return null;
    return hint.seconds-ep.at;
  }
  function fitMinutes(board,states,minutes) {
    const limit = [10,15,30].includes(minutes) ? minutes*60 : 0;
    let available = 0, fits = 0, unknown = board.following.length;
    const entries = [];
    for (const entry of board.resume) {
      const {row} = entry;
      const episodes = entry.episodes.filter(ep=>{
        const left = remaining(row,ep,states?.[row.key]);
        if (left === null) { unknown++; return false; }
        available++;
        if (!limit || left > limit) return false;
        fits++;
        return true;
      });
      if (episodes.length) entries.push({row,episodes,
        episode:episodes.includes(entry.episode) ? entry.episode : episodes[0]});
    }
    return {available,fits,unknown,entries:limit ? entries : board.resume};
  }
  // Adjacent episode links are shortcuts, never release confirmations or viewing evidence.
  function adjacent(row,state,now,observed) {
    const ep = WatchShelf.episode(row);
    const hint = observed || state?.nextLink;
    if (!row?.active || !ep || !hint || !biliEpisode(ep.path) || !biliEpisode(hint.path) ||
        ep.path === hint.path || hint.number !== ep.number+1 || hint.number > (row.total || WatchShelf.maxEpisode) ||
        asArray(state?.skipped).some(n=>n===ep.number || n===hint.number) ||
        row.episodes.some(r=>r.number > ep.number || r.path === hint.path)) return null;
    if (!observed && (hint.from !== ep.path || !Number.isSafeInteger(hint.seen) ||
        hint.seen > now || now-hint.seen > 30*86400000)) return null;
    return {from:ep.path,number:hint.number,path:hint.path,seen:observed ? now : hint.seen};
  }
  function nextEpisode(row,state,now) {
    if (!state?.nextLink) return null;
    const latest = WatchShelf.episode(row);
    if (!latest?.done) return null;
    const skipped = new Set(asArray(state.skipped));
    const recorded = new Set([...row.episodes.map(ep=>ep.number),...asArray(row.priorDone)]);
    if (row.episodes.some(e=>!e.done && !skipped.has(e.number)) ||
        asArray(state.confirmed).some(n=>n < latest.number && !recorded.has(n) && !skipped.has(n))) return null;
    const hint = adjacent(row,state,now);
    if (!hint) return null;
    return {row,number:hint.number,previous:latest.number,href:"https://www.bilibili.com"+hint.path};
  }
  // A picker is a manual fallback. It never contributes to release or resume counts.
  function picker(row,source) {
    const base = "https://www.bilibili.com/bangumi/";
    if (/^ss:[1-9]\d{0,15}$/.test(row?.key))
      return {label:"去 B 站选集",href:base+"play/ss"+row.key.slice(3)};
    if (Number.isInteger(source?.media) && source.media > 0 && source.media < 1e9)
      return {label:"去 B 站选集",href:base+"media/md"+source.media+"/"};
    const last = WatchShelf.episode(row);
    if (!biliEpisode(last?.path)) return null;
    return {label:"回第 "+last.number+" 集选集",href:"https://www.bilibili.com"+last.path};
  }
  function lastPicker(report) {
    for (const {row,source,state,paused} of report.items) {
      const ep = WatchShelf.episode(row);
      if (paused || !row.active || !ep?.done || ep.number >= (row.total || WatchShelf.maxEpisode) ||
          asArray(state.skipped).includes(ep.number)) continue;
      const target = picker(row,source);
      if (target) return {row,...target};
    }
    return null;
  }
  // A saved path may resume an episode. A confirmed number alone never becomes a guessed ep URL.
  function dashboard(rows,sources,states,plans,statuses,now = new Date()) {
    const nowDate = now instanceof Date && Number.isFinite(now.getTime()) ? now : new Date();
    const safePlans = asObj(plans);
    const safeStatuses = asObj(statuses);
    const report = summary(rows,sources,states,WatchPlanner.dateKey(nowDate),safeStatuses);
    const resume = [], catchup = [], following = [];
    let missing = 0;
    for (const item of report.items) {
      const {row,paused,unseen} = item;
      if (paused || WatchShelf.pending(row)) continue;
      const next = nextEpisode(row,item.state,+nowDate);
      if (next) following.push(next);
      if (!unseen.length) continue;
      const remaining = new Set(unseen);
      // Tracking moves the last touched episode to the end. Backups also have an explicit latest.
      const episodes = asArray(row.episodes).filter(ep => ep && remaining.delete(ep.number)).reverse();
      if (episodes.length) {
        const episode = episodes.find(ep => ep.number === row.latest) || episodes[0];
        resume.push({row,episode,episodes});
      }
      if (remaining.size) {
        catchup.push({item,numbers:[...remaining]});
        missing += remaining.size;
      }
    }
    const agenda = new Map();
    for (const event of WatchPlanner.calendar(asArray(rows).filter(Boolean),safePlans,asObj(sources),nowDate,1,safeStatuses)) {
      const {row,plan,record} = event;
      if (!agenda.has(row.key)) agenda.set(row.key,{row,plan,time:event.time,
        movedFrom:event.changed ? event.originalDay : "",records:[]});
      if (record) agenda.get(row.key).records.push(record);
    }
    return {report,resume,following,catchup,missing,agenda:[...agenda.values()]};
  }
  root.WatchUpdates = {ranges,parseRanges,releases,checkIn,queue,schedule,proposal,summary,adjacent,nextEpisode,picker,lastPicker,
    rememberLength,remaining,fitMinutes,dashboard};
})(globalThis);
