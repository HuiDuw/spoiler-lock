// Local calendar days, fixed seven-day trial. No titles, text, URLs or stable identifiers.
(function (root) {
  const tasks = Object.freeze({add:"搜番加番",link:"关联进度",resume:"继续观看",
    recap:"前情回顾",plan:"排期提醒",discover:"新番推荐"});
  const outcomes = Object.freeze({easy:"顺利",hard:"费劲",blocked:"没完成"});
  const ratings = Object.freeze({good:"体验不错",over:"误拦偏多",miss:"漏了剧透",slow:"加载慢"});
  const allowed = (dict,value) => typeof value === "string" && Object.hasOwn(dict,value);
  function watchReport(row) {
    return Object.fromEntries(Object.keys(tasks).filter(k => allowed(outcomes,row?.watch?.[k]))
      .map(k => [k,row.watch[k]]));
  }

  function day(date = new Date()) {
    return Math.floor(Date.UTC(date.getFullYear(), date.getMonth(), date.getDate()) / 86400000);
  }

  function active(state, today = day()) {
    return state?.enabled === true && Number.isInteger(state.start) && today >= state.start && today < state.start + 7;
  }

  function update(state, action, today = day()) {
    if (action.type === "clear") return null;
    if (action.type === "start") {
      if (state) return state;
      return {enabled:true, start:today, days:{}};
    }
    if (!active(state, today)) return state;
    if (action.type === "stop") return {...state, enabled:false};
    const index = today - state.start;
    const row = {...(state.days?.[index] || {segments:0, total:0, hidden:0, pending:0, rating:null})};
    if (action.type === "segment") {
      const {total, hidden, pending} = action;
      if (![total, hidden, pending].every(n => Number.isInteger(n) && n >= 0 && n <= 100000) ||
          !total || hidden > total || pending > total) return state;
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
    return {...state, days:{...state.days, [index]:row}};
  }

  function report(state) {
    const days = Array.from({length:7}, (_,i) => {
      const row = state?.days?.[i] || {};
      const count = n => Number.isSafeInteger(n) && n >= 0 ? n : 0;
      const segments = count(row.segments), total = count(row.total);
      const valid = segments <= total && total <= segments * 100000;
      return {day:i+1,segments:valid ? segments : 0,total:valid ? total : 0,
        hidden:valid && row.hidden <= total ? count(row.hidden) : 0,
        pending:valid && row.pending <= total ? count(row.pending) : 0,
        rating:valid && segments && allowed(ratings,row.rating) ? row.rating : null,watch:watchReport(row)};
    });
    const withWatch = days.some(row => Object.keys(row.watch).length);
    if (!withWatch) for (const row of days) delete row.watch;
    return {format:withWatch ? "spoilerlock-trial-v2" : "spoilerlock-trial-v1",days};
  }
  const api = {day,active,update,report,tasks,outcomes,ratings};
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.SpoilerTrial = api;
})(globalThis);
