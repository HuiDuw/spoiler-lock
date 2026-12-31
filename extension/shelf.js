// Local watch list. A remembered position is never an episode unlock.
(function(root) {
  "use strict";
  const format = "spoilerlock-watchlist-v1";
  const extendedFormat = "spoilerlock-watchlist-v2";
  const bundleFormat = "spoilerlock-watchlist-v3";
  const calendarFormat = "spoilerlock-watchlist-v4";
  const momentFormat = "spoilerlock-watchlist-v5";
  const momentLimit = 24;
  const maxEpisode = 9999;
  const maxBytes = 2_000_000;
  const maxBundleBytes = 4_000_000;
  const modes = ["", "protect", "balanced", "off"];
  const validStatuses = new Set(["hold", "dropped"]);
  const check = (ok, message = "追番记录格式无效") => { if (!ok) throw Error(message); };
  const integer = (n, min, max) => Number.isInteger(n) && n >= min && n <= max;
  const validName = s => typeof s === "string" && s.trim() === s && s.length > 0 &&
    s.length <= 120 && !/[\p{Cc}\p{Cf}]/u.test(s);
  const plainObject = v => {
    if (!v || typeof v !== "object" || Array.isArray(v)) return false;
    const proto = Object.getPrototypeOf(v);
    return proto === Object.prototype || proto === null;
  };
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
    if (typeof url !== "string" || !url) return null;
    let parsed;
    try { parsed = new URL(url); } catch { return null; }
    const {origin, pathname, searchParams} = parsed;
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
  const episodePath = path => typeof path === "string" && /^\/bangumi\/play\/ep[1-9]\d{0,15}$/.test(path);
  // A shortcut is only evidence of a link. It is never a completion or a release.
  function adjacent(row,state,now,observed) {
    const ep = episode(row), hint = observed || state?.nextLink;
    if (!row?.active || !ep || !hint || !episodePath(ep.path) || !episodePath(hint.path) ||
        ep.path === hint.path || hint.number !== ep.number+1 || hint.number > (row.total || maxEpisode) ||
        (Array.isArray(state?.skipped) && state.skipped.some(n=>n===ep.number || n===hint.number)) ||
        row.episodes.some(r=>r.number > ep.number || r.path === hint.path)) return null;
    if (!observed && (hint.from !== ep.path || !Number.isSafeInteger(hint.seen) ||
        hint.seen > now || now-hint.seen > 30*86400000)) return null;
    return {from:ep.path,number:hint.number,path:hint.path,seen:observed ? now : hint.seen};
  }
  function episodeRoutes(rows,states,now=Date.now()) {
    // Build once per storage update, not on each timeupdate / danmaku batch.
    const routes = new Map();
    for (const row of rows) {
      if (!Array.isArray(row?.episodes)) continue;
      for (const ep of row.episodes) {
        if (!episodePath(ep?.path)) continue;
        routes.set(ep.path,routes.has(ep.path) ? null : {key:row.key,number:ep.number});
      }
    }
    if (states) for (const row of rows) {
      const state = states.get(row.key);
      if (!state) continue;
      const hint = adjacent(row,state,now);
      if (!hint) continue;
      if (!routes.has(hint.path)) routes.set(hint.path,{key:row.key,number:hint.number,seen:hint.seen});
      else if (routes.get(hint.path)?.seen != null) routes.set(hint.path,null);
    }
    return routes;
  }
  function identify(title, pack, number, url, rows = [], routes = null) {
    if (typeof title !== "string") return null;
    const safeRows = Array.isArray(rows) ? rows : [];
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
      const legacy = safeRows.find(row => row?.key === titleKey && Array.isArray(row.episodes) && row.episodes.some(ep => ep?.path === path));
      key = legacy?.key || "ss:" + season[1];
    }
    if (path.startsWith("/bangumi/play/ep")) {
      // A route change can precede a title change. Do not reuse one independent
      // episode address for two episode numbers, even under the same title.
      const entry = (routes || episodeRoutes(safeRows)).get(path);
      if (entry === null) return null;
      const now = Date.now();
      if (entry && (entry.seen == null || (entry.seen <= now && now-entry.seen <= 30*86400000))) {
        if (entry.number !== number) return null;
        if (entry.seen == null) {
          if (pack && entry.key.startsWith("pack:") && entry.key !== key) return null;
          key = entry.key;
        }
        else if (key !== entry.key) {
          const row = safeRows.find(r=>r.key === entry.key);
          const label = row?.title?.normalize("NFKC").toLowerCase().replace(/\s+/gu,"");
          if (!row?.active || safeRows.some(r=>r.key === key) ||
              (pack && row.key.startsWith("pack:")) || (row.total && pack && row.total !== pack.total_episodes) ||
              (row.key !== titleKey && "title:"+label !== titleKey)) return null;
          key = entry.key;
        }
      }
    }
    return {key, title:name, total:pack?.total_episodes || 0, number, path};
  }

  const pending = row => Boolean(row) && typeof row.key === "string" && /^bgm:[1-9]\d{0,8}$/.test(row.key);
  function episode(row, number = row?.latest) {
    if (!Array.isArray(row?.episodes)) return undefined;
    return row.episodes.find(e => e.number === number);
  }
  // An old player can pause or close after another tab has saved a new position.
  // Compare the affected episodes only. A rating, schedule or title edit is unrelated.
  function bookmark(row,number) {
    if (!row?.active) return null;
    const point = ep => ep ? [ep.number,ep.path,ep.at,ep.peak,ep.done] : null;
    return JSON.stringify([row.key,row.latest,point(episode(row)),
      number === row.latest ? null : point(episode(row,number)),!!row.priorDone?.includes(number)]);
  }
  function stats(row) {
    let highest = 0, completed = Array.isArray(row?.priorDone) ? row.priorDone.length : 0;
    const eps = Array.isArray(row?.episodes) ? row.episodes : [];
    for (const e of eps) {
      if (e?.number > highest) highest = e.number;
      if (e?.done) completed++;
    }
    return {highest, completed, finished:row?.total > 0 && row.total === completed};
  }
  // Only missing episodes before an actual playback are eligible. No source,
  // release list or imported reference can provide these confirmations.
  function priorChoices(row,skipped = []) {
    const taken = new Set(Array.isArray(skipped) ? skipped : []);
    const numbers = row.episodes.map(e=>e.number).sort((a,b)=>a-b);
    for (const n of numbers) taken.add(n);
    const limit = (numbers.at(-1) || 1)-1;
    const available = [];
    for (let n=1; n<=limit; n++) if (!taken.has(n)) available.push(n);
    const selected = row.priorDone || [];
    const signature = JSON.stringify([row.key,row.title,row.total,numbers,available,selected]);
    return {available,selected,limit,signature};
  }
  // The current player's clock cannot unlock a different, unfinished episode.
  // Use only explicit completions in this edition, even when recording is paused.
  function playbackGap(row,playing,skipped = []) {
    if (!row || pending(row) || !integer(playing,2,maxEpisode)) return null;
    const completed = new Map(Array.isArray(row.priorDone) ? row.priorDone.map(n=>[n,true]) : []);
    const skip = new Set(Array.isArray(skipped) ? skipped : []);
    if (Array.isArray(row.episodes)) for (const ep of row.episodes) {
      if (integer(ep?.number,1,playing-1))
        completed.set(ep.number,ep.done === true && !completed.has(ep.number));
    }
    for (let number = 1; number < playing; number++) {
      if (skip.has(number)) return {number,reason:"skipped"};
      if (!completed.get(number)) return {number,reason:completed.has(number) ? "unfinished" : "missing"};
    }
    return null;
  }
  function returnToGap(row,gap,work) {
    if (gap?.reason !== "unfinished" || !work || row?.key !== work.key) return null;
    const ep = episode(row,gap.number);
    if (!ep || ep.done || ep.number >= work.number || !validPath(ep.path) ||
        ep.path === work.path || ep.path.startsWith("/bangumi/play/ss") ||
        !integer(ep.at,0,604800) || row.episodes.some(e=>e !== ep && e.path === ep.path)) return null;
    return {number:ep.number,at:ep.at,href:link(ep)};
  }
  // The recording switch is independent of the five viewing states.
  function statusOf(row, statuses = {}, progress = stats(row)) {
    const status = statuses && typeof statuses === "object" && Object.hasOwn(statuses, row.key) ? statuses[row.key] : undefined;
    if (validStatuses.has(status)) return status;
    if (pending(row)) return "pending";
    return progress.finished ? "done" : "watching";
  }

  // The dossier and assistant share this cursor. Never infer it from recommendations, confirmed
  // releases, imported annotations or a union of records with potentially different numbering.
  function dossierCursor(pack, state, entries = []) {
    if (!plainObject(state) || !Array.isArray(entries)) return null;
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
        const source = watchSources && Object.hasOwn(watchSources, row.key) ? watchSources[row.key] : null;
        if (source && (norm(source.title) !== title || (source.eps && source.eps !== pack.total_episodes))) return false;
        return row.key === "title:" + title || (source && /^ss:/.test(row.key));
      });
    }
    if (candidates.length !== 1) return null;
    const row = candidates[0];
    if (row.total !== pack.total_episodes || (watchStatuses && Object.hasOwn(watchStatuses, row.key) && watchStatuses[row.key])) return null;
    try { validate([row]); } catch { return null; }
    const skipped = watchUpdates && Object.hasOwn(watchUpdates, row.key) ? (watchUpdates[row.key]?.skipped ?? []) : [];
    if (!Array.isArray(skipped)) return null;
    return {key:row.key,point:continuousPoint(row,skipped)};
  }
  // A personal note and a pack fact obey the same contiguous, rewatch-aware
  // boundary. A viewer can leave a note without installing a pack.
  function continuousPoint(row,skipped=[]) {
    if (!row || pending(row) || !Array.isArray(skipped)) return null;
    const skip = new Set(skipped);
    const byNumber = new Map(row.episodes.map(ep => [ep.number,ep]));
    const prior = new Set(row.priorDone);
    const {highest} = stats(row);
    let completed = 0;
    for (let n = 1; n <= highest; n++) {
      const ep = byNumber.get(n);
      if (skip.has(n)) break;
      if (!ep) {
        if (!prior.has(n)) break;
        completed = n;
        continue;
      }
      // Completion is sticky across rewatches. Respect a move back to an earlier point.
      if (!ep.done || (n === row.latest && (n < highest || ep.at < ep.peak)))
        return {episode:n,ms:ep.at * 1000};
      completed = n;
    }
    return completed ? {episode:completed,ms:null} : null;
  }
  function visibleAt(point,entry) {
    return !!point && (entry.number < point.episode || (entry.number === point.episode &&
      (point.ms === null || entry.at*1000 <= point.ms)));
  }
  function cleanMoments(row,list) {
    if (list === undefined) return [];
    const error = "前情便签的作品、集号、位置或正文无效。";
    check(row && !pending(row) && Array.isArray(list) && list.length <= momentLimit,error);
    const taken = new Set();
    return list.map(note=>{
      check(plainObject(note) && Object.keys(note).length === 3 && integer(note.number,1,maxEpisode) &&
        episode(row,note.number) && integer(note.at,0,604800) && validName(note.text),error);
      const id = note.number+"@"+note.at;
      check(!taken.has(id),"同一位置只能有一条前情便签。");
      taken.add(id);
      return {number:note.number,at:note.at,text:note.text};
    }).sort((a,b)=>b.number-a.number || b.at-a.at);
  }
  function editMoment(row,updates,status,list,action) {
    const {number,at,path,before,text} = action;
    const ep = episode(row,number);
    const point = continuousPoint(row,updates?.skipped);
    check(!status && ep && ep.path === path && visibleAt(point,{number,at}),
      "观看范围已变化，请重新核对便签位置。");
    const notes = cleanMoments(row,list);
    const old = notes.find(item=>item.number === number && item.at === at);
    check(before === (old?.text ?? null),"这条便签已在其他页面修改，请重新打开。");
    const next = notes.filter(item=>item !== old);
    if (text === null) {
      check(old,"便签已移除。");
    } else {
      check(old || at <= ep.peak,"只能在已有播放位置写便签。");
      check(next.length < momentLimit,"每部最多保留 "+momentLimit+" 条便签，请先整理。");
      next.push({number,at,text});
    }
    return cleanMoments(row,next);
  }
  function dossierProgress(pack, state, entries = []) {
    return dossierCursor(pack,state,entries)?.point ?? null;
  }
  function clock(sec) {
    const s = Number.isFinite(sec) && sec > 0 ? Math.floor(sec) : 0;
    return Math.floor(s / 60) + ":" + String(s % 60).padStart(2,"0");
  }
  function link(ep, restart = false) {
    check(plainObject(ep) && validPath(ep.path) && integer(ep.at,0,604800));
    const url = new URL(ep.path, "https://www.bilibili.com");
    url.searchParams.set("t", restart ? "0" : String(ep.at));
    return url.href;
  }
  function validate(rows) {
    check(Array.isArray(rows) && rows.length <= 100, "最多可追 100 部作品");
    check(new TextEncoder().encode(JSON.stringify(rows)).length <= maxBytes, "记录过大，请先导出并整理");
    const keys = new Set();
    for (const row of rows) {
      check(plainObject(row) && Object.keys(row).length === (Object.hasOwn(row,"priorDone") ? 8 : 7) && validName(row.title) &&
        typeof row.key === "string" && /^(?:bgm:[1-9]\d{0,8}|ss:[1-9]\d{0,15}|pack:[a-zA-Z0-9_-]{1,64}|title:[^\s\p{Cc}\p{Cf}]{1,120})$/u.test(row.key) &&
        !keys.has(row.key) && integer(row.total,0,maxEpisode) && modes.includes(row.policy) &&
        typeof row.active === "boolean" && Array.isArray(row.episodes) &&
        row.episodes.length <= maxEpisode);
      if (pending(row)) check(!row.active && row.latest === 0 && !row.episodes.length && !row.policy);
      else check(row.episodes.length >= 1);
      keys.add(row.key);
      const numbers = new Set();
      for (const ep of row.episodes) {
        check(plainObject(ep) && Object.keys(ep).length === 5 && integer(ep.number,1,row.total || maxEpisode) &&
          !numbers.has(ep.number) && validPath(ep.path) && integer(ep.at,0,604800) &&
          integer(ep.peak,ep.at,604800) && typeof ep.done === "boolean");
        numbers.add(ep.number);
      }
      if (!pending(row)) check(numbers.has(row.latest));
      if (Object.hasOwn(row,"priorDone")) {
        const {highest} = stats(row);
        check(!pending(row) && Array.isArray(row.priorDone) && row.priorDone.length > 0 &&
          row.priorDone.length < highest && Array.from(row.priorDone).every((n,i,arr)=>
            integer(n,1,highest-1) && (!i || n>arr[i-1]) && !numbers.has(n)), "补记集号与已记录集数不符");
      }
    }
    return rows;
  }
  function backup(rows) {
    if (rows.some(row=>row.priorDone)) return {format:calendarFormat,rows};
    const extended = rows.some(row => pending(row) || row.key.startsWith("ss:") || row.total > 999 || stats(row).highest > 999);
    return {format:extended ? extendedFormat : format,rows};
  }
  function parseJsonSafe(text) {
    const normalized = text.replace(/^\ufeff/u, "");
    try {
      return JSON.parse(normalized);
    } catch {
      throw Error("JSON 文件已损坏，无法解析");
    }
  }
  function parseRowsData(data) {
    check(plainObject(data) && [format,extendedFormat,calendarFormat].includes(data.format) && Object.keys(data).length === 2,
      "请选择追番中心导出的 JSON");
    const rows = validate(data.rows);
    check(data.format === calendarFormat || !rows.some(row=>row.priorDone));
    return rows.map(row => ({...row, active:false}));
  }
  function parse(text) {
    check(typeof text === "string" && new TextEncoder().encode(text).length <= maxBytes, "文件过大");
    return parseRowsData(parseJsonSafe(text));
  }
  const bundleKeys = new Set(["format", "rows", "plans", "sources", "updates", "activity", "statuses", "keywords", "notes","moments"]);
  const noteAllowedKeys = new Set(["score", "note", "updatedAt", "reference"]);
  const referenceKeys = new Set(["status","episode","total"]);
  const referenceLabels = {watching:"在看",pending:"待看",done:"已看完",hold:"搁置",dropped:"弃番"};
  const planAllowedKeys = new Set(["days", "time", "notify", "lead", "since", "sent"]);
  const calendarPlanKeys = new Set([...planAllowedKeys,"start","end","exceptions"]);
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
      check(v.ep === undefined || integer(v.ep, 0, maxEpisode));
      check(v.sort === undefined || integer(v.sort, 0, maxEpisode));
      const ep = v.ep ?? 0;
      const sort = v.sort ?? 0;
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
  function sameReference(a, b) {
    if (!a && !b) return true;
    if (!plainObject(a) || !plainObject(b)) return false;
    return a.status === b.status && a.episode === b.episode && a.total === b.total;
  }
  function cleanNote(raw) {
    if (raw === undefined || raw === null) return null;
    allowedKeys(raw, noteAllowedKeys, "追番记录格式无效");
    const score = raw.score === undefined ? 0 : raw.score;
    check(integer(score, 0, 10), "追番记录格式无效");
    check(raw.note === undefined || raw.note === null || typeof raw.note === "string", "追番记录格式无效");
    const note = raw.note == null ? "" : raw.note.replace(/[\p{Cc}\p{Cf}]/gu, " ").trim();
    check(note.length <= 200, "追番记录格式无效");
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
  function moveKeywords(raw,from,key) {
    if (!from || key === from || !Object.hasOwn(raw?.works || {},from)) return null;
    const works = {...raw.works};
    if (key) {
      const selected = cleanKeywords({works:{[key]:works[key],[from]:works[from]}}).works;
      const seen = new Set(), merged = [];
      for (const word of [...(selected[key] || []),...(selected[from] || [])]) {
        const normalized = word.toLowerCase();
        if (!seen.has(normalized)) merged.push(word);
        seen.add(normalized);
      }
      if (merged.length > 80) throw Error("关联后的作品屏蔽词超过 80 条，请先在追番中心整理。");
      if (merged.length) works[key] = merged;
    }
    delete works[from];
    return {global:Array.isArray(raw.global) ? raw.global : [],works};
  }
  function sanitizeNumbers(raw, max) {
    if (!Array.isArray(raw)) return [];
    const seen = new Set();
    const out = [];
    for (const n of raw) {
      if (integer(n, 1, max) && !seen.has(n)) {
        seen.add(n);
        out.push(n);
      }
    }
    return out.sort((a, b) => a - b);
  }
  function sanitizeBaseline(raw) {
    if (!Array.isArray(raw)) return [];
    const out = [];
    for (const v of raw) {
      if (!plainObject(v) || !validDayKey(v.day) || v.day.startsWith("2099")) continue;
      if (v.ep !== undefined && !integer(v.ep, 0, maxEpisode)) continue;
      if (v.sort !== undefined && !integer(v.sort, 0, maxEpisode)) continue;
      if (v.eid !== undefined && !integer(v.eid, 0, 1e9 - 1)) continue;
      const ep = v.ep ?? 0, sort = v.sort ?? 0, eid = v.eid ?? 0;
      if (ep > 0 || sort > 0) out.push({day: v.day, ep, sort, eid});
      if (out.length >= 100) break;
    }
    return out;
  }
  function backupBundle(state) {
    const rows = validate(state?.rows || []);
    const rowMap = new Map(rows.map(r => [r.key, r]));
    const keys = new Set(rowMap.keys());
    const catalog = catalogHelper();
    const planner = plannerHelper();
    const cleanPlans = {};
    let needsV4 = rows.some(row=>row.priorDone);
    if (plainObject(state?.plans)) {
      for (const [k, p] of Object.entries(state.plans)) {
        if (!keys.has(k) || !plainObject(p)) continue;
        if (![0, 10, 30].includes(p.lead)) continue;
        try {
          const rule = planner.schedule(p);
          if (rule.start || rule.end || rule.exceptions) needsV4 = true;
          cleanPlans[k] = {...rule,notify:false,lead:p.lead};
        } catch {
          // Skip damaged schedules as a whole. Never lose just their bounds or cancellations.
        }
      }
    }
    const cleanSources = {};
    if (plainObject(state?.sources) && catalog?.source) {
      for (const [k, s] of Object.entries(state.sources)) {
        if (!keys.has(k) || !plainObject(s)) continue;
        try {
          const cleaned = catalog.source(s);
          const row = rowMap.get(k);
          if (pending(row) && cleaned.id !== Number(k.slice(4))) continue;
          cleanSources[k] = cleaned;
        } catch {
          // 导出时跳过损坏的本地来源元数据，避免阻断备份。
        }
      }
    }
    const cleanUpdates = {};
    if (plainObject(state?.updates)) {
      for (const [k, u] of Object.entries(state.updates)) {
        const row = rowMap.get(k);
        if (!row || !plainObject(u)) continue;
        const maxEp = row.total || maxEpisode;
        const entry = {};
        if (!pending(row)) {
          const confirmed = sanitizeNumbers(u.confirmed, maxEp);
          const known = new Set([...confirmed, ...row.episodes.map(e => e.number)]);
          const prior = new Set(row.priorDone);
          const skipped = sanitizeNumbers(u.skipped, maxEp).filter(n => known.has(n) && !prior.has(n));
          const confSet = new Set(confirmed);
          const added = sanitizeNumbers(u.added, maxEp).filter(n => confSet.has(n));
          if (confirmed.length) entry.confirmed = confirmed;
          if (skipped.length) entry.skipped = skipped;
          if (added.length) entry.added = added;
        }
        const baseline = sanitizeBaseline(u.baseline);
        if (baseline.length) entry.baseline = baseline;
        if (Object.keys(entry).length) cleanUpdates[k] = entry;
      }
    }
    const cleanActivity = {};
    if (plainObject(state?.activity)) {
      for (const [dateKey, values] of Object.entries(state.activity)) {
        if (!validDayKey(dateKey) || !plainObject(values)) continue;
        const copy = {};
        for (const [k, ms] of Object.entries(values)) {
          if (keys.has(k) && integer(ms, 1, 86400000)) copy[k] = ms;
        }
        if (Object.keys(copy).length) cleanActivity[dateKey] = copy;
      }
    }
    const cleanStatuses = {};
    if (plainObject(state?.statuses)) {
      for (const [k, st] of Object.entries(state.statuses)) {
        if (keys.has(k) && validStatuses.has(st)) cleanStatuses[k] = st;
      }
    }
    // 保留严格校验语义（非法备注/参考直接报错），同时自动过滤孤儿键。
    const exportedKeywords = cleanKeywords(state?.keywords, keys);
    const exportedNotes = cleanNotes(state?.notes, keys);
    const moments = {};
    for (const row of rows) {
      const list = cleanMoments(row,state?.moments?.[row.key]);
      if (list.length) moments[row.key] = list;
    }
    const hasMoments = Object.keys(moments).length > 0;
    const hasNotes = Object.keys(exportedNotes).length > 0;
    const hasKeywords = exportedKeywords.global.length || Object.keys(exportedKeywords.works).length;
    if (!Object.keys(cleanPlans).length && !Object.keys(cleanSources).length &&
        !Object.keys(cleanUpdates).length && !Object.keys(cleanActivity).length &&
        !Object.keys(cleanStatuses).length && !hasKeywords && !hasNotes && !hasMoments) {
      return backup(rows);
    }
    const out = {
      format: hasMoments ? momentFormat : needsV4 ? calendarFormat : bundleFormat,
      rows,
      plans: cleanPlans,
      sources: cleanSources,
      updates: cleanUpdates,
      activity: cleanActivity,
      statuses: cleanStatuses,
    };
    if (hasKeywords) out.keywords = exportedKeywords;
    if (hasNotes) out.notes = exportedNotes;
    if (hasMoments) out.moments = moments;
    return out;
  }
  function parseBundle(text, now = Date.now()) {
    check(typeof text === "string" && new TextEncoder().encode(text).length <= maxBundleBytes, "文件过大");
    const safeNow = Number.isFinite(now) && now >= 0 ? Math.floor(now) : Date.now();
    const data = parseJsonSafe(text);
    check(plainObject(data), "请选择追番中心导出的 JSON");
    if ([format, extendedFormat].includes(data.format)) {
      return {
        format: data.format,
        rows: parseRowsData(data),
        plans: {},
        sources: {},
        updates: {},
        activity: {},
        statuses: {},
        keywords: {global: [], works: {}},
        notes: {},
      };
    }
    check([bundleFormat,calendarFormat,momentFormat].includes(data.format), "请选择追番中心导出的 JSON");
    allowedKeys(data, bundleKeys, "请选择追番中心导出的 JSON");
    const rows = validate(data.rows).map(row => ({...row, active: false}));
    const modern = data.format === calendarFormat || data.format === momentFormat;
    check(modern || !rows.some(row=>row.priorDone));
    const rowMap = new Map(rows.map(r => [r.key, r]));
    const moments = {};
    if (data.moments !== undefined || data.format === momentFormat) {
      check(data.format === momentFormat && plainObject(data.moments) && Object.keys(data.moments).length);
      for (const [key,notes] of Object.entries(data.moments)) {
        const list = cleanMoments(rowMap.get(key),notes);
        check(list.length);
        moments[key] = list;
      }
    }
    const planner = plannerHelper();
    const catalog = catalogHelper();

    const cleanPlans = {};
    if (data.plans !== undefined) {
      check(plainObject(data.plans));
      for (const [k, p] of Object.entries(data.plans)) {
        check(rowMap.has(k));
        allowedKeys(p, modern ? calendarPlanKeys : planAllowedKeys);
        check(typeof p.notify === "boolean");
        if (planner?.plan) {
          cleanPlans[k] = planner.plan({...p, notify: false}, safeNow);
        } else {
          check(!modern && Array.isArray(p.days) && p.days.length && p.days.length <= 7 &&
            new Set(p.days).size === p.days.length && p.days.every(d => integer(d, 0, 6)) &&
            typeof p.time === "string" && /^([01]\d|2[0-3]):[0-5]\d$/.test(p.time) &&
            [0, 10, 30].includes(p.lead));
          cleanPlans[k] = {days: [...p.days], time: p.time, notify: false, lead: p.lead, since: safeNow, sent: 0};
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
        const prior = new Set(row.priorDone);
        check(skipped.every(n => known.has(n) && !prior.has(n)), "跳过集号与正片记录不符");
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
        cleanActivity = planner.recent(cleanActivity, new Date(safeNow));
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
      format: data.format,
      rows,
      plans: cleanPlans,
      sources: cleanSources,
      updates: cleanUpdates,
      activity: cleanActivity,
      statuses: cleanStatuses,
      keywords: parsedKeywords,
      notes: parsedNotes,
      ...(data.format === momentFormat ? {moments} : {}),
    };
  }
  function update(rows, action) {
    check(Array.isArray(rows), "追番记录格式无效");
    check(plainObject(action), "未知的追番操作");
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
      const rewatch = row.priorDone?.includes(number);
      const next = {number, path, at, peak:Math.max(at,old?.peak || 0), done:old?.done || !!rewatch || action.ended === true};
      if (old && row.latest === number && old.at === at && old.done === next.done && old.path === path) return rows;
      const tracked = {...row,latest:number,episodes:[...row.episodes.filter(e => e !== old),next]};
      if (rewatch) {
        tracked.priorDone = row.priorDone.filter(n=>n!==number);
        if (!tracked.priorDone.length) delete tracked.priorDone;
      }
      return validate([tracked, ...rest]);
    }
    // Editing progress is conditional on that episode, never on another episode's position.
    if (action.type === "edit") {
      check(plainObject(action.before), "记录已变化，请重新打开");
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
    const safeStatuses = plainObject(statuses) ? statuses : {};
    const safeNotes = plainObject(notes) ? notes : {};
    const status = Object.hasOwn(safeStatuses, key) ? safeStatuses[key] : "";
    const noteObj = Object.hasOwn(safeNotes, key) ? safeNotes[key] : null;
    return {status:status || "", score:noteObj?.score || 0, note:noteObj?.note || "",
      reference:noteObj?.reference || null};
  }
  // Build the entire edit before writing anything. A rejected total must not save a partial note/status.
  function editPatch(state, action, now) {
    check(plainObject(state) && plainObject(action) && plainObject(action.before), "记录已变化，请重新打开");
    const watchList = state.watchList;
    const watchUpdates = plainObject(state.watchUpdates) ? state.watchUpdates : {};
    const watchStatuses = plainObject(state.watchStatuses) ? state.watchStatuses : {};
    const watchNotes = plainObject(state.watchNotes) ? state.watchNotes : {};
    const {key,before} = action;
    const next = update(watchList,action);
    const row = next.find(r => r.key === key);
    if (action.priorDone !== undefined) {
      const previous = watchList.find(r=>r.key === key);
      const choices = priorChoices(previous,watchUpdates[key]?.skipped);
      check(!pending(row) && action.priorBefore === choices.signature,
        "可补记的集号已变化，请重新打开后核对");
      const allowed = new Set(choices.available);
      check(Array.isArray(action.priorDone) && action.priorDone.length <= allowed.size &&
        action.priorDone.every(n=>allowed.has(n)), "请只补记缺少记录且未跳过的前集");
      if (action.priorDone.length) row.priorDone = [...action.priorDone];
      else delete row.priorDone;
      validate(next);
    }
    const confirmed = Object.hasOwn(watchUpdates, key) && Array.isArray(watchUpdates[key]?.confirmed)
      ? watchUpdates[key].confirmed : [];
    check(!row.total || !confirmed.some(n => n > row.total),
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
      check(sameReference(current.reference, before.reference),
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
    if (!plainObject(prev) || !plainObject(next) || prev.rate !== next.rate || !(next.rate > 0)) return 0;
    const wall = next.now - prev.now;
    const played = (next.at - prev.at) * 1000 / next.rate;
    if (!(wall > 0 && wall <= 5000 && played > 0 && played <= wall + 250)) return 0;
    return Math.round(Math.min(wall, played));
  }
  const api = {pending,backup,backupBundle,maxEpisode,elapsed,pathFor,identify,adjacent,episodeRoutes,episode,bookmark,stats,statusOf,priorChoices,playbackGap,returnToGap,dossierCursor,dossierProgress,clock,link,update,editPatch,
    annotations,parse,parseBundle,cleanNote,cleanNotes,cleanKeywords,cleanReference,referenceText,moveKeywords,validate,format,bundleFormat,calendarFormat,
    continuousPoint,visibleAt,cleanMoments,editMoment,momentFormat,momentLimit,maxBytes,maxBundleBytes,validStatuses};
  root.WatchShelf = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(globalThis);
