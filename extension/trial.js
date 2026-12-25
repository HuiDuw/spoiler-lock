// Local calendar days, fixed seven-day trial. No titles, text, URLs or stable identifiers.
(function (root) {
  const tasks = Object.freeze({add:"搜番加番",link:"关联进度",resume:"继续观看",
    recap:"前情回顾",plan:"排期提醒",discover:"新番推荐"});
  const outcomes = Object.freeze({easy:"顺利",hard:"费劲",blocked:"没完成"});
  const ratings = Object.freeze({good:"体验不错",over:"误拦偏多",miss:"漏了剧透",slow:"加载慢"});
  const allowed = (dict,value) => typeof value === "string" && Object.hasOwn(dict,value);
  const plainObj = v => Boolean(v) && typeof v === "object" && !Array.isArray(v);
  function watchReport(row) {
    if (!plainObj(row?.watch)) return {};
    return Object.fromEntries(Object.keys(tasks).filter(k => Object.hasOwn(row.watch,k) && allowed(outcomes,row.watch[k]))
      .map(k => [k,row.watch[k]]));
  }
  function dayRow(raw) {
    if (!plainObj(raw)) return {segments:0, total:0, hidden:0, pending:0, rating:null};
    const count = n => Number.isSafeInteger(n) && n >= 0 ? n : 0;
    const segments = count(raw.segments), total = count(raw.total);
    const valid = segments <= total && total / 100000 <= segments;
    const hidden = valid && Number.isSafeInteger(raw.hidden) && raw.hidden >= 0 && raw.hidden <= total ? raw.hidden : 0;
    const pending = valid && Number.isSafeInteger(raw.pending) && raw.pending >= 0 && raw.pending <= total ? raw.pending : 0;
    const rating = valid && segments && allowed(ratings,raw.rating) ? raw.rating : null;
    const watch = watchReport(raw);
    const out = {segments:valid ? segments : 0, total:valid ? total : 0, hidden, pending, rating};
    if (Object.keys(watch).length) out.watch = watch;
    return out;
  }

  function day(date = new Date()) {
    const d = date instanceof Date && Number.isFinite(+date) ? date : new Date();
    return Math.floor(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()) / 86400000);
  }

  function active(state, today = day()) {
    return plainObj(state) && state.enabled === true && Number.isSafeInteger(state.start) &&
      Number.isSafeInteger(today) && today >= state.start && today < state.start + 7;
  }

  function update(state, action, today = day()) {
    if (!plainObj(action)) return state;
    if (action.type === "clear") return null;
    if (action.type === "start") {
      if (state) return state;
      if (!Number.isSafeInteger(today)) return state;
      return {enabled:true, start:today, days:{}};
    }
    if (!active(state, today)) return state;
    if (action.type === "stop") return {...state, enabled:false};
    const index = today - state.start;
    const safeDays = plainObj(state.days) ? state.days : {};
    // 归一化既有日记录，避免损坏的本地存储导致计数变成 NaN。
    const row = dayRow(Object.hasOwn(safeDays, index) ? safeDays[index] : null);
    if (action.type === "segment") {
      const {total, hidden, pending} = action;
      if (![total, hidden, pending].every(n => Number.isInteger(n) && n >= 0 && n <= 100000) ||
          !total || hidden > total || pending > total) return state;
      if (!Number.isSafeInteger(row.segments + 1) || !Number.isSafeInteger(row.total + total) ||
          !Number.isSafeInteger(row.hidden + hidden) || !Number.isSafeInteger(row.pending + pending)) return state;
      row.segments++;
      row.total += total;
      row.hidden += hidden;
      row.pending += pending;
    } else if (action.type === "rate" && row.segments && allowed(ratings,action.value)) {
      row.rating = action.value;
    } else if (action.type === "watch" && allowed(tasks,action.task) &&
        (action.value === null || allowed(outcomes,action.value))) {
      // Explicit self-reports only. An unsuccessful first attempt may have no player activity.
      const watch = watchReport(row);
      if (action.value === null) delete watch[action.task];
      else watch[action.task] = action.value;
      if (Object.keys(watch).length) row.watch = watch;
      else delete row.watch;
    } else return state;
    return {...state, days:{...safeDays, [index]:row}};
  }

  function report(state) {
    const safeDays = plainObj(state) && plainObj(state.days) ? state.days : {};
    const days = Array.from({length:7}, (_,i) => {
      const raw = Object.hasOwn(safeDays, i) ? safeDays[i] : null;
      const base = dayRow(raw);
      return {day:i+1, segments:base.segments, total:base.total, hidden:base.hidden,
        pending:base.pending, rating:base.rating, watch:watchReport(base)};
    });
    const withWatch = days.some(row => Object.keys(row.watch).length);
    if (!withWatch) for (const row of days) delete row.watch;
    return {format:withWatch ? "spoilerlock-trial-v2" : "spoilerlock-trial-v1",days};
  }
  const api = {day,active,update,report,tasks,outcomes,ratings};
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.SpoilerTrial = api;
})(globalThis);
