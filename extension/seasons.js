// Local metadata only. Similar titles influence ordering but never establish identity.
(function(root) {
  "use strict";
  const {norm,trackedSubjects} = root.AnimeCatalog;
  const labels = ["冬季","春季","夏季","秋季"];
  const quarter = date => date.getFullYear()*4 + Math.floor(date.getMonth()/3);
  const name = id => `${Math.floor(id/4)} 年 ${labels[id%4]}`;
  const pad = n => String(n).padStart(2,"0");
  const stem = title => norm(title).replace(/(?:第(?:\d{1,2}|[一二三四五六七八九十])[季期部]|\d{1,2}期|\d{1,2}(?:st|nd|rd|th)season)$/u,"");
  function prepare(index) {
    const seasons = new Map(), names = new Map(), seen = new Set();
    for (const entry of index) {
      const {item} = entry;
      if (seen.has(item.id)) continue;
      seen.add(item.id);
      names.set(item.id,entry.names);
      if (!item.start) continue;
      // The snapshot stores a date (no time) for the start. Only weekly is an instant.
      const id = quarter(new Date(item.start+"T12:00"));
      const when = item.weekly ? new Date(item.weekly) : null;
      if (!seasons.has(id)) seasons.set(id,[]);
      seasons.get(id).push({item, names:entry.names, weekday:when?.getDay() ?? -1,
        time:when ? pad(when.getHours())+":"+pad(when.getMinutes()) : ""});
    }
    return {seasons,names,ids:[...seasons.keys()].sort((a,b) => b-a)};
  }
  function profile(catalog,{rows, sources={}, statuses={}, notes={}, plans={}}) {
    const series = new Map(), weekdays = new Map();
    for (const row of rows) {
      const score = notes[row.key]?.score || 0;
      if (statuses[row.key] || score && score < 6) continue;
      const id = sources[row.key]?.id || Number(row.key.match(/^bgm:(\d+)$/)?.[1]);
      const titles = [row.title,...(catalog.names.get(id) || [])];
      for (const raw of titles) {
        const key = stem(raw);
        if (key.length < 3 || /^\d+$/u.test(key)) continue;
        const weight = score >= 8 ? 5 : row.episodes.length ? 4 : 3;
        if (!series.has(key) || weight > series.get(key).weight) series.set(key,{weight,title:row.title});
      }
      for (const day of plans[row.key]?.days || []) weekdays.set(day,(weekdays.get(day) || 0)+1);
    }
    return {series,weekdays,tracked:trackedSubjects(rows,sources)};
  }
  function browse(catalog, state, {season,day=null,query="",sort="match",hide=true,now=new Date()}) {
    const {series,weekdays,tracked} = profile(catalog,state);
    const counts = Array(7).fill(0), results = [];
    const q = norm(query);
    let owned = 0, interests = 0, unknown = 0, available = 0;
    for (const entry of catalog.seasons.get(season) || []) {
      const {item,names,weekday} = entry;
      const saved = tracked.has(item.id);
      if (saved) owned++;
      if (hide && saved || q && !names.some(n => n.includes(q)) && q !== String(item.id)) continue;
      available++;
      if (weekday < 0) unknown++;
      else counts[weekday]++;
      if (day !== null && day !== weekday) continue;
      const reasons = [];
      let score = 0;
      if (sort === "match" && !saved) {
        const match = names.map(n => series.get(stem(n))).filter(Boolean).sort((a,b) => b.weight-a.weight)[0];
        if (match) {
          reasons.push((match.weight === 5 ? "你给过高分" : "片单有相似番名")+" · "+match.title);
          score += match.weight;
        }
        if (weekdays.has(weekday)) {
          reasons.push("符合你的追番日");
          score += 1;
        }
        if (score) interests++;
      }
      // Compare calendar dates without favouring tomorrow over yesterday in the evening.
      const distance = Math.abs(Date.parse(item.start) - Date.UTC(now.getFullYear(),now.getMonth(),now.getDate()));
      results.push({...entry,saved,score,reasons,distance});
    }
    results.sort((a,b) => {
      if (sort === "name") return a.item.title.localeCompare(b.item.title,"zh-CN") || a.item.id-b.item.id;
      if (sort === "match" && (a.score !== b.score || a.distance !== b.distance))
        return b.score-a.score || a.distance-b.distance;
      return a.item.start.localeCompare(b.item.start) || a.item.id-b.item.id;
    });
    return {counts,results,owned,available,unknown,interests};
  }
  const api = {quarter,name,prepare,browse};
  root.WatchSeasons = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(globalThis);
