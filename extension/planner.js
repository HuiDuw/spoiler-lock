// Local civil dates throughout. Never assume two midnights are 24 hours apart.
(function(root) {
  "use strict";
  const pad = n => String(n).padStart(2,"0");
  const weekday = date => "周" + "日一二三四五六"[date.getDay()];
  const dateKey = date => [date.getFullYear(),pad(date.getMonth()+1),pad(date.getDate())].join("-");
  const day = (date, offset = 0) => new Date(date.getFullYear(), date.getMonth(), date.getDate()+offset);
  function plan(input, now, previous) {
    const {days,time,notify,lead} = input;
    if (!Array.isArray(days) || !days.length || days.length > 7 || new Set(days).size !== days.length ||
        !days.every(d => Number.isInteger(d) && d >= 0 && d <= 6) ||
        typeof time !== "string" || !/^([01]\d|2[0-3]):[0-5]\d$/.test(time) ||
        typeof notify !== "boolean" || ![0,10,30].includes(lead)) throw Error("请检查星期、时间和提醒设置");
    return {days,time,notify,lead,since:now,sent:previous?.time === time ? previous.sent || 0 : 0};
  }

  function events(rows, plans, start, count) {
    const list = [];
    for (const row of rows) {
      const p = plans[row.key];
      if (!p || WatchShelf.stats(row).finished) continue;
      const [hour,minute] = p.time.split(":").map(Number);
      for (let i = 0; i < count; i++) {
        const date = day(start,i);
        if (!p.days.includes(date.getDay())) continue;
        const at = date.setHours(hour,minute);
        list.push({row,plan:p,date,at,due:at-p.lead*60000});
      }
    }
    return list.sort((a,b) => a.at-b.at || a.row.title.localeCompare(b.row.title,"zh"));
  }

  function reminders(rows, plans, now) {
    const due = [];
    let next = Infinity;
    // Yesterday covers a late wake-up, day +8 covers a lead crossing midnight.
    for (const event of events(rows,plans,day(new Date(now),-1),10)) {
      const p = event.plan;
      if (!p.notify || event.at <= p.sent || event.due < p.since) continue;
      if (event.due > now) next = Math.min(next,event.due);
      else if (now-event.due <= 3600000) due.push(event);
    }
    return {due,next};
  }

  function recent(activity, today, removed) {
    const first = dateKey(day(today,-29)), last = dateKey(today);
    const kept = {};
    for (const [key,values] of Object.entries(activity)) {
      if (key < first || key > last) continue;
      const copy = {...values};
      if (removed) delete copy[removed];
      if (Object.keys(copy).length) kept[key] = copy;
    }
    return kept;
  }
  function summary(rows, activity, today, count) {
    const daily = [], totals = new Map();
    let total = 0;
    for (let i = 1-count; i <= 0; i++) {
      const date = day(today,i), values = activity[dateKey(date)];
      let ms = 0;
      for (const row of rows) {
        const time = values?.[row.key];
        if (!time) continue;
        ms += time;
        totals.set(row,(totals.get(row) || 0)+time);
      }
      daily.push({date,ms});
      total += ms;
    }
    return {daily,total,active:daily.filter(d => d.ms).length,ranking:[...totals].sort((a,b) => b[1]-a[1])};
  }
  root.WatchPlanner = {weekday,dateKey,day,plan,events,reminders,recent,summary};
})(globalThis);
