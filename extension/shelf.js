// Local watch list. A remembered position is never an episode unlock.
(function(root) {
  "use strict";
  const format = "spoilerlock-watchlist-v1";
  const extendedFormat = "spoilerlock-watchlist-v2";
  const bundleFormat = "spoilerlock-watchlist-v3";
  const maxEpisode = 9999;
  const maxBytes = 2_000_000;
  const maxBundleBytes = 4_000_000;
  const modes = ["", "protect", "balanced", "off"];
  const validStatuses = new Set(["hold", "dropped"]);
  const check = (ok, message = "追番记录格式无效") => { if (!ok) throw Error(message); };
  const integer = (n, min, max) => Number.isInteger(n) && n >= min && n <= max;
  const validName = s => typeof s === "string" && s.trim() === s && s.length > 0 &&
    s.length <= 120 && !/[\p{Cc}\p{Cf}]/u.test(s);
  const plainObject = v => Boolean(v) && typeof v === "object" && !Array.isArray(v);
  const allowedKeys = (obj, allow, message = "追番记录格式无效") => {
    check(plainObject(obj), message);
    for (const k of Object.keys(obj)) check(allow.has(k), message);
  };
  const catalogHelper = () => {
    if (root.AnimeCatalog) return root.AnimeCatalog;
    if (typeof require === "function") {
      require("./catalog");
      return root.AnimeCatalog;
    }
    return null;
  };
  const plannerHelper = () => {
    if (root.WatchPlanner) return root.WatchPlanner;
    if (typeof require === "function") {
      require("./planner");
      return root.WatchPlanner;
    }
    return null;
  };
  function pathFor(url) {
    const {origin, pathname, searchParams} = new URL(url);
    if (origin !== "https://www.bilibili.com") return null;
    const path = pathname.replace(/\/$/, "");
    if (/^\/bangumi\/play\/(?:ep|ss)[0-9]{1,16}$/.test(path)) return path;
    if (!/^\/video\/(?:BV[a-zA-Z0-9]{1,32}|av[0-9]{1,16})$/.test(path)) return null;
    const part = searchParams.get("p");
    if (part && !/^[1-9]\d{0,4}$/.test(part)) return null;
    return path + (part && part !== "1" ? "?p=" + part : "");
  }
  const validPath = path => typeof path === "string" && path.length < 90 &&
    path.startsWith("/") && pathFor("https://www.bilibili.com" + path) === path;
  function identify(title, pack, number, url, rows = []) {
    const path = pathFor(url);
    if (!path || !integer(number,1,maxEpisode)) return null;
    const plain = title.normalize("NFKC").replace(/[\u200b-\u200f\ufeff]/gu,"")
      .replace(/[_-]\s*(?:哔哩哔哩|bilibili).*$/iu,"").trim();
    // Retain season labels. Drop episode subtitles, watch parameters and fragments.
    const name = pack?.title || plain
      .replace(/(?:第\s*[零〇一二两三四五六七八九十0-9 ]+\s*[话話集]|\bep(?:isode)?[. ]*\d+|(?<=s\d{1,3})\s*e\d+).*$/iu,"")
      .replace(/[\s_·:：\-【(\[]+$/u,"").trim();
    if (!validName(name) || (pack && number > pack.total_episodes)) return null;
    const titleKey = "title:" + name.toLowerCase().replace(/\s+/gu,"");
    let key = pack ? "pack:" + pack.pack_id : titleKey;
    const season = /^\/bangumi\/play\/ss([1-9]\d{0,15})$/.exec(path);
    if (!pack && season) {
      const legacy = rows.find(row => row.key === titleKey && row.episodes.some(ep => ep.path === path));
      key = legacy?.key || "ss:" + season[1];
    }
    if (path.startsWith("/bangumi/play/ep")) {
      // Prefer a previously confirmed episode URL; never infer a season from the ep ID.
      const exact = rows.filter(row => row.episodes.some(ep => ep.path === path && ep.number === number));
      if (exact.length > 1) return null;
      if (exact.length) key = exact[0].key;
    }
    return {key, title:name, total:pack?.total_episodes || 0, number, path};
  }

  const pending = row => /^bgm:[1-9]\d{0,8}$/.test(row.key);
  function episode(row, number = row.latest) {
    return row.episodes.find(e => e.number === number);
  }
  function stats(row) {
    const highest = Math.max(0,...row.episodes.map(e => e.number));
    const completed = row.episodes.filter(e => e.done).length;
    return {highest, completed, finished:row.total > 0 && row.total === completed};
  }
  // The recording switch is independent of the five viewing states.
  function statusOf(row, statuses = {}, progress = stats(row)) {
    const status = statuses?.[row.key];
    if (validStatuses.has(status)) return status;
    if (pending(row)) return "pending";
    return progress.finished ? "done" : "watching";
  }

  // The dossier and assistant share this cursor. Never infer it from recommendations, confirmed
  // releases, imported annotations or a union of records with potentially different numbering.
  function dossierCursor(pack, state, entries = []) {
    const {watchList,watchSources,watchUpdates,watchStatuses} = state;
    if (!Array.isArray(watchList) || !pack?.pack_id) return null;
    const packKey = "pack:" + pack.pack_id;
    const norm = value => typeof value === "string" ? value.normalize("NFKC").toLowerCase().replace(/\s+/gu,"") : "";
    const title = norm(pack.title);
    let candidates = watchList.filter(row => row?.key === packKey);
    if (!candidates.length) {
      // The viewer may have installed this pack after starting the series. Require a
      // unique canonical title and matching season length. An edited label alone is insufficient.
      const matches = entries.filter(p => [p.title,...(p.aliases || [])].some(name => norm(name) === title));
      if (!title || matches.length !== 1 || matches[0].id !== pack.pack_id ||
          matches[0].episodes !== pack.total_episodes || norm(matches[0].title) !== title) return null;
      candidates = watchList.filter(row => {
        if (norm(row?.title) !== title) return false;
        const source = watchSources?.[row.key];
        if (source && (norm(source.title) !== title || (source.eps && source.eps !== pack.total_episodes))) return false;
        return row.key === "title:" + title || (source && /^ss:/.test(row.key));
      });
    }
    if (candidates.length !== 1) return null;
    const row = candidates[0];
    if (row.total !== pack.total_episodes || watchStatuses?.[row.key]) return null;
    try { validate([row]); } catch { return null; }
    const skipped = watchUpdates?.[row.key]?.skipped ?? [];
    if (!Array.isArray(skipped)) return null;
    const skip = new Set(skipped);
    const byNumber = new Map(row.episodes.map(ep => [ep.number,ep]));
    const {highest} = stats(row);
    let completed = 0;
    for (let n = 1; n <= row.total; n++) {
      const ep = byNumber.get(n);
      if (!ep || skip.has(n)) break;
      // Completion is sticky across rewatches. Respect a move back to an earlier point.
      if (!ep.done || (n === row.latest && (n < highest || ep.at < ep.peak)))
        return {key:row.key,point:{episode:n,ms:ep.at * 1000}};
      completed = n;
    }
    return {key:row.key,point:completed ? {episode:completed,ms:null} : null};
  }
  function dossierProgress(pack, state, entries = []) {
    return dossierCursor(pack,state,entries)?.point ?? null;
  }
  function clock(sec) {
    return Math.floor(sec / 60) + ":" + String(sec % 60).padStart(2,"0");
  }
  function link(ep, restart = false) {
    check(validPath(ep.path) && integer(ep.at,0,604800));
    const url = new URL(ep.path, "https://www.bilibili.com");
    url.searchParams.set("t", restart ? "0" : String(ep.at));
    return url.href;
  }
  function validate(rows) {
    check(Array.isArray(rows) && rows.length <= 100, "最多可追 100 部作品");
    check(new TextEncoder().encode(JSON.stringify(rows)).length <= maxBytes, "记录过大，请先导出并整理");
    const keys = new Set();
    for (const row of rows) {
      check(row && Object.keys(row).length === 7 && validName(row.title) &&
        typeof row.key === "string" && /^(?:bgm:[1-9]\d{0,8}|ss:[1-9]\d{0,15}|pack:[a-zA-Z0-9_-]{1,64}|title:[^\s\p{Cc}\p{Cf}]{1,120})$/u.test(row.key) &&
        !keys.has(row.key) && integer(row.total,0,maxEpisode) && modes.includes(row.policy) &&
        typeof row.active === "boolean" && Array.isArray(row.episodes) &&
        row.episodes.length <= maxEpisode);
      if (pending(row)) check(!row.active && row.latest === 0 && !row.episodes.length && !row.policy);
      else check(row.episodes.length >= 1);
      keys.add(row.key);
      const numbers = new Set();
      for (const ep of row.episodes) {
        check(ep && Object.keys(ep).length === 5 && integer(ep.number,1,row.total || maxEpisode) &&
          !numbers.has(ep.number) && validPath(ep.path) && integer(ep.at,0,604800) &&
          integer(ep.peak,ep.at,604800) && typeof ep.done === "boolean");
        numbers.add(ep.number);
      }
      if (!pending(row)) check(numbers.has(row.latest));
    }
    return rows;
  }
  function backup(rows) {
    const extended = rows.some(row => pending(row) || row.key.startsWith("ss:") || row.total > 999 || stats(row).highest > 999);
    return {format:extended ? extendedFormat : format,rows};
  }
  function parse(text) {
    const data = JSON.parse(text);
    check([format,extendedFormat].includes(data?.format) && Object.keys(data).length === 2, "请选择追番中心导出的 JSON");
    return validate(data.rows).map(row => ({...row, active:false}));
  }
  const bundleKeys = new Set(["format", "rows", "plans", "sources", "updates", "activity", "statuses", "keywords", "notes"]);
  const noteAllowedKeys = new Set(["score", "note", "updatedAt", "reference"]);
  const referenceKeys = new Set(["status","episode","total"]);
  const referenceLabels = {watching:"在看",pending:"待看",done:"已看完",hold:"搁置",dropped:"弃番"};
  const planAllowedKeys = new Set(["days", "time", "notify", "lead", "since", "sent"]);
  const updateAllowedKeys = new Set(["confirmed", "skipped", "added", "baseline"]);
  const baselineAllowedKeys = new Set(["day", "ep", "sort", "eid"]);
  const validDayKey = s => {
    if (typeof s !== "string" || !/^(19\d\d|20\d\d)-\d\d-\d\d$/.test(s)) return false;
    const d = new Date(s + "T00:00:00Z");
    return Number.isFinite(+d) && d.toISOString().slice(0, 10) === s;
  };
  function cleanNumbers(raw, max) {
    if (raw === undefined) return [];
    check(Array.isArray(raw) && raw.length <= maxEpisode);
    const out = [];
    const seen = new Set();
    for (const n of raw) {
      check(integer(n, 1, max) && !seen.has(n));
      seen.add(n);
      out.push(n);
    }
    return out.sort((a, b) => a - b);
  }
  function cleanBaseline(raw) {
    if (raw === undefined) return [];
    check(Array.isArray(raw) && raw.length <= 100);
    return raw.map(v => {
      allowedKeys(v, baselineAllowedKeys);
      check(validDayKey(v.day) && !v.day.startsWith("2099"));
      const ep = integer(v.ep, 0, maxEpisode) ? v.ep : 0;
      const sort = integer(v.sort, 0, maxEpisode) ? v.sort : 0;
      check(ep > 0 || sort > 0);
      const eid = v.eid === undefined ? 0 : (integer(v.eid, 0, 1e9 - 1) ? v.eid : -1);
      check(eid >= 0);
      return {day: v.day, ep, sort, eid};
    });
  }
  // A foreign list may use a different episode order. Preserve its claim only as a private annotation.
  function cleanReference(raw) {
    if (raw == null) return null;
    allowedKeys(raw,referenceKeys);
    const {status,episode,total} = raw;
    check(typeof status === "string" && (!status || Object.hasOwn(referenceLabels,status)));
    check(integer(episode,0,maxEpisode) && integer(total,0,maxEpisode));
    return episode || status ? {status,episode,total} : null;
  }
  function referenceText(ref) {
    return ["导入参考",referenceLabels[ref.status],
      ref.episode && (ref.episode+(ref.total ? "/"+ref.total : "")+" 集")].filter(Boolean).join(" · ");
  }
  function cleanNote(raw) {
    if (raw === undefined || raw === null) return null;
    allowedKeys(raw, noteAllowedKeys, "追番记录格式无效");
    const score = raw.score === undefined ? 0 : raw.score;
    check(integer(score, 0, 10), "追番记录格式无效");
    const note = raw.note === undefined ? "" : String(raw.note).replace(/[\p{Cc}\p{Cf}]/gu, " ").trim();
    check(typeof (raw.note ?? "") === "string" && note.length <= 200, "追番记录格式无效");
    const updatedAt = raw.updatedAt === undefined ? 0 : raw.updatedAt;
    check(integer(updatedAt, 0, 1e14), "追番记录格式无效");
    const reference = cleanReference(raw.reference);
    if (!score && !note && !reference) return null;
    return reference ? {score,note,updatedAt,reference} : {score,note,updatedAt};
  }
  function cleanNotes(raw, allowWorkKeys = null) {
    if (raw === undefined || raw === null) return {};
    check(plainObject(raw), "追番记录格式无效");
    const out = {};
    for (const [k, v] of Object.entries(raw)) {
      if (allowWorkKeys && !allowWorkKeys.has(k)) continue;
      const cleaned = cleanNote(v);
      if (cleaned) out[k] = cleaned;
    }
    return out;
  }
  function cleanKeywords(raw, allowWorkKeys = null) {
    if (raw === undefined || raw === null) return {global: [], works: {}};
    check(plainObject(raw), "追番记录格式无效");
    allowedKeys(raw, new Set(["global", "works"]), "追番记录格式无效");
    const normList = arr => {
      if (arr === undefined) return [];
      check(Array.isArray(arr) && arr.length <= 80, "追番记录格式无效");
      const out = [], seen = new Set();
      for (const s of arr) {
        check(typeof s === "string", "追番记录格式无效");
        const clean = s.normalize("NFKC").replace(/[\u200b-\u200f\ufeff]/gu, "").replace(/\s+/gu, " ").trim();
        check(clean.length >= 1 && clean.length <= 40 && !/[\p{Cc}\p{Cf}]/u.test(clean), "追番记录格式无效");
        const k = clean.toLowerCase();
        if (!seen.has(k)) { seen.add(k); out.push(clean); }
      }
      return out;
    };
    const global = normList(raw.global);
    const works = {};
    if (raw.works !== undefined) {
      check(plainObject(raw.works), "追番记录格式无效");
      for (const [k, list] of Object.entries(raw.works)) {
        if (allowWorkKeys && !allowWorkKeys.has(k)) continue;
        const cleaned = normList(list);
        if (cleaned.length) works[k] = cleaned;
      }
    }
    return {global, works};
  }
  function backupBundle(state) {
    const rows = validate(state?.rows || []);
    const keys = new Set(rows.map(r => r.key));
    const catalog = catalogHelper();
    const cleanPlans = {};
    for (const [k, p] of Object.entries(state?.plans || {})) {
      if (!keys.has(k) || !plainObject(p)) continue;
      if (!Array.isArray(p.days) || !p.days.length || p.days.length > 7 ||
          new Set(p.days).size !== p.days.length || !p.days.every(d => integer(d, 0, 6)) ||
          typeof p.time !== "string" || !/^([01]\d|2[0-3]):[0-5]\d$/.test(p.time) ||
          ![0, 10, 30].includes(p.lead)) continue;
      cleanPlans[k] = {days: [...p.days], time: p.time, notify: false, lead: p.lead};
    }
    const cleanSources = {};
    for (const [k, s] of Object.entries(state?.sources || {})) {
      if (!keys.has(k) || !plainObject(s) || !catalog?.source) continue;
      try {
        cleanSources[k] = catalog.source(s);
      } catch {
        // Skip invalid local source entries during export.
      }
    }
    const cleanUpdates = {};
    for (const [k, u] of Object.entries(state?.updates || {})) {
      if (!keys.has(k) || !plainObject(u)) continue;
      const entry = {};
      if (Array.isArray(u.confirmed) && u.confirmed.length) entry.confirmed = [...u.confirmed];
      if (Array.isArray(u.skipped) && u.skipped.length) entry.skipped = [...u.skipped];
      if (Array.isArray(u.added) && u.added.length) entry.added = [...u.added];
      if (Array.isArray(u.baseline) && u.baseline.length) entry.baseline = u.baseline.map(v => ({
        day: v.day, ep: v.ep || 0, sort: v.sort || 0, eid: v.eid || 0
      }));
      if (Object.keys(entry).length) cleanUpdates[k] = entry;
    }
    const cleanActivity = {};
    for (const [dateKey, values] of Object.entries(state?.activity || {})) {
      if (!validDayKey(dateKey) || !plainObject(values)) continue;
      const copy = {};
      for (const [k, ms] of Object.entries(values)) {
        if (keys.has(k) && integer(ms, 1, 86400000)) copy[k] = ms;
      }
      if (Object.keys(copy).length) cleanActivity[dateKey] = copy;
    }
    const cleanStatuses = {};
    for (const [k, st] of Object.entries(state?.statuses || {})) {
      if (keys.has(k) && validStatuses.has(st)) cleanStatuses[k] = st;
    }
    // A broken entry must not silently discard every note or keyword in an export.
    const exportedKeywords = cleanKeywords(state?.keywords, keys);
    const exportedNotes = cleanNotes(state?.notes, keys);
    const hasNotes = Object.keys(exportedNotes).length > 0;
    const hasKeywords = exportedKeywords.global.length || Object.keys(exportedKeywords.works).length;
    if (!Object.keys(cleanPlans).length && !Object.keys(cleanSources).length &&
        !Object.keys(cleanUpdates).length && !Object.keys(cleanActivity).length &&
        !Object.keys(cleanStatuses).length && !hasKeywords && !hasNotes) {
      return backup(rows);
    }
    const out = {
      format: bundleFormat,
      rows,
      plans: cleanPlans,
      sources: cleanSources,
      updates: cleanUpdates,
      activity: cleanActivity,
      statuses: cleanStatuses,
    };
    if (hasKeywords) out.keywords = exportedKeywords;
    if (hasNotes) out.notes = exportedNotes;
    return out;
  }
  function parseBundle(text, now = Date.now()) {
    check(typeof text === "string" && new TextEncoder().encode(text).length <= maxBundleBytes, "文件过大");
    const data = JSON.parse(text);
    if ([format, extendedFormat].includes(data?.format)) {
      return {
        format: data.format,
        rows: parse(text),
        plans: {},
        sources: {},
        updates: {},
        activity: {},
        statuses: {},
        keywords: {global: [], works: {}},
        notes: {},
      };
    }
    check(data?.format === bundleFormat, "请选择追番中心导出的 JSON");
    allowedKeys(data, bundleKeys, "请选择追番中心导出的 JSON");
    const rows = validate(data.rows).map(row => ({...row, active: false}));
    const rowMap = new Map(rows.map(r => [r.key, r]));
    const planner = plannerHelper();
    const catalog = catalogHelper();

    const cleanPlans = {};
    if (data.plans !== undefined) {
      check(plainObject(data.plans));
      for (const [k, p] of Object.entries(data.plans)) {
        check(rowMap.has(k));
        allowedKeys(p, planAllowedKeys);
        check(typeof p.notify === "boolean");
        if (planner?.plan) {
          cleanPlans[k] = planner.plan({...p, notify: false}, now);
        } else {
          check(Array.isArray(p.days) && p.days.length && p.days.length <= 7 &&
            new Set(p.days).size === p.days.length && p.days.every(d => integer(d, 0, 6)) &&
            typeof p.time === "string" && /^([01]\d|2[0-3]):[0-5]\d$/.test(p.time) &&
            [0, 10, 30].includes(p.lead));
          cleanPlans[k] = {days: [...p.days], time: p.time, notify: false, lead: p.lead, since: now, sent: 0};
        }
      }
    }

    const cleanSources = {};
    if (data.sources !== undefined) {
      check(plainObject(data.sources));
      check(Boolean(catalog?.source));
      for (const [k, s] of Object.entries(data.sources)) {
        const row = rowMap.get(k);
        check(row);
        check(plainObject(s));
        const cleaned = catalog.source(s);
        if (pending(row)) check(cleaned.id === Number(k.slice(4)));
        cleanSources[k] = cleaned;
      }
    }

    const cleanUpdates = {};
    if (data.updates !== undefined) {
      check(plainObject(data.updates));
      for (const [k, u] of Object.entries(data.updates)) {
        const row = rowMap.get(k);
        check(row);
        allowedKeys(u, updateAllowedKeys);
        const maxEp = row.total || maxEpisode;
        const confirmed = cleanNumbers(u.confirmed, maxEp);
        const skipped = cleanNumbers(u.skipped, maxEp);
        const added = cleanNumbers(u.added, maxEp);
        if (pending(row)) check(!confirmed.length && !skipped.length && !added.length);
        const known = new Set([...confirmed, ...row.episodes.map(e => e.number)]);
        check(skipped.every(n => known.has(n)));
        const confSet = new Set(confirmed);
        check(added.every(n => confSet.has(n)));
        const baseline = cleanBaseline(u.baseline);
        const entry = {};
        if (confirmed.length) entry.confirmed = confirmed;
        if (skipped.length) entry.skipped = skipped;
        if (added.length) entry.added = added;
        if (baseline.length) entry.baseline = baseline;
        if (Object.keys(entry).length) cleanUpdates[k] = entry;
      }
    }

    let cleanActivity = {};
    if (data.activity !== undefined) {
      check(plainObject(data.activity));
      for (const [dateKey, values] of Object.entries(data.activity)) {
        check(validDayKey(dateKey) && plainObject(values));
        const copy = {};
        for (const [k, ms] of Object.entries(values)) {
          check(rowMap.has(k) && integer(ms, 1, 86400000));
          copy[k] = ms;
        }
        if (Object.keys(copy).length) cleanActivity[dateKey] = copy;
      }
      if (planner?.recent) {
        cleanActivity = planner.recent(cleanActivity, new Date(now));
      }
    }

    const cleanStatuses = {};
    if (data.statuses !== undefined) {
      check(plainObject(data.statuses));
      for (const [k, st] of Object.entries(data.statuses)) {
        check(rowMap.has(k) && validStatuses.has(st));
        cleanStatuses[k] = st;
      }
    }

    const parsedKeywords = cleanKeywords(data.keywords, new Set(rowMap.keys()));
    const parsedNotes = cleanNotes(data.notes, new Set(rowMap.keys()));

    return {
      format: bundleFormat,
      rows,
      plans: cleanPlans,
      sources: cleanSources,
      updates: cleanUpdates,
      activity: cleanActivity,
      statuses: cleanStatuses,
      keywords: parsedKeywords,
      notes: parsedNotes,
    };
  }
  function update(rows, action) {
    if (action.type === "restore") {
      const incoming = parse(action.text);
      const existing = new Set(rows.map(r => r.key));
      return validate([...rows,...incoming.filter(r => !existing.has(r.key))]);
    }
    const {key,number,path,at} = action;
    const row = rows.find(r => r.key === key);
    const rest = rows.filter(r => r !== row);
    if (action.type === "join") {
      if (row) return rows;
      return validate([{key, title:action.title, total:action.total, policy:"", active:true,
        latest:number, episodes:[{number,path,at,peak:at,done:false}]}, ...rows]);
    }
    if (!row && action.type === "track") return rows;
    check(row, "作品已移除，请刷新后重试");
    if (action.type === "track") {
      if (!row.active) return rows;
      const old = episode(row, number);
      const next = {number, path, at, peak:Math.max(at,old?.peak || 0), done:old?.done || action.ended === true};
      if (old && row.latest === number && old.at === at && old.done === next.done && old.path === path) return rows;
      return validate([{...row,latest:number,episodes:[...row.episodes.filter(e => e !== old),next]}, ...rest]);
    }
    // Editing progress is conditional on that episode, never on another episode's position.
    if (action.type === "edit") {
      const waiting = pending(row);
      const current = episode(row, number);
      check(waiting ? number === 0 : current, "记录已变化，请重新打开");
      const edited = {...row}, changed = {...current};
      // Preserve playback ticks while the user edits an unrelated preference.
      const fields = waiting ? ["title","total"] : ["title","policy","active","total","at","peak","done"];
      for (const field of fields) {
        const target = ["at","peak","done"].includes(field) ? changed : edited;
        if (action[field] === action.before[field]) continue;
        check(target[field] === action.before[field] || target[field] === action[field],
          "记录已变化，请重新打开后核对");
        target[field] = action[field];
      }
      if (!waiting) check(changed.peak >= changed.at, "最远位置不能早于上次位置");
      check(!edited.total || edited.total >= stats(row).highest, "总集数不能小于已记录的最高集号");
      if (!waiting) edited.episodes = row.episodes.map(e => e === current ? changed : e);
      return validate(rows.map(r => r === row ? edited : r));
    }
    if (action.type === "remove") return rest;
    throw Error("未知的追番操作");
  }
  function annotations(key, statuses, notes) {
    return {status:statuses[key] || "", score:notes[key]?.score || 0, note:notes[key]?.note || "",
      reference:notes[key]?.reference || null};
  }
  // Build the entire edit before writing anything. A rejected total must not save a partial note/status.
  function editPatch({watchList,watchUpdates,watchStatuses,watchNotes}, action, now) {
    const {key,before} = action;
    const next = update(watchList,action);
    const row = next.find(r => r.key === key);
    check(!row.total || !watchUpdates[key]?.confirmed?.some(n => n > row.total),
      "总集数不能小于已核对的正片集号，请先在更新页调整");
    const current = annotations(key,watchStatuses,watchNotes);
    const edited = {...current};
    for (const field of ["status","score","note"]) {
      if (action[field] === undefined || action[field] === before[field]) continue;
      check(current[field] === before[field] || current[field] === action[field],
        "状态、评分或短评已在其他页面修改，请重新打开后核对");
      edited[field] = action[field];
    }
    check(edited.status === "" || validStatuses.has(edited.status), "无效的追番状态");
    if (edited.status) row.active = false;
    const patch = {watchList:next};
    if (edited.status !== current.status) {
      patch.watchStatuses = {...watchStatuses};
      if (edited.status) patch.watchStatuses[key] = edited.status;
      else delete patch.watchStatuses[key];
    }
    if (action.clearReference === true) {
      check(JSON.stringify(current.reference) === JSON.stringify(before.reference),
        "导入参考已变化，请重新打开后核对");
      edited.reference = null;
    }
    if (edited.score !== current.score || edited.note !== current.note || edited.reference !== current.reference) {
      const note = cleanNote({score:edited.score,note:edited.note,updatedAt:now,reference:edited.reference});
      patch.watchNotes = {...watchNotes};
      if (note) patch.watchNotes[key] = note;
      else delete patch.watchNotes[key];
    }
    return patch;
  }
  // Count only continuous playback. A seek, a stall or a suspended tab is not viewing time.
  function elapsed(prev, next) {
    if (!prev || prev.rate !== next.rate || !(next.rate > 0)) return 0;
    const wall = next.now - prev.now;
    const played = (next.at - prev.at) * 1000 / next.rate;
    if (!(wall > 0 && wall <= 5000 && played > 0 && played <= wall + 250)) return 0;
    return Math.round(Math.min(wall, played));
  }
  const api = {pending,backup,backupBundle,maxEpisode,elapsed,identify,episode,stats,statusOf,dossierCursor,dossierProgress,clock,link,update,editPatch,
    annotations,parse,parseBundle,cleanNote,cleanNotes,cleanReference,referenceText,validate,format,bundleFormat,
    maxBytes,maxBundleBytes,validStatuses};
  root.WatchShelf = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(globalThis);
