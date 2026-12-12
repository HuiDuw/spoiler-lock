// Local watch list. A remembered position is never an episode unlock.
(function(root) {
  "use strict";
  const format = "spoilerlock-watchlist-v1";
  const extendedFormat = "spoilerlock-watchlist-v2";
  const maxEpisode = 9999;
  const maxBytes = 2_000_000;
  const modes = ["", "protect", "balanced", "off"];
  const check = (ok, message = "追番记录格式无效") => { if (!ok) throw Error(message); };
  const integer = (n, min, max) => Number.isInteger(n) && n >= min && n <= max;
  const validName = s => typeof s === "string" && s.trim() === s && s.length > 0 &&
    s.length <= 120 && !/[\p{Cc}\p{Cf}]/u.test(s);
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
      const current = episode(row, number);
      check(current, "记录已变化，请重新打开");
      const edited = {...row}, changed = {...current};
      // Preserve playback ticks while the user edits an unrelated preference.
      for (const field of ["title","policy","active","total","at","peak","done"]) {
        const target = ["at","peak","done"].includes(field) ? changed : edited;
        if (action[field] === action.before[field]) continue;
        check(target[field] === action.before[field] || target[field] === action[field],
          "记录已变化，请重新打开后核对");
        target[field] = action[field];
      }
      check(changed.peak >= changed.at, "最远位置不能早于上次位置");
      check(!edited.total || edited.total >= stats(row).highest, "总集数不能小于已记录的最高集号");
      edited.episodes = row.episodes.map(e => e === current ? changed : e);
      return validate(rows.map(r => r === row ? edited : r));
    }
    if (action.type === "remove") return rest;
    throw Error("未知的追番操作");
  }
  // Count only continuous playback. A seek, a stall or a suspended tab is not viewing time.
  function elapsed(prev, next) {
    if (!prev || prev.rate !== next.rate || !(next.rate > 0)) return 0;
    const wall = next.now - prev.now;
    const played = (next.at - prev.at) * 1000 / next.rate;
    if (!(wall > 0 && wall <= 5000 && played > 0 && played <= wall + 250)) return 0;
    return Math.round(Math.min(wall, played));
  }
  const api = {pending,backup,maxEpisode,elapsed,identify,episode,stats,clock,link,update,parse,validate,format,maxBytes};
  root.WatchShelf = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(globalThis);
