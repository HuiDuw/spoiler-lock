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

  // Date-only references are display data. Keep them out of reminders and confirmed releases.
  function calendar(rows, plans, sources, start, count, statuses = {}) {
    const active = rows.filter(row => !statuses[row.key]);
    const first = day(start), end = day(start,count);
    const list = events(active,plans,first,count);
    for (const row of active) {
      if (plans[row.key] || WatchShelf.stats(row).finished) continue;
      const seen = new Set();
      for (const record of sources?.[row.key]?.dates || []) {
        if (!record?.day) continue;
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

  function localTimeZone() {
    try {
      const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
      if (typeof tz === "string" && /^[A-Za-z0-9_+\-/]{1,64}$/.test(tz)) return tz;
    } catch {
      // 忽略受限运行环境的 Intl 异常
    }
    return "";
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
    const tz = localTimeZone();
    const lines = [
      "BEGIN:VCALENDAR",
      "VERSION:2.0",
      "PRODID:-//SpoilerLock//Watch Calendar//ZH",
      "CALSCALE:GREGORIAN",
      "X-WR-CALNAME:SpoilerLock 追番日历",
    ];
    if (tz) lines.push("X-WR-TIMEZONE:" + tz);
    for (const row of Array.isArray(rows) ? rows : []) {
      if (!row || typeof row !== "object") continue;
      const p = plans?.[row.key];
      if (!p || !Array.isArray(p.days) || !p.days.length || typeof p.time !== "string") continue;
      if (statuses?.[row.key]) continue;
      if (shelf?.stats && shelf.stats(row).finished) continue;
      const timeMatch = /^([01]\d|2[0-3]):([0-5]\d)$/.exec(p.time);
      if (!timeMatch) continue;
      const hour = Number(timeMatch[1]);
      const minute = Number(timeMatch[2]);
      const validDays = [...new Set(p.days)].filter(d => Number.isInteger(d) && d >= 0 && d <= 6).sort((a, b) => a - b);
      if (!validDays.length) continue;
      const validDaySet = new Set(validDays);
      let startDay = day(nowDate, 0);
      for (let i = 0; i < 7; i++) {
        const candidate = day(nowDate, i);
        if (validDaySet.has(candidate.getDay())) {
          startDay = candidate;
          break;
        }
      }
      // 使用民用日期与分钟数直接推算结束时刻，避免夏令时切换日出现负时长或偏差
      const totalEndMinutes = hour * 60 + minute + 30;
      const endDay = day(startDay, Math.floor(totalEndMinutes / 1440));
      const endMinOfDay = totalEndMinutes % 1440;
      const endHour = Math.floor(endMinOfDay / 60);
      const endMinute = endMinOfDay % 60;
      const byDay = validDays.map(d => byDayNames[d]).join(",");
      const rawKey = String(row.key || "item");
      const safePrefix = rawKey.replace(/[^A-Za-z0-9_-]/g, "").slice(0, 24) || "item";
      const uid = "spoilerlock-" + safePrefix + "-" + stableHash(rawKey) + "@local";
      lines.push(
        "BEGIN:VEVENT",
        "UID:" + uid,
        "DTSTAMP:" + stamp,
        "DTSTART:" + formatIcsLocal(startDay, hour, minute),
        "DTEND:" + formatIcsLocal(endDay, endHour, endMinute),
        "RRULE:FREQ=WEEKLY;BYDAY=" + byDay,
        "SUMMARY:追番更新：《" + icsEscape(row.title || "") + "》",
        "DESCRIPTION:SpoilerLock 本机追番排期（不含账号或剧情信息）"
      );
      if (p.notify && Number.isInteger(p.lead) && p.lead > 0) {
        lines.push(
          "BEGIN:VALARM",
          "ACTION:DISPLAY",
          "TRIGGER:-PT" + p.lead + "M",
          "DESCRIPTION:即将更新",
          "END:VALARM"
        );
      }
      lines.push("END:VEVENT");
    }
    lines.push("END:VCALENDAR");
    return lines.map(foldIcsLine).join("\r\n") + "\r\n";
  }

  const api = {weekday,dateKey,day,plan,events,calendar,reminders,recent,summary,exportIcs};
  root.WatchPlanner = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(globalThis);
