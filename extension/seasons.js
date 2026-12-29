// Local metadata only. Similar titles influence ordering but never establish identity.
(function(root) {
  "use strict";
  const {norm,trackedSubjects} = root.AnimeCatalog;
  const labels = ["冬季","春季","夏季","秋季"];
  const genres = Object.freeze(["奇幻","科幻","冒险","动作","机甲","异世界","喜剧","恋爱","校园",
    "日常","美食","成长","音乐","运动","悬疑","惊悚","历史","剧情"]);
  const days = [1,2,3,4,5,6,0];
  const votes = ["like","avoid"];
  const pageSize = 18;
  // 严格校验 YYYY-MM-DD 日历日期并转为 UTC 午夜时间戳，避免非法日期静默滚入相邻月/年或产出 NaN。
  // 严格校验 ISO 日期时刻（如 YYYY-MM-DDTHH:MMZ / 带秒或时区偏移），防止 V8 将 2026-02-30 静默滚入 2026-03-02。
  const parseTimestamp = raw => {
    if (typeof raw !== "string") return null;
    const m = /^(\d{4}-\d{2}-\d{2})T(\d{2}):(\d{2})(?::(\d{2})(?:\.\d{1,3})?)?(?:Z|([+-]\d{2}):(\d{2}))$/.exec(raw);
    if (!m || !Number.isFinite(parseDayMs(m[1]))) return null;
    const hh = Number(m[2]), mm = Number(m[3]), ss = Number(m[4] || 0);
    if (hh > 23 || mm > 59 || ss > 59) return null;
    if (m[5]) {
      const oh = Math.abs(Number(m[5])), om = Number(m[6]);
      if (oh > 23 || om > 59) return null;
    }
    const d = new Date(raw);
    return Number.isFinite(+d) ? d : null;
  };
  const parseDayMs = day => {
    if (typeof day !== "string") return NaN;
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(day);
    if (!m) return NaN;
    const y = Number(m[1]), mo = Number(m[2]), d = Number(m[3]);
    const ms = Date.UTC(y, mo - 1, d);
    const check = new Date(ms);
    return check.getUTCFullYear() === y && check.getUTCMonth() === mo - 1 && check.getUTCDate() === d ? ms : NaN;
  };
  const quarter = date => date instanceof Date && Number.isFinite(+date) ? date.getFullYear()*4 + Math.floor(date.getMonth()/3) : null;
  const sourceQuarter = day => {
    const ms = parseDayMs(day);
    if (!Number.isFinite(ms)) return null;
    const d = new Date(ms);
    return d.getUTCFullYear()*4 + Math.floor(d.getUTCMonth()/3);
  };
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
    if (!action || typeof action !== "object") throw Error("推荐偏好格式有误");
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
      // 按原始首播日稳定分季，避免跨时区首播日期偏移到相邻季度；跳过非法日期条目。
      const id = sourceQuarter(item.start);
      if (id === null) continue;
      const premiereDate = parseTimestamp(entry.premiere);
      const startDay = premiereDate ? localDay(premiereDate) : item.start;
      const once = Boolean(entry.once && premiereDate && !item.weekly);
      const when = once ? premiereDate : parseTimestamp(item.weekly);
      const opening = !once && premiereDate && when && +premiereDate !== +when
        ? {time:pad(premiereDate.getHours())+":"+pad(premiereDate.getMinutes()),weeklyStart:localDay(when)} : null;
      if (!seasons.has(id)) seasons.set(id,[]);
      seasons.get(id).push({item,startDay,once,opening,names:entry.names,genres:topics.get(item.id) || [],weekday:when ? when.getDay() : -1,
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
      // 显式「感兴趣」权重（6）高于高分（5），避免已追高分作品再标记感兴趣时被降权或文案失真。
      const weight = prefs.votes[id] === "like" ? 6 : score >= 8 ? 5 :
        Array.isArray(row.episodes) && row.episodes.length ? 4 : 3;
      add(row.title,id,weight);
      const plan = plans[row.key];
      if (!Array.isArray(plan?.days) || (plan.start && plan.start === plan.end)) continue;
      for (const day of plan.days) {
        if (Number.isInteger(day) && day >= 0 && day <= 6) weekdays.add(day);
      }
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
    const safeNow = now instanceof Date && Number.isFinite(+now) ? now : new Date();
    const todayMs = Date.UTC(safeNow.getFullYear(),safeNow.getMonth(),safeNow.getDate());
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
      if (weekday < 0 || weekday > 6) unknown++;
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
          .sort((a,b) => b.weight-a.weight || (Number.isFinite(a.id) ? a.id : Infinity)-(Number.isFinite(b.id) ? b.id : Infinity))[0];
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
      // 按自然日比较距今天数，避免晚间时段偏向明天而非昨天；非法日期置为 Infinity 确保排序确定。
      const dayMs = parseDayMs(entry.startDay);
      const distance = Number.isFinite(dayMs) ? Math.abs(dayMs - todayMs) : Infinity;
      results.push({...entry,saved,score,reasons,distance,vote});
    }
    results.sort((a,b) => {
      if (sort === "name") return a.item.title.localeCompare(b.item.title,"zh-CN") || a.item.id-b.item.id;
      if (sort === "match" && (a.score !== b.score || a.distance !== b.distance))
        return b.score-a.score || a.distance-b.distance;
      const aOk = Number.isFinite(parseDayMs(a.startDay)), bOk = Number.isFinite(parseDayMs(b.startDay));
      if (aOk !== bOk) return aOk ? -1 : 1;
      return a.startDay.localeCompare(b.startDay) || a.item.id-b.item.id;
    });
    return {counts,results:sort === "match" && !q ? diversify(results) : results,
      owned,available,unknown,interests,dismissed,tagged,genreCounts};
  }
  const api = {quarter,sourceQuarter,name,prepare,browse,genres,genreIndex,preferences,change,count,pageSize};
  root.WatchSeasons = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(globalThis);
