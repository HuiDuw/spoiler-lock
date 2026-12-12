// Local calendar days, fixed seven-day trial. No titles, text, URLs or stable identifiers.
(function (root) {
  function day(date = new Date()) {
    return Math.floor(Date.UTC(date.getFullYear(), date.getMonth(), date.getDate()) / 86400000);
  }

  function active(state, today = day()) {
    return !!state?.enabled && today >= state.start && today < state.start + 7;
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
    const row = {...(state.days[index] || {segments:0, total:0, hidden:0, pending:0, rating:null})};
    if (action.type === "segment") {
      const {total, hidden, pending} = action;
      if (![total, hidden, pending].every(n => Number.isInteger(n) && n >= 0 && n <= 100000) ||
          !total || hidden > total || pending > total) return state;
      row.segments++;
      row.total += total;
      row.hidden += hidden;
      row.pending += pending;
    } else if (action.type === "rate" && row.segments && ["good","over","miss","slow"].includes(action.value)) {
      row.rating = action.value;
    } else return state;
    return {...state, days:{...state.days, [index]:row}};
  }

  function report(state) {
    return {format:"spoilerlock-trial-v1", days:Array.from({length:7}, (_,i) => {
      const {segments=0, total=0, hidden=0, pending=0, rating=null} = state.days[i] || {};
      return {day:i+1, segments, total, hidden, pending, rating};
    })};
  }
  const api = {day, active, update, report};
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.SpoilerTrial = api;
})(globalThis);
