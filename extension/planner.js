// Local civil dates throughout. Never assume two midnights are 24 hours apart.
(function(root) {
  "use strict";
  const pad = n => String(n).padStart(2,"0");
  const weekday = date => "周" + "日一二三四五六"[date.getDay()];
  const dateKey = date => [date.getFullYear(),pad(date.getMonth()+1),pad(date.getDate())].join("-");
  const day = (date, offset = 0) => new Date(date.getFullYear(), date.getMonth(), date.getDate()+offset);
  const validDay = s => typeof s === "string" && /^(?:19|20)\d\d-\d\d-\d\d$/.test(s) &&
    Number.isFinite(Date.parse(s)) && new Date(s).toISOString().slice(0,10) === s;
  const validTime = s => typeof s === "string" && /^(?:[01]\d|2[0-3]):[0-5]\d$/.test(s);
  const plain = v => v !== null && typeof v === "object" && !Array.isArray(v);
  const maxExceptions = 100;
  const isOnce = p => Boolean(p?.start && p.start === p.end);
  const weeklyOn = (p,key) => (!p.start || key >= p.start) && (!p.end || key <= p.end) &&
    p.days.includes(new Date(key).getUTCDay());

  // Dates bound the original weekly series. A moved finale can fall after the regular end.
  // Each key is the original date. null cancels it, {day,time} replaces it once.
  function schedule(input) {
    const {days,time,start,end,exceptions} = input || {};
    if (!Array.isArray(days) || !days.length || days.length > 7 || new Set(days).size !== days.length ||
        !days.every(d => Number.isInteger(d) && d >= 0 && d <= 6) || !validTime(time))
      throw Error("请选择每周更新日并填写有效时间。");
    const p = {days:[...days],time};
    for (const [field,value] of [["start",start],["end",end]]) {
      if (value === undefined || value === "") continue;
      if (!validDay(value)) throw Error("请填写有效的排期日期。");
      p[field] = value;
    }
    if (start && end) {
      if (start > end) throw Error("结束日期不能早于开始日期。");
      const first = new Date(start).getUTCDay();
      const span = (Date.parse(end)-Date.parse(start))/86400000;
      if (!days.some(d => (d-first+7)%7 <= span)) throw Error("日期范围内没有选中的更新日。");
    }
    if (exceptions === undefined) return p;
    if (!plain(exceptions)) throw Error("单次调整格式无效。");
    const dates = Object.keys(exceptions);
    if (dates.length > maxExceptions) throw Error("每部作品最多保留 "+maxExceptions+" 次调整，请清理旧记录。");
    const changes = {}, occupied = new Set();
    for (const key of dates.sort()) {
      if (!validDay(key) || !weeklyOn(p,key)) throw Error("单次调整与每周排期不符，请先移除不适用的调整。");
      const shift = exceptions[key];
      if (shift === null) {
        changes[key] = null;
        continue;
      }
      if (!plain(shift) || Object.keys(shift).length !== 2 || !Object.hasOwn(shift,"day") ||
          !Object.hasOwn(shift,"time") || !validDay(shift.day) || !validTime(shift.time))
        throw Error("请检查改期后的日期和时间。");
      if (shift.day === key && shift.time === time) continue;
      if (occupied.has(shift.day)) throw Error("这部作品在 "+shift.day+" 已有改期。");
      occupied.add(shift.day);
      changes[key] = {day:shift.day,time:shift.time};
    }
    for (const key of occupied) {
      if (weeklyOn(p,key) && !Object.hasOwn(changes,key))
        throw Error("这部作品在 "+key+" 已有排期，请换一天或先调整当天的排期。");
    }
    if (Object.keys(changes).length) p.exceptions = changes;
    return p;
  }

  function plan(input, now, previous) {
    const p = schedule(input);
    const {notify,lead} = input;
    if (typeof notify !== "boolean" || ![0,10,30].includes(lead)) throw Error("请检查提醒设置。");
    const sent = previous?.time === p.time && Number.isFinite(previous.sent) ? previous.sent : 0;
    return {...p,notify,lead,since:now,sent};
  }
  function readable(input) {
    if (!input) return null;
    try { return schedule(input); }
    catch { return null; } // Never expand a damaged bounded plan into an unbounded one.
  }
  function slot(key,time,originalDay = key) {
    if (!validDay(key) || !validTime(time)) return null;
    const date = new Date(key+"T"+time);
    // Skip a nonexistent local clock during a DST jump instead of silently changing its time.
    if (dateKey(date) !== key || pad(date.getHours())+":"+pad(date.getMinutes()) !== time) return null;
    return {date,at:+date,time,originalDay};
  }
  // With no upper bound only the first remaining slot for each weekday is needed.
  // Jump directly to the first eligible week, including for distant future premieres.
  function regularSlots(p,from,before = Infinity) {
    const first = p.start && dateKey(new Date(from)) < p.start ? new Date(p.start+"T12:00") : new Date(from);
    const list = [];
    for (const d of p.days) {
      for (let date = day(first,(d-first.getDay()+7)%7); +date < before; date = day(date,7)) {
        const key = dateKey(date);
        if (key > (p.end || "2099-12-31")) break;
        if (Object.hasOwn(p.exceptions || {},key)) continue;
        const event = slot(key,p.time);
        if (!event || event.at < from || event.at >= before) continue;
        list.push(event);
        if (before === Infinity) break;
      }
    }
    return list;
  }
  function movedSlots(p,from,before = Infinity) {
    const list = [];
    for (const [key,shift] of Object.entries(p.exceptions || {})) {
      if (!shift) continue;
      const event = slot(shift.day,shift.time,key);
      if (event && event.at >= from && event.at < before) list.push({...event,changed:true});
    }
    return list;
  }
  const chronological = (a,b) => a.at-b.at || String(a.row.title || "").localeCompare(b.row.title || "","zh");
  function instances(row,plan,p,from,before) {
    const lead = [0,10,30].includes(plan.lead) ? plan.lead : 0;
    return [...regularSlots(p,from,before),...movedSlots(p,from,before)]
      .map(e => ({...e,row,plan,due:e.at-lead*60000})).sort(chronological);
  }
  function events(rows, plans, start, count) {
    if (!Number.isInteger(count) || count <= 0) return [];
    const from = +day(start), before = +day(start,count);
    const list = [];
    for (const row of rows) {
      const plan = plans?.[row?.key], p = readable(plan);
      if (p && !WatchShelf.stats(row).finished) list.push(...instances(row,plan,p,from,before));
    }
    return list.sort(chronological);
  }
  function upcoming(rows,plans,now = new Date(),statuses = {}) {
    const list = [];
    for (const row of rows) {
      const plan = plans?.[row?.key], p = readable(plan);
      if (!p || statuses?.[row.key] || WatchShelf.stats(row).finished) continue;
      const first = instances(row,plan,p,+now)[0];
      if (first) list.push(first);
    }
    return list.sort(chronological);
  }
  function nextPlan(rows,plans,now = new Date(),statuses = {}) {
    const event = upcoming(rows,plans,now,statuses)[0];
    if (!event) return null;
    const date = dateKey(event.date), today = dateKey(now);
    const when = date === today ? "今天" : (date.slice(0,4) === today.slice(0,4) ?
      date.slice(5).replace("-","/") : date)+" "+weekday(event.date);
    return {key:event.row.key,title:event.row.title,href:"#calendar/"+date,
      changed:!!event.changed,when:when+" "+event.time,at:event.at};
  }

  // Date-only references are display data. Keep them out of reminders and confirmed releases.
  function calendar(rows, plans, sources, start, count, statuses = {}) {
    const active = rows.filter(row => !statuses[row.key]);
    const first = day(start), end = day(start,count);
    const list = events(active,plans,first,count);
    for (const row of active) {
      if (plans?.[row.key] || WatchShelf.stats(row).finished) continue;
      const seen = new Set();
      const dates = sources?.[row.key]?.dates;
      if (!Array.isArray(dates)) continue;
      for (const record of dates) {
        if (!validDay(record?.day)) continue;
        const date = new Date(record.day+"T12:00");
        const id = `${record.day}/${record.ep}/${record.sort}`;
        if (date >= first && date < end && !seen.has(id)) {
          list.push({row,record,date,at:day(date).getTime()});
          seen.add(id);
        }
      }
    }
    return list.sort((a,b) => a.at-b.at);
  }

  function noticePrefs(input) {
    if (input === null || input === undefined)
      return {hideTitles:false,quiet:false,start:"23:00",end:"07:00",since:0};
    const {hideTitles,quiet,start,end,since} = input;
    if (!plain(input) || typeof hideTitles !== "boolean" || typeof quiet !== "boolean" ||
        !validTime(start) || !validTime(end) || start === end || !Number.isSafeInteger(since) || since < 0)
      throw Error("请核对提醒设置，免打扰的开始和结束时间要不同。");
    return {hideTitles,quiet,start,end,since};
  }
  const hhmm = date => pad(date.getHours())+":"+pad(date.getMinutes());
  function insideQuiet(t,{start,end}) {
    return start < end ? t >= start && t < end : t >= start || t < end;
  }
  // The quiet period covers notification time, including an advance reminder.
  // A release at 00:10 may belong to a different day than its 23:40 reminder.
  function notifyAt(at,prefs) {
    if (!prefs?.quiet) return at;
    const date = new Date(at), time = hhmm(date);
    if (!insideQuiet(time,prefs)) return at;
    const end = day(date,time >= prefs.start && prefs.start > prefs.end ? 1 : 0);
    end.setHours(...prefs.end.split(":").map(Number),0,0);
    if (+end > at && hhmm(end) === prefs.end) return +end;
    // A missing end minute (spring clock jump), or a second copy of the
    // current hour, must land on the first available non-quiet minute.
    let next = at-at%60000+60000;
    for (let i=0; i<27*60; i++,next+=60000)
      if (!insideQuiet(hhmm(new Date(next)),prefs)) return next;
    return Infinity;
  }
  function reminders(rows, plans, now, prefs) {
    const due = [];
    let next = Infinity;
    const oldest = now-3600000;
    // Include the quiet period that was in effect an hour ago. This also
    // handles overnight windows that straddle a daylight saving change.
    const floor = prefs?.quiet ? +day(new Date(oldest),-1) : oldest;
    const wake = notifyAt(now,prefs);
    for (const row of rows) {
      const plan = plans?.[row?.key];
      if (plan?.notify !== true || ![0,10,30].includes(plan.lead) || !Number.isFinite(plan.since) ||
          !Number.isFinite(plan.sent) || WatchShelf.stats(row).finished) continue;
      const p = readable(plan);
      if (!p) continue;
      // At most one hour of catch-up. Look past cancellations even when they span many weeks.
      let from = Math.max(Math.max(floor,plan.since,prefs?.since || 0)+plan.lead*60000,plan.sent+1);
      for (;;) {
        const event = instances(row,plan,p,from)[0];
        if (!event) break;
        const delivery = notifyAt(event.due,prefs);
        if (delivery > now) { next = Math.min(next,delivery); break; }
        if (delivery >= oldest && wake === now) due.push({...event,delivery});
        else if (delivery >= oldest && wake <= delivery+3600000) next = Math.min(next,wake);
        from = event.at+1;
      }
    }
    return {due:due.sort(chronological),next};
  }

  function recent(activity, today, removed) {
    const first = dateKey(day(today,-29)), last = dateKey(today);
    const kept = {};
    for (const [key,values] of Object.entries(activity || {})) {
      if (key < first || key > last || !values || typeof values !== "object") continue;
      const copy = {...values};
      if (removed) delete copy[removed];
      if (Object.keys(copy).length) kept[key] = copy;
    }
    return kept;
  }
  function summary(rows, activity, today, count) {
    const daily = [], totals = new Map();
    const safeRows = Array.isArray(rows) ? rows : [];
    const safeCount = Number.isInteger(count) && count > 0 ? count : 7;
    let total = 0;
    for (let i = 1-safeCount; i <= 0; i++) {
      const date = day(today,i), values = activity?.[dateKey(date)];
      let ms = 0;
      for (const row of safeRows) {
        if (!row) continue;
        const time = values?.[row.key];
        if (typeof time !== "number" || !Number.isFinite(time) || time <= 0) continue;
        ms += time;
        totals.set(row,(totals.get(row) || 0)+time);
      }
      daily.push({date,ms});
      total += ms;
    }
    return {daily,total,active:daily.filter(d => d.ms).length,ranking:[...totals].sort((a,b) => b[1]-a[1])};
  }
  const icsEscape = text => String(text ?? "")
    .replace(/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/g, "")
    .replace(/\\/g, "\\\\")
    .replace(/\r\n|\r|\n/g, "\\n")
    .replace(/;/g, "\\;")
    .replace(/,/g, "\\,");

  // RFC 5545 §3.1：单行超过 75 UTF-8 字节时按完整字符边界折行，避免截断多字节汉字或 Emoji 代理对
  function foldIcsLine(line) {
    const encoder = typeof TextEncoder !== "undefined" ? new TextEncoder() : null;
    const byteLen = ch => {
      if (encoder) return encoder.encode(ch).length;
      const cp = ch.codePointAt(0);
      if (cp <= 0x7f) return 1;
      if (cp <= 0x7ff) return 2;
      if (cp <= 0xffff) return 3;
      return 4;
    };
    const chars = Array.from(String(line || ""));
    const chunks = [];
    let current = "";
    let used = 0;
    let limit = 75;
    for (const ch of chars) {
      const w = byteLen(ch);
      if (current && used + w > limit) {
        chunks.push(current);
        current = ch;
        used = w;
        // 续行前导有一个空格（占 1 字节），剩余可用宽度为 74 字节
        limit = 74;
      } else {
        current += ch;
        used += w;
      }
    }
    if (current) chunks.push(current);
    return chunks.join("\r\n ");
  }

  function formatIcsLocal(date, hour, minute) {
    return dateKey(date).replaceAll("-", "") + "T" + pad(hour) + pad(minute) + "00";
  }

  function formatIcsUtc(date) {
    return date.getUTCFullYear() + pad(date.getUTCMonth() + 1) + pad(date.getUTCDate()) + "T" +
      pad(date.getUTCHours()) + pad(date.getUTCMinutes()) + pad(date.getUTCSeconds()) + "Z";
  }

  function stableHash(text) {
    const bytes = typeof TextEncoder !== "undefined"
      ? new TextEncoder().encode(String(text || ""))
      : Array.from(String(text || ""), c => c.codePointAt(0));
    let h1 = 0x811c9dc5;
    let h2 = 0x9e3779b1;
    for (const b of bytes) {
      h1 = Math.imul(h1 ^ b, 0x01000193) >>> 0;
      h2 = Math.imul(h2 ^ (b + 17), 0x85ebca6b) >>> 0;
    }
    return h1.toString(16).padStart(8, "0") + h2.toString(16).padStart(8, "0");
  }

  /**
   * 导出符合 RFC 5545 的标准 iCalendar (.ics) 追番周更排期，自动跳过已完结及搁置/弃番作品。
   */
  function exportIcs(rows, plans, statuses = {}, now = new Date()) {
    const shelf = root.WatchShelf || (typeof require === "function" ? require("./shelf") : null);
    const byDayNames = ["SU", "MO", "TU", "WE", "TH", "FR", "SA"];
    const nowDate = now instanceof Date && Number.isFinite(now.getTime()) ? now : (() => {
      const parsed = new Date(now);
      return Number.isFinite(parsed.getTime()) ? parsed : new Date();
    })();
    const stamp = formatIcsUtc(nowDate);
    // DTSTART, UNTIL and EXDATE all use floating wall time. A calendar-wide
    // X-WR-TIMEZONE can make importers convert DTSTART but leave UNTIL unconverted.
    const lines = [
      "BEGIN:VCALENDAR",
      "VERSION:2.0",
      "PRODID:-//SpoilerLock//Watch Calendar//ZH",
      "CALSCALE:GREGORIAN",
      "X-WR-CALNAME:SpoilerLock 追番日历",
    ];
    for (const row of Array.isArray(rows) ? rows : []) {
      if (!row || typeof row !== "object") continue;
      const p = plans?.[row.key];
      if (!p || !Array.isArray(p.days) || !p.days.length || typeof p.time !== "string") continue;
      if (statuses?.[row.key]) continue;
      if (shelf?.stats && shelf.stats(row).finished) continue;
      const validDays = [...new Set(p.days)].filter(d => Number.isInteger(d) && d >= 0 && d <= 6).sort((a, b) => a - b);
      const rule = readable({...p,days:validDays});
      if (!rule) continue;
      const rawKey = String(row.key || "item");
      const safePrefix = rawKey.replace(/[^A-Za-z0-9_-]/g, "").slice(0, 24) || "item";
      const uid = "spoilerlock-" + safePrefix + "-" + stableHash(rawKey);
      function writeEvent(event,series) {
        const date = event.date, hour = date.getHours(), minute = date.getMinutes();
        const end = hour*60+minute+30;
        lines.push(
          "BEGIN:VEVENT",
          "UID:" + uid + (series ? "" : "-"+event.originalDay) + "@local",
          "DTSTAMP:" + stamp,
          "DTSTART:" + formatIcsLocal(date,hour,minute),
          "DTEND:" + formatIcsLocal(day(date,Math.floor(end/1440)),Math.floor(end/60)%24,end%60)
        );
        if (series && !isOnce(rule)) {
          const byDay = validDays.map(d => byDayNames[d]).join(",");
          const until = rule.end ? ";UNTIL="+rule.end.replaceAll("-","")+"T235959" : "";
          lines.push("RRULE:FREQ=WEEKLY;BYDAY="+byDay+until);
          for (const key of Object.keys(rule.exceptions || {})) {
            if (key >= dateKey(date)) lines.push("EXDATE:"+key.replaceAll("-","")+"T"+rule.time.replace(":","")+"00");
          }
        }
        lines.push("SUMMARY:追番更新：《"+icsEscape(row.title || "")+"》",
          "DESCRIPTION:SpoilerLock 本机追番排期（不含账号或剧情信息）");
        if (p.notify === true && [0,10,30].includes(p.lead)) {
          lines.push("BEGIN:VALARM","ACTION:DISPLAY",p.lead ? "TRIGGER:-PT"+p.lead+"M" : "TRIGGER:PT0S",
            "DESCRIPTION:即将更新","END:VALARM");
        }
        lines.push("END:VEVENT");
      }
      const first = regularSlots(rule,+nowDate).sort((a,b) => a.at-b.at)[0];
      if (first) writeEvent(first,true);
      // Independent events also cover shifts from a past week or beyond the series end.
      for (const event of movedSlots(rule,+nowDate)) writeEvent(event,false);
    }
    lines.push("END:VCALENDAR");
    return lines.map(foldIcsLine).join("\r\n") + "\r\n";
  }

  const api = {weekday,dateKey,day,validDay,slot,isOnce,schedule,plan,events,upcoming,nextPlan,calendar,noticePrefs,notifyAt,reminders,recent,summary,exportIcs};
  root.WatchPlanner = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(globalThis);
