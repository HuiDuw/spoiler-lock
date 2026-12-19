// Local metadata only. Similar titles influence ordering but never establish identity.
(function(root) {
  "use strict";
  const {norm,trackedSubjects} = root.AnimeCatalog;
  const labels = ["冬季","春季","夏季","秋季"];
  const genres = Object.freeze(["奇幻","科幻","冒险","动作","机甲","异世界","喜剧","恋爱","校园",
    "日常","成长","音乐","运动","悬疑","惊悚","历史","剧情"]);
  const days = [1,2,3,4,5,6,0];
  const votes = ["like","avoid"];
  const pageSize = 18;
  const quarter = date => date.getFullYear()*4 + Math.floor(date.getMonth()/3);
  const sourceQuarter = day => Number(day.slice(0,4))*4 + Math.floor((Number(day.slice(5,7))-1)/3);
  const name = id => `${Math.floor(id/4)} 年 ${labels[id%4]}`;
  const pad = n => String(n).padStart(2,"0");
  const localDay = date => `${date.getFullYear()}-${pad(date.getMonth()+1)}-${pad(date.getDate())}`;
  const stem = title => norm(title).replace(/(?:第(?:\d{1,2}|[一二三四五六七八九十])[季期部]|\d{1,2}期|\d{1,2}(?:st|nd|rd|th)season)$/u,"");
  // Only explicit choices are persisted. No titles, queries, clicks or viewing history.
  function preferences(raw) {
    const selected = (options, list) => options.filter(v => Array.isArray(list) && list.includes(v));
    const ratings = {};
    if (raw?.votes && typeof raw.votes === "object" && !Array.isArray(raw.votes)) {
      for (const [id, value] of Object.entries(raw.votes)) {
        if (/^[1-9]\d{0,8}$/.test(id) && votes.includes(value)) ratings[id] = value;
      }
    }
    return {days:selected(days,raw?.days),genres:selected(genres,raw?.genres),votes:ratings};
  }
  const count = prefs => prefs.days.length + prefs.genres.length + Object.keys(prefs.votes).length;

  // Apply to the latest state under the worker's lock. Reject stale undos or bulk clears.
  function change(raw, action) {
    const next = preferences(raw);
    const stale = () => { throw Error("另一页已经修改了偏好，请核对后重试。"); };
    if (action.field === "clear") {
      if (JSON.stringify(preferences(action.before)) !== JSON.stringify(next)) stale();
      return preferences();
    }
    if (action.field === "votes" && Number.isInteger(action.id) && action.id > 0 && action.id < 1e9 &&
        (action.value === null || votes.includes(action.value))) {
      if ((next.votes[action.id] ?? null) !== action.before) stale();
      if (action.value) next.votes[action.id] = action.value;
      else delete next.votes[action.id];
    } else if ((action.field === "days" && days.includes(action.id) ||
                action.field === "genres" && genres.includes(action.id)) && typeof action.value === "boolean") {
      const list = next[action.field];
      if (list.includes(action.id) !== action.before) stale();
      next[action.field] = action.value ? [...list,action.id] : list.filter(v => v !== action.id);
    } else throw Error("推荐偏好格式有误");
    return preferences(next);
  }

  function genreIndex(snapshot, supplemented = new Set()) {
    const result = new Map();
    if (!snapshot?.groups || !Array.isArray(snapshot.items)) return result;
    for (const row of snapshot.items) {
      if (!Array.isArray(row)) continue;
      const [sid,,ids] = row;
      if (!Number.isInteger(sid) || !Array.isArray(ids)) continue;
      const tags = genres.filter(tag => Array.isArray(snapshot.groups[tag]) &&
        ids.some(id => Number.isInteger(id) && snapshot.groups[tag].includes(id)));
      if (tags.length) result.set(sid,tags);
    }
    const extra = snapshot.supplement?.items;
    if (Array.isArray(extra)) for (const row of extra) {
      if (!Array.isArray(row)) continue;
      const [sid,labels] = row;
      if (!Number.isInteger(sid) || result.has(sid) || !Array.isArray(labels)) continue;
      const tags = genres.filter(tag => labels.includes(tag));
      if (!tags.length || tags.length !== labels.length) continue;
      result.set(sid,tags);
      supplemented.add(sid);
    }
    return result;
  }

  function prepare(index, topics = new Map()) {
    const seasons = new Map(), names = new Map(), items = new Map();
    for (const entry of index) {
      const {item} = entry;
      if (names.has(item.id)) continue;
      names.set(item.id,entry.names);
      items.set(item.id,item);
      if (!item.start) continue;
      // Keep source quarters stable even if the premiere lands in another local month.
      const id = sourceQuarter(item.start);
      const startDay = entry.premiere ? localDay(new Date(entry.premiere)) : item.start;
      const when = item.weekly ? new Date(item.weekly) : null;
      if (!seasons.has(id)) seasons.set(id,[]);
      seasons.get(id).push({item,startDay,names:entry.names,genres:topics.get(item.id) || [],weekday:when?.getDay() ?? -1,
        time:when ? pad(when.getHours())+":"+pad(when.getMinutes()) : ""});
    }
    return {seasons,names,items,topics,ids:[...seasons.keys()].sort((a,b) => b-a)};
  }
  const family = raw => {
    const key = stem(raw);
    return key.length >= 3 && !/^\d+$/u.test(key) ? key : "";
  };
  function profile(catalog,{rows, sources={}, statuses={}, notes={}, plans={}},prefs) {
    const series = new Map(), weekdays = new Set(), favorites = new Map();
    const tracked = trackedSubjects(rows,sources);
    function add(title, id, weight) {
      for (const raw of [title,...(catalog.names.get(id) || [])]) {
        const key = family(raw);
        if (key && (!series.has(key) || weight > series.get(key).weight)) series.set(key,{weight,title,id});
      }
      if (weight >= 5) for (const tag of catalog.topics.get(id) || []) {
        if (!favorites.has(tag)) favorites.set(tag,new Set());
        favorites.get(tag).add(id);
      }
    }
    for (const row of rows) {
      const score = notes[row.key]?.score || 0;
      if (statuses[row.key] || score && score < 6) continue;
      const id = sources[row.key]?.id || Number(row.key.match(/^bgm:(\d+)$/)?.[1]);
      if (prefs.votes[id] === "avoid") continue;
      add(row.title,id,score >= 8 ? 5 : prefs.votes[id] === "like" ? 6 : row.episodes.length ? 4 : 3);
      for (const day of plans[row.key]?.days || []) weekdays.add(day);
    }
    for (const [key, vote] of Object.entries(prefs.votes)) {
      const id = Number(key);
      if (vote === "like" && !tracked.has(id) && catalog.items.has(id)) add(catalog.items.get(id).title,id,6);
    }
    return {series,weekdays,favorites,tracked};
  }
  // Keep at most one unpinned entry per similar title on the first page when possible.
  // Preserve every ID and preserve the original order among all deferred entries.
  function diversify(sorted) {
    if (sorted.length <= pageSize) return sorted;
    const seen = new Set(), first = [], later = [];
    for (const row of sorted) {
      const keys = row.names.map(family).filter(Boolean);
      if (first.length < pageSize && (row.vote === "like" || !keys.some(key => seen.has(key)))) {
        first.push(row);
        for (const key of keys) seen.add(key);
      } else later.push(row);
    }
    return first.concat(later);
  }
  function browse(catalog, state, {season,day=null,query="",sort="match",hide=true,now=new Date()}) {
    const prefs = preferences(state.preferences);
    const {series,weekdays,favorites,tracked} = profile(catalog,state,prefs);
    const counts = Array(7).fill(0), results = [];
    const genreCounts = Object.fromEntries(genres.map(tag => [tag,0]));
    const q = norm(query);
    let owned = 0, interests = 0, unknown = 0, available = 0, dismissed = 0, tagged = 0;
    for (const entry of catalog.seasons.get(season) || []) {
      const {item,names,weekday} = entry;
      const saved = tracked.has(item.id);
      const vote = prefs.votes[item.id] || null;
      if (saved) owned++;
      if (entry.genres.length) tagged++;
      for (const tag of entry.genres) genreCounts[tag]++;
      if (hide && saved || q && !names.some(n => n.includes(q)) && q !== String(item.id)) continue;
      if (sort === "match" && !q && vote === "avoid") {
        if (day === null || day === weekday) dismissed++;
        continue;
      }
      available++;
      if (weekday < 0) unknown++;
      else counts[weekday]++;
      if (day !== null && day !== weekday) continue;
      const reasons = [];
      let score = 0;
      if (sort === "match" && !saved && vote !== "avoid") {
        if (vote === "like") {
          reasons.push("你标记了感兴趣");
          score += 20;
        }
        const match = names.map(n => series.get(family(n))).filter(v => v && v.id !== item.id)
          .sort((a,b) => b.weight-a.weight)[0];
        if (match) {
          const reason = match.weight === 6 ? "感兴趣的相似番名" : match.weight === 5 ? "你给过高分" : "片单有相似番名";
          reasons.push(reason+" · "+match.title);
          score += match.weight;
        }
        const chosen = entry.genres.filter(tag => prefs.genres.includes(tag));
        // Two distinct, independently chosen subjects are needed to infer a genre.
        const related = entry.genres.find(tag => {
          const ids = favorites.get(tag);
          return ids && ids.size - Number(ids.has(item.id)) >= 2;
        });
        if (chosen.length) {
          reasons.push("偏好题材 · "+chosen.join("、"));
          score += 4 + Math.min(chosen.length-1,2);
        } else if (related) {
          reasons.push("多部高分或感兴趣作品也有「"+related+"」");
          score += 2;
        }
        if (prefs.days.includes(weekday)) {
          reasons.push("符合常看星期");
          score += 3;
        } else if (weekdays.has(weekday)) {
          reasons.push("符合你的追番日");
          score += 1;
        }
        if (score) interests++;
      }
      // Compare calendar dates without favouring tomorrow over yesterday in the evening.
      const distance = Math.abs(Date.parse(entry.startDay) - Date.UTC(now.getFullYear(),now.getMonth(),now.getDate()));
      results.push({...entry,saved,score,reasons,distance,vote});
    }
    results.sort((a,b) => {
      if (sort === "name") return a.item.title.localeCompare(b.item.title,"zh-CN") || a.item.id-b.item.id;
      if (sort === "match" && (a.score !== b.score || a.distance !== b.distance))
        return b.score-a.score || a.distance-b.distance;
      return a.startDay.localeCompare(b.startDay) || a.item.id-b.item.id;
    });
    return {counts,results:sort === "match" && !q ? diversify(results) : results,
      owned,available,unknown,interests,dismissed,tagged,genreCounts};
  }
  const api = {quarter,sourceQuarter,name,prepare,browse,genres,genreIndex,preferences,change,count,pageSize};
  root.WatchSeasons = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(globalThis);
