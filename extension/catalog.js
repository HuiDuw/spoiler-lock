// Public anime metadata only. Never persist summaries, cover URLs or episode titles.
(function(root) {
  "use strict";
  const origin = "https://api.bgm.tv";
  const idOK = n => Number.isInteger(n) && n > 0 && n < 1e9;
  const count = n => idOK(n) && n <= 9999 ? n : 0;
  const clean = s => typeof s === "string" ? s.replace(/[\p{Cc}\p{Cf}]/gu,"").trim().slice(0,120).trim() : "";
  // Normalize only search terms. Similar spellings never merge local records.
  const norm = s => typeof s === "string" ? s.normalize("NFKC").toLowerCase()
    .replace(/第\s*([一二三四五六七八九十])\s*季/gu,(_,n) => "第"+"零一二三四五六七八九十".indexOf(n)+"季")
    .replace(/(?:season\s*|s)0*(\d{1,3})$/u,"第$1季").replace(/[\p{P}\s]/gu,"") : "";
  function date(s) {
    if (typeof s !== "string" || !/^(19\d\d|20\d\d)-\d\d-\d\d$/.test(s) || s.startsWith("2099")) return "";
    const d = new Date(s);
    return Number.isFinite(+d) && d.toISOString().slice(0,10) === s ? s : "";
  }
  const utcMinute = s => typeof s === "string" && /^\d{4}-\d\d-\d\dT(?:[01]\d|2[0-3]):[0-5]\dZ$/.test(s) &&
    date(s.slice(0,10)) ? s : "";
  function source(data) {
    if (!data || typeof data !== "object") throw Error("条目缺少名称或有效编号");
    const {id,title,original,start,media,eps,weekly,end,dates,checked} = data;
    if (!idOK(id) || !clean(title)) throw Error("条目缺少名称或有效编号");
    return {id,title:clean(title),original:clean(original),start:date(start),media:idOK(media) ? media : 0,
      eps:count(eps),weekly:utcMinute(weekly),end:date(end),checked:date(checked),
      undated:(Array.isArray(data.undated) ? data.undated : []).filter(v => count(v?.ep) || count(v?.sort))
        .slice(0,100).map(v => ({ep:count(v.ep),sort:count(v.sort),eid:idOK(v.eid) ? v.eid : 0})),
      dates:(Array.isArray(dates) ? dates : []).filter(v => date(v?.day) && (count(v.ep) || count(v.sort)))
        .map(v => ({day:v.day,ep:count(v.ep),sort:count(v.sort),eid:idOK(v.eid) ? v.eid : 0}))
        .sort((a,b) => a.day.localeCompare(b.day)).slice(0,100)};
  }
  function index(items) {
    return items.map(([id,names,start,media,weekly,end,clock,kind]) => {
      const item = source({id,title:names[0],original:names[1],start,media,weekly,end});
      // Keep precise premiere metadata in the offline index, out of saved sources and all-day dates.
      const premiere = item.start && typeof clock === "string" && /^(?:[01]\d|2[0-3]):[0-5]\d$/.test(clock)
        ? item.start+"T"+clock+"Z" : "";
      const once = Boolean(kind === "once" && premiere && !weekly);
      return {item,names:names.map(norm),premiere,once};
    });
  }
  function searchGroups(list,query) {
    const q = norm(query);
    const groups = [[],[],[]];
    if (!q) return groups;
    for (const {item,names} of list) {
      if (String(item.id) === q || names.includes(q)) groups[0].push(item);
      else if (names.some(s => s.startsWith(q))) groups[1].push(item);
      else if (names.some(s => s.includes(q))) groups[2].push(item);
    }
    return groups;
  }
  function search(list,query) {
    return searchGroups(list,query).flat().slice(0,30);
  }
  function importMatch(list,query) {
    const groups = searchGroups(list,query);
    // The order of a substring search is not evidence of a season or edition.
    return {matched:groups[0].length === 1 ? groups[0][0] : null,candidates:groups.flat().slice(0,30)};
  }
  function trackedSubjects(rows,sources) {
    const ids = new Set();
    if (!Array.isArray(rows)) return ids;
    const safeSources = sources && typeof sources === "object" ? sources : {};
    for (const row of rows) {
      if (!row || typeof row.key !== "string") continue;
      if (row.key.startsWith("bgm:")) ids.add(Number(row.key.slice(4)));
      if (Object.hasOwn(safeSources,row.key) && safeSources[row.key]?.id) ids.add(safeSources[row.key].id);
    }
    return ids;
  }
  async function fetchJSON(path,signal,body) {
    const response = await fetch(origin+path,{signal,credentials:"omit",redirect:"error",referrerPolicy:"no-referrer",
      ...(body ? {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)} : {})});
    if (response.status === 429) {
      const err = Error("Bangumi 请求过于频繁，请稍后再试");
      const retry = response.headers.get("Retry-After");
      err.retryAt = Math.max(Date.now()+3600000,Number(retry) > 0 ? Date.now()+Number(retry)*1000 : Date.parse(retry) || 0);
      throw err;
    }
    if (!response.ok) throw Error("Bangumi 暂时不可用（"+response.status+"）");
    // 拦截代理/认证页返回的 200 非 JSON 响应，避免向上抛出裸 SyntaxError。
    const contentType = response.headers?.get?.("content-type") || "";
    if (!/\bjson\b/i.test(contentType)) throw Error("Bangumi 返回了非 JSON 响应，请稍后重试");
    try {
      return await response.json();
    } catch {
      throw Error("Bangumi 返回格式异常，请稍后重试");
    }
  }
  function subject(raw,local) {
    if (raw?.type !== 2 || raw.nsfw || !idOK(raw.id)) throw Error("不是可用的动画条目");
    return source({...local,id:raw.id,title:clean(raw.name_cn) || raw.name,original:raw.name,
      start:date(raw.date) || local?.start,eps:raw.eps});
  }
  async function online(query,list,signal) {
    const json = await fetchJSON("/v0/search/subjects?limit=15",signal,
      {keyword:query,sort:"match",filter:{type:[2],nsfw:false}});
    if (!Array.isArray(json?.data)) throw Error("搜索结果格式变化");
    return json.data.filter(v => v?.type === 2 && !v.nsfw && idOK(v.id) && (clean(v.name_cn) || clean(v.name)))
      .slice(0,15).map(v => subject(v,list.find(r => r.item.id === v.id)?.item));
  }
  // One explicit GET per page. Never keep the account name, comments, tags or cover URLs.
  function collectionPath(username,type,offset) {
    if (typeof username !== "string" || !/^[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}$/.test(username))
      throw Error("请填写 Bangumi 用户名或尚未设置用户名时的数字 UID");
    if (![0,1,2,3,4,5].includes(type) || !Number.isSafeInteger(offset) || offset < 0)
      throw Error("收藏筛选条件无效");
    return `/v0/users/${encodeURIComponent(username)}/collections?subject_type=2&limit=50&offset=${offset}`+
      (type ? "&type="+type : "");
  }
  async function collections(username,type,offset,lookup,signal) {
    const json = await fetchJSON(collectionPath(username,type,offset),signal);
    if (!Array.isArray(json?.data) || json.data.length > 50 || json.limit !== 50 ||
        !Number.isSafeInteger(json.total) || json.total < 0 || json.offset !== offset)
      throw Error("收藏分页格式变化，请重新读取");
    const items = [], seen = new Set();
    for (const row of json.data) {
      if (row?.private !== false || row.subject_type !== 2 || !idOK(row.subject_id) ||
          ![1,2,3,4,5].includes(row.type) || (type && row.type !== type) ||
          !Number.isInteger(row.ep_status) || row.ep_status < 0 || row.ep_status > 9999 ||
          seen.has(row.subject_id)) continue;
      const id = row.subject_id, local = lookup(id);
      const raw = row.subject;
      if (raw && (raw.id !== id || raw.type !== 2 || raw.nsfw)) continue;
      if (!local && !(clean(raw?.name_cn) || clean(raw?.name))) continue;
      const detail = raw && (clean(raw.name_cn) || clean(raw.name)) ? subject(raw,local) : local;
      items.push({item:[id,row.type,row.ep_status,detail.eps],source:detail});
      seen.add(id);
    }
    const end = offset+json.data.length;
    return {items,skipped:json.data.length-items.length,total:json.total,offset,end,
      next:json.data.length && end < json.total ? end : null};
  }
  async function details(item,today,signal) {
    const raw = await fetchJSON("/v0/subjects/"+item.id,signal);
    if (raw?.id !== item.id) throw Error("返回条目不匹配");
    const result = subject(raw,item);
    const page = offset => fetchJSON("/v0/episodes?subject_id="+item.id+"&type=0&limit=100&offset="+offset,signal);
    const first = await page(0);
    const pages = [first];
    if (Number.isInteger(first?.total) && first.total > 100 && first.total <= 100000) {
      pages.push(await page(Math.max(100,first.total-100)));
    }
    if (pages.some(p => !Array.isArray(p?.data))) throw Error("分集信息格式变化");
    const seenEp = new Set();
    const episodes = [];
    for (const e of pages.flatMap(p => p.data)) {
      if (e?.type !== 0 || e.subject_id !== item.id || !(count(e.ep) || count(e.sort))) continue;
      const dedupeKey = idOK(e.id) ? `eid:${e.id}` : `ep:${count(e.ep)}:${count(e.sort)}:${e.airdate || ""}`;
      if (seenEp.has(dedupeKey)) continue;
      seenEp.add(dedupeKey);
      episodes.push({day:e.airdate,ep:e.ep,sort:e.sort,eid:e.id});
    }
    const dates = episodes.filter(e => date(e.day)).sort((a,b) => a.day.localeCompare(b.day));
    const undated = episodes.filter(e => !e.day || /^2099(?:-|$)/.test(e.day));
    if ((first.total > 0 || item.dates.length) && !dates.length && !undated.length)
      throw Error("分集信息不完整，已保留原资料");
    // For very long shows keep the nearest upcoming dates and the most recent past ones.
    const future = dates.findIndex(d => d.day >= today);
    if (dates.length > 100) dates.splice(0,Math.min(dates.length-100,future < 0 ? dates.length : future));
    return source({...result,dates,undated,checked:today});
  }
  const wallClock = d => String(d.getHours()).padStart(2,"0")+":"+String(d.getMinutes()).padStart(2,"0");
  function suggestion(item,today,premiere = "",once = false) {
    if (!item || !date(today) || (date(item.end) && item.end < today)) return null;
    const next = Array.isArray(item.dates) && item.dates.find(v => date(v?.day) >= today);
    if (next) return {date:new Date(next.day+"T12:00"),time:"",next};
    // Only convert a precise offline premiere for the exact same source date. A checked
    // Bangumi date is a civil date, even if the offline index happens to use that day too.
    const localStart = !item.checked && utcMinute(premiere) && premiere.slice(0,10) === item.start
      ? WatchPlanner.dateKey(new Date(premiere)) : "";
    const start = localStart || date(item.start);
    if (once && localStart && !item.weekly) {
      const date = new Date(premiere);
      return {date,time:wallClock(date),once:true};
    }
    const startOnly = start >= today && (!item.end || start <= item.end)
      ? {date:new Date(start+"T12:00"),time:"",startOnly:true} : null;
    const weekly = utcMinute(item.weekly);
    if (!weekly || item.checked) return startOnly;
    // Don't project a historical weekly pattern indefinitely. Keep a known local premiere
    // as the lower bound without treating a weekly slot's UTC date as its local date.
    const first = new Date(weekly);
    const now = new Date(today+"T00:00");
    if (+now-+first > 366*86400000) return startOnly;
    const from = start > today && (localStart || start > weekly.slice(0,10)) ? new Date(start+"T00:00") : now;
    const d = new Date(+first+Math.max(0,Math.ceil((from-first)/604800000))*604800000);
    if (item.end && WatchPlanner.dateKey(d) > item.end) return startOnly;
    const hint = {date:d,time:wallClock(d)};
    // A later weekly run is not automatically the premiere. Only join a first showing
    // exactly one local calendar week before the first regular slot on the same weekday.
    if (localStart && localStart >= today && +d === +first &&
        localStart === WatchPlanner.dateKey(WatchPlanner.day(first,-7))) {
      hint.opening = {day:localStart,time:wallClock(new Date(premiere))};
    }
    return hint;
  }
  /**
   * 离线批量文本片单解析（支持《番名》、番名 12/24、番名 第12集 等常见行格式，最多 50 行）。
   */
  function parseBatchLines(text, indexEntries) {
    if (typeof text !== "string" || !Array.isArray(indexEntries)) return [];
    if (new TextEncoder().encode(text).length > MAX_IMPORT_BYTES) throw Error("导入文件过大（上限 2 MB）");
    const lines = text.split(/\r?\n/u).map(s => clean(s)).filter(Boolean).slice(0, 50);
    const results = [];
    for (const line of lines) {
      let query = line;
      let epHint = 0;
      let totalHint = 0;
      const ratio = /(?:\s+|[:：])(\d{1,4})\s*\/\s*(\d{1,4})\s*$/u.exec(query);
      if (ratio) {
        epHint = Math.min(9999, Number(ratio[1]) || 0);
        totalHint = Math.min(9999, Number(ratio[2]) || 0);
        query = query.slice(0, ratio.index).trim();
      } else {
        const epMatch = /(?:\s+|[:：])(?:第\s*(\d{1,4})\s*[话話集]|ep?\.?\s*(\d{1,4}))\s*$/iu.exec(query);
        if (epMatch) {
          epHint = Math.min(9999, Number(epMatch[1] || epMatch[2]) || 0);
          query = query.slice(0, epMatch.index).trim();
        }
      }
      query = query.replace(/^《(.+)》$/u, "$1").trim();
      results.push({
        line,
        query,
        ...importMatch(indexEntries,query),
        epHint,
        totalHint,
      });
    }
    return results;
  }

  const MAX_IMPORT_BYTES = 2_000_000;
  const episodeCount = raw => {
    const m = /^(?:第\s*|ep?\.?\s*)?(\d{1,4})(?:\s*[话話集])?$/iu.exec(String(raw || "").trim().normalize("NFKC"));
    return m ? count(Number(m[1])) : 0;
  };
  const XML_ENTITIES = { amp: "&", lt: "<", gt: ">", quot: "\"", apos: "'" };
  // 剥离 XML 注释，同时原样保留 CDATA 内的内容，避免误删字面量 "<!--"。
  const stripXmlComments = xml => xml.replace(
    /<!\[CDATA\[([\s\S]*?)\]\]>|<!--[\s\S]*?-->/gu,
    (full, cdata) => cdata !== undefined ? full : ""
  );
  // 单次扫描解包 CDATA 并解码实体，避免对 CDATA 内容或已转义实体做二次解码。
  const decodeXml = s => String(s || "").replace(
    /<!\[CDATA\[([\s\S]*?)\]\]>|&(amp|lt|gt|quot|apos|#\d+|#x[0-9a-f]+);/giu,
    (full, cdata, ent) => {
      if (cdata !== undefined) return cdata;
      const lower = ent.toLowerCase();
      if (Object.hasOwn(XML_ENTITIES, lower)) return XML_ENTITIES[lower];
      const code = lower.startsWith("#x") ? parseInt(lower.slice(2), 16) : parseInt(lower.slice(1), 10);
      return Number.isInteger(code) && code >= 0x20 && code <= 0x10ffff && !(code >= 0xd800 && code <= 0xdfff)
        ? String.fromCodePoint(code) : full;
    }
  );
  const cleanNote = s => String(s || "").normalize("NFKC").replace(/[\p{Cc}\p{Cf}]/gu, " ").replace(/\s+/gu, " ").trim().slice(0, 200);
  const normScore = v => {
    const n = Math.round(Number(v));
    return Number.isInteger(n) && n >= 1 && n <= 10 ? n : 0;
  };
  const mapImportStatus = raw => {
    const s = String(raw || "").trim().toLowerCase();
    if (!s) return "";
    if (s === "watching" || s === "在看" || s === "current") return "watching";
    if (s === "completed" || s === "done" || s === "已看完" || s === "看完") return "done";
    if (s === "on-hold" || s === "on_hold" || s === "hold" || s === "paused" || s === "搁置") return "hold";
    if (s === "dropped" || s === "drop" || s === "弃番" || s === "抛弃") return "dropped";
    if (s === "plan to watch" || s === "plan" || s === "planned" || s === "pending" || s === "想看" || s === "待看") return "pending";
    return "";
  };

  /**
   * 纯离线解析 MyAnimeList 导出的 XML 片单，并匹配本地番剧索引（默认最多 50 条）。
   */
  function parseMalXml(xmlText, indexEntries, limit = 50) {
    if (typeof xmlText !== "string" || !Array.isArray(indexEntries)) {
      return { entries: [], totalParsed: 0, truncated: false };
    }
    if (new TextEncoder().encode(xmlText).length > MAX_IMPORT_BYTES) {
      throw Error("导入文件过大（上限 2 MB）");
    }
    const maxItems = Math.max(1, Math.min(Math.floor(Number(limit)) || 50, 200));
    const cleanedXml = stripXmlComments(xmlText);
    const blocks = [...cleanedXml.matchAll(/<anime(?:\s+[^>/]*)?>([\s\S]*?)<\/anime>/giu)];
    const tagVal = (block, tag) => {
      const m = new RegExp(`<${tag}(?:\\s+[^>/]*)?>([\\s\\S]*?)<\\/${tag}>`, "iu").exec(block);
      return m ? clean(decodeXml(m[1])) : "";
    };
    const entries = [];
    for (const m of blocks.slice(0, maxItems)) {
      const block = m[1];
      const rawTitle = tagVal(block, "series_title");
      if (!rawTitle) continue;
      const watchedEp = episodeCount(tagVal(block, "my_watched_episodes"));
      const totalHint = episodeCount(tagVal(block, "series_episodes"));
      const score = normScore(tagVal(block, "my_score"));
      const status = mapImportStatus(tagVal(block, "my_status"));
      const note = cleanNote(tagVal(block, "my_comments"));
      entries.push({
        line: rawTitle,
        rawTitle,
        ...importMatch(indexEntries,rawTitle),
        watchedEp,
        totalHint,
        score,
        status,
        note,
      });
    }
    return { entries, totalParsed: blocks.length, truncated: blocks.length > maxItems };
  }

  // 仅统计首行引号外的分隔符，避免引号内包含 \t 或 , 时误判表格格式。
  function detectDelimiter(text) {
    let tabs = 0, commas = 0, inQuote = false, cellEmpty = true;
    for (let i = 0; i < text.length; i++) {
      const ch = text[i];
      if (inQuote) {
        if (ch === "\"" && text[i + 1] === "\"") i++;
        else if (ch === "\"") inQuote = false;
      } else if (ch === "\"" && cellEmpty) {
        inQuote = true;
        cellEmpty = false;
      } else if (ch === "\r" || ch === "\n") {
        break;
      } else if (ch === "\t") {
        tabs++;
        cellEmpty = true;
      } else if (ch === ",") {
        commas++;
        cellEmpty = true;
      } else {
        cellEmpty = false;
      }
    }
    return tabs > commas ? "\t" : ",";
  }

  // 解析单个物理行：若引号在行内完整闭合则保留严格解析结果，否则退回按分隔符拆分，确保 O(n)。
  function parseSinglePhysicalLine(line, sep) {
    const out = [];
    let cell = "";
    let inQuote = false;
    for (let i = 0; i < line.length; i++) {
      const ch = line[i];
      if (inQuote) {
        if (ch === "\"" && line[i + 1] === "\"") {
          cell += "\"";
          i++;
        } else if (ch === "\"") {
          inQuote = false;
        } else {
          cell += ch;
        }
      } else if (ch === "\"" && cell === "") {
        inQuote = true;
      } else if (ch === sep) {
        out.push(cell);
        cell = "";
      } else {
        cell += ch;
      }
    }
    if (inQuote) return line.split(sep);
    out.push(cell);
    return out;
  }

  function parseDelimitedRows(text) {
    const cleanText = String(text || "").replace(/^\ufeff/u, "");
    const sep = detectDelimiter(cleanText);
    const rows = [];
    let row = [];
    let cell = "";
    let inQuote = false;
    let quoteRowsLen = 0;
    let hasQuoteCheckpoint = false;
    let quoteLineStart = 0;
    let lineStart = 0;
    const recoverTail = () => {
      rows.length = quoteRowsLen;
      const tailLines = cleanText.slice(quoteLineStart).split(/\r?\n/u);
      for (const line of tailLines) {
        const parsed = parseSinglePhysicalLine(line, sep);
        if (parsed.some(c => c.trim())) rows.push(parsed);
      }
      return rows;
    };
    for (let i = 0; i < cleanText.length; i++) {
      const ch = cleanText[i];
      if (inQuote) {
        if (ch === "\"" && cleanText[i + 1] === "\"") {
          cell += "\"";
          i++;
        } else if (ch === "\"") {
          const next = cleanText[i + 1];
          // 若闭合引号后紧跟非分隔符字符，视为前引号未闭合，退回按物理行单次恢复（保证 O(n)）。
          if (next === undefined || next === sep || next === "\r" || next === "\n") {
            inQuote = false;
          } else {
            return recoverTail();
          }
        } else {
          cell += ch;
        }
      } else if (ch === "\"" && cell === "") {
        inQuote = true;
        quoteRowsLen = rows.length;
        hasQuoteCheckpoint = true;
        quoteLineStart = lineStart;
      } else if (ch === sep) {
        row.push(cell);
        cell = "";
      } else if (ch === "\r" || ch === "\n") {
        if (ch === "\r" && cleanText[i + 1] === "\n") i++;
        row.push(cell);
        if (row.some(c => c.trim())) rows.push(row);
        row = [];
        cell = "";
        lineStart = i + 1;
      } else {
        cell += ch;
      }
    }
    // 遇到未闭合引号到达 EOF 时，回滚至该行并按物理行恢复，防止吞并后续全部记录且保持 O(n)。
    if (inQuote && hasQuoteCheckpoint) return recoverTail();
    row.push(cell);
    if (row.some(c => c.trim())) rows.push(row);
    return rows;
  }

  /**
   * 纯离线解析 CSV/TSV 追番表格（兼容 UTF-8 BOM、带引号逗号短评及中英文表头）。
   */
  function parseCsvWatchlist(csvText, indexEntries, limit = 50) {
    if (typeof csvText !== "string" || !Array.isArray(indexEntries)) {
      return { entries: [], totalParsed: 0, truncated: false };
    }
    if (new TextEncoder().encode(csvText).length > MAX_IMPORT_BYTES) {
      throw Error("导入文件过大（上限 2 MB）");
    }
    const rawRows = parseDelimitedRows(csvText);
    if (!rawRows.length) return { entries: [], totalParsed: 0, truncated: false };
    const headers = rawRows[0].map(h => clean(h).toLowerCase());
    const findCol = re => headers.findIndex(h => re.test(h));
    let titleCol = findCol(/^(?:标题|番名|作品|name|title|series_title|anime)$/u);
    let epCol = findCol(/^(?:进度|已看|集数|ep|episode|watched|progress)$/u);
    let totalCol = findCol(/^(?:总集数|total|episodes)$/u);
    let scoreCol = findCol(/^(?:评分|打分|score|rating)$/u);
    let statusCol = findCol(/^(?:状态|status)$/u);
    let noteCol = findCol(/^(?:短评|笔记|备注|评价|note|comment|comments)$/u);

    const hasHeader = titleCol >= 0 || epCol >= 0 || totalCol >= 0 || scoreCol >= 0 || statusCol >= 0 || noteCol >= 0;
    const dataRows = hasHeader ? rawRows.slice(1) : rawRows;
    if (!hasHeader) {
      titleCol = 0;
      epCol = 1;
      scoreCol = 2;
      statusCol = 3;
      noteCol = 4;
    } else if (titleCol < 0) {
      titleCol = 0;
    }

    const maxItems = Math.max(1, Math.min(Math.floor(Number(limit)) || 50, 200));
    const entries = [];
    for (const r of dataRows.slice(0, maxItems)) {
      const rawTitle = clean(r[titleCol] || "").replace(/^《(.+)》$/u, "$1").trim();
      if (!rawTitle) continue;
      let watchedEp = 0;
      let totalHint = totalCol >= 0 ? episodeCount(r[totalCol]) : 0;
      const epRaw = epCol >= 0 ? String(r[epCol] || "").trim().normalize("NFKC") : "";
      const ratio = /^(\d{1,4})\s*\/\s*(\d{1,4})$/.exec(epRaw);
      if (ratio) {
        watchedEp = Math.min(9999, Number(ratio[1]) || 0);
        if (!totalHint) totalHint = Math.min(9999, Number(ratio[2]) || 0);
      } else watchedEp = episodeCount(epRaw);
      const score = scoreCol >= 0 ? normScore(r[scoreCol]) : 0;
      const status = statusCol >= 0 ? mapImportStatus(r[statusCol]) : "";
      const note = noteCol >= 0 ? cleanNote(r[noteCol]) : "";
      entries.push({
        line: rawTitle,
        rawTitle,
        ...importMatch(indexEntries,rawTitle),
        watchedEp,
        totalHint,
        score,
        status,
        note,
      });
    }
    return { entries, totalParsed: dataRows.length, truncated: dataRows.length > maxItems };
  }

  /**
   * 将本机追番记录、五态状态、评分与短评导出为干净的 Markdown 追番手账。
   */
  function exportWatchlistMarkdown(rows, statuses = {}, notes = {}, now = new Date()) {
    const shelf = root.WatchShelf || require("./shelf");
    const safeRows = Array.isArray(rows) ? rows : [];
    const safeStatuses = statuses && typeof statuses === "object" ? statuses : {};
    const safeNotes = notes && typeof notes === "object" ? notes : {};
    const dateObj = now instanceof Date && Number.isFinite(+now) ? now : new Date();
    const y = dateObj.getFullYear(), m = String(dateObj.getMonth() + 1).padStart(2, "0"), d = String(dateObj.getDate()).padStart(2, "0");

    const groups = { watching: [], done: [], pending: [], hold: [], dropped: [] };
    let scoredCount = 0, scoreSum = 0, validCount = 0;
    for (const row of safeRows) {
      if (!row || typeof row.key !== "string" || !row.key) continue;
      validCount++;
      const progress = shelf.stats(row);
      const rawStatus = shelf.statusOf(row,safeStatuses,progress);
      const st = Object.hasOwn(groups, rawStatus) ? rawStatus : "watching";
      const noteEntry = Object.hasOwn(safeNotes, row.key) ? safeNotes[row.key] : null;
      if (noteEntry?.score) {
        scoredCount++;
        scoreSum += noteEntry.score;
      }
      groups[st].push({row,doneEps:progress.completed,noteEntry});
    }

    const avgText = scoredCount ? (scoreSum / scoredCount).toFixed(1) : "暂无";
    const out = [
      "# SpoilerLock 个人追番手账",
      "",
      `> **导出日期**：${y}-${m}-${d} · **总追番**：${validCount} 部 · **已看完**：${groups.done.length} 部 · **平均评分**：${avgText}`,
      "",
    ];
    const sections = [
      ["watching", "在看"],
      ["done", "已看完"],
      ["pending", "待看"],
      ["hold", "搁置"],
      ["dropped", "弃番"],
    ];
    for (const [key, label] of sections) {
      const list = groups[key];
      if (!list.length) continue;
      out.push(`## ${label}（${list.length} 部）`, "");
      for (const { row, doneEps, noteEntry } of list) {
        const progress = row.total ? `${doneEps} / ${row.total} 集` : `已看完 ${doneEps} 集`;
        const scorePart = noteEntry?.score ? ` · ★ ${noteEntry.score}/10` : "";
        out.push(`- **《${row.title}》** — 进度：${progress}${scorePart}`);
        if (noteEntry?.reference) out.push(`  > ${shelf.referenceText(noteEntry.reference)}`);
        if (noteEntry?.note) out.push(`  > ${cleanNote(noteEntry.note)}`);
      }
      out.push("");
    }
    if (!safeRows.length) out.push("暂无追番记录。", "");
    return out.join("\n");
  }

  root.AnimeCatalog = {
    source, index, search, norm, online, details, suggestion, parseBatchLines, collectionPath, collections,
    parseMalXml, parseCsvWatchlist, exportWatchlistMarkdown, trackedSubjects, MAX_IMPORT_BYTES, origin,
  };
})(globalThis);
