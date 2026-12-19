// A broadcast date is only a schedule. Only explicit platform evidence enters the watch queue.
(function(root) {
  "use strict";
  const sorted = values => [...new Set(values)].sort((a,b) => a-b);
  function ranges(numbers) {
    const values = sorted(numbers), parts = [];
    for (let i=0; i<values.length; i++) {
      const start = values[i];
      while (values[i+1] === values[i]+1) i++;
      parts.push(start === values[i] ? String(start) : start+"-"+values[i]);
    }
    return parts.join(", ");
  }
  function parseRanges(text,max = 9999) {
    const result = new Set();
    if (!text.trim()) return [];
    if (text.length > 50000) throw Error("集号列表过长");
    for (const part of text.trim().replace(/\s*[-~至]\s*/gu,"-").split(/[,，、\s]+/u)) {
      const m = /^([1-9]\d{0,3})(?:-([1-9]\d{0,3}))?$/.exec(part);
      if (!m || +m[1] > +(m[2] || m[1]) || +(m[2] || m[1]) > max)
        throw Error("请填写 1 至 "+max+" 内的集号，如 1-3, 5");
      for (let i=+m[1]; i<=+(m[2] || m[1]); i++) {
        if (result.has(i)) throw Error("请去掉重复集号 "+i);
        result.add(i);
      }
    }
    return sorted(result);
  }
  // Import only explicit, published main episodes of this exact season. Ignore all descriptive fields.
  function releases(data,row,now) {
    if (data?.format !== "spoilerlock-releases-v1" || !/^ss:[1-9]\d{0,15}$/.test(row.key) ||
        "ss:"+data.season_id !== row.key || !Array.isArray(data.episodes) || data.episodes.length > 20000)
      throw Error("请选择这部作品对应的 B 站季发布文件");
    const numbers = new Map(), ids = new Map();
    for (const e of data.episodes) {
      if (e?.kind !== "main" || e.published !== true || e.delayed === true) continue;
      if (!Number.isSafeInteger(e.publishedAt) || e.publishedAt < 100000000000 || e.publishedAt > now) continue;
      if (!Number.isSafeInteger(e.id) || e.id < 1 || !Number.isInteger(e.number) ||
          e.number < 1 || e.number > (row.total || 9999)) throw Error("正片编号无效");
      if ((ids.has(e.id) && ids.get(e.id) !== e.number) ||
          (numbers.has(e.number) && numbers.get(e.number) !== e.id)) throw Error("文件存在分集编号冲突");
      ids.set(e.id,e.number);
      numbers.set(e.number,e.id);
    }
    if (!numbers.size) throw Error("没有可核对的已发布正片");
    return sorted(numbers.keys());
  }
  function checkIn(row,state,action) {
    const confirmed = parseRanges(action.confirmed,row.total || 9999);
    const skipped = parseRanges(action.skipped,row.total || 9999);
    const before = new Set(state.confirmed || []), current = new Set(confirmed);
    for (const e of row.episodes) before.add(e.number);
    const added = state.confirmed ? sorted([...(state.added || []).filter(n => current.has(n)),
      ...confirmed.filter(n => !before.has(n))]) : [];
    const known = new Set([...confirmed,...row.episodes.map(e => e.number)]);
    if (skipped.some(n => !known.has(n))) throw Error("跳过的集号须在已核对或播放过的集数中");
    return {...state,confirmed,skipped,added};
  }
  function queue(row,state = {}) {
    const seen = new Set(state.skipped || []);
    for (const e of row.episodes) if (e.done) seen.add(e.number);
    const known = sorted([...(state.confirmed || []),...row.episodes.map(e => e.number)]);
    return {unseen:known.filter(n => !seen.has(n)),added:(state.added || []).filter(n => !seen.has(n))};
  }

  const identity = v => v.ep+"-"+v.sort;
  function schedule(item,state,today) {
    if (!item?.checked) return {changes:[],batches:[],due:[],gap:false};
    const old = state?.baseline || [];
    const changes = [], groups = new Map(), due = [];
    const previous = v => old.find(p => v.eid && p.eid ? p.eid === v.eid : identity(p) === identity(v));
    const unique = new Map();
    for (const v of item.dates) unique.set(identity(v),v);
    const dates = [...unique.values()];
    for (const v of dates) {
      const prior = previous(v);
      if (v.day >= today) groups.set(v.day,(groups.get(v.day) || 0)+1);
      if (v.day === today) due.push(v);
      if (!old.length || (v.day < today && (!prior || prior.day < today))) continue;
      if (!prior || prior.day !== v.day) changes.push({...v,from:prior?.day || "",
        kind:!prior ? "新增排期" : prior.day < v.day ? "延期" : "提前"});
    }
    for (const v of item.undated || []) {
      const prior = previous(v);
      if (prior && prior.day >= today) changes.push({...v,kind:"日期待定",from:prior.day,day:""});
    }
    const batches = [...groups].filter(([,count]) => count>1);
    // A gap after two weekly intervals is a clue, never evidence of cancellation.
    const days = [...new Set(dates.map(v => v.day))].sort();
    const prior = days.filter(d => d<=today).slice(-3).map(Date.parse);
    const future = days.find(d => d>today);
    const week = 7*86400000;
    const gap = prior.length === 3 && prior[1]-prior[0] === week && prior[2]-prior[1] === week &&
      !(item.end && item.end <= today) && (!item.eps || !dates.some(v => (v.ep || v.sort) === item.eps && v.day<=today)) &&
      (future ? Date.parse(future) : Date.parse(today))-prior[2] >= 2*week;
    return {changes,batches,due,gap};
  }
  function summary(rows,sources,states,today,statuses = {}) {
    const items = rows.map(row => {
      const state = states[row.key] || {}, source = sources[row.key];
      const paused = Boolean(statuses?.[row.key]);
      const calendar = WatchShelf.stats(row).finished || paused ? null : source;
      return {row,state,source,paused,...queue(row,state),...schedule(calendar,state,today)};
    });
    const total = field => items.reduce((n,i) => n + (i.paused ? 0 : i[field].length),0);
    return {items,changes:total("changes"),added:total("added"),unseen:total("unseen"),
      due:total("due"),pending:rows.filter(r => !statuses?.[r.key] && WatchShelf.pending(r)).length};
  }

  // A saved path may resume an episode. A confirmed number alone never becomes a guessed ep URL.
  function dashboard(rows,sources,states,plans,statuses,now = new Date()) {
    const report = summary(rows,sources,states,WatchPlanner.dateKey(now),statuses);
    const resume = [], catchup = [];
    let missing = 0;
    for (const item of report.items) {
      const {row,paused,unseen} = item;
      if (paused || !unseen.length || WatchShelf.pending(row)) continue;
      const remaining = new Set(unseen);
      // Tracking moves the last touched episode to the end. Backups also have an explicit latest.
      const episodes = row.episodes.filter(ep => remaining.delete(ep.number)).reverse();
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
    for (const event of WatchPlanner.calendar(rows,plans,sources,now,1,statuses)) {
      const {row,plan,record} = event;
      if (!agenda.has(row.key)) agenda.set(row.key,{row,plan,records:[]});
      if (record) agenda.get(row.key).records.push(record);
    }
    return {report,resume,catchup,missing,agenda:[...agenda.values()]};
  }
  root.WatchUpdates = {ranges,parseRanges,releases,checkIn,queue,schedule,summary,dashboard};
})(globalThis);
