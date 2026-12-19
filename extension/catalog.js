// Public anime metadata only. Never persist summaries, cover URLs or episode titles.
(function(root) {
  "use strict";
  const origin = "https://api.bgm.tv";
  const idOK = n => Number.isInteger(n) && n > 0 && n < 1e9;
  const count = n => idOK(n) && n <= 9999 ? n : 0;
  const clean = s => typeof s === "string" ? s.replace(/[\p{Cc}\p{Cf}]/gu,"").trim().slice(0,120).trim() : "";
  // Normalize only search terms. Similar spellings never merge local records.
  const norm = s => s.normalize("NFKC").toLowerCase()
    .replace(/第\s*([一二三四五六七八九十])\s*季/gu,(_,n) => "第"+"零一二三四五六七八九十".indexOf(n)+"季")
    .replace(/(?:season\s*|s)0*(\d{1,3})$/u,"第$1季").replace(/[\p{P}\s]/gu,"");
  function date(s) {
    if (typeof s !== "string" || !/^(19\d\d|20\d\d)-\d\d-\d\d$/.test(s) || s.startsWith("2099")) return "";
    const d = new Date(s);
    return Number.isFinite(+d) && d.toISOString().slice(0,10) === s ? s : "";
  }
  function source(data) {
    const {id,title,original,start,media,eps,weekly,end,dates,checked} = data;
    if (!idOK(id) || !clean(title)) throw Error("条目缺少名称或有效编号");
    const air = typeof weekly === "string" && /^\d{4}-\d\d-\d\dT\d\d:\d\dZ$/.test(weekly) &&
      date(weekly.slice(0,10)) && Number.isFinite(Date.parse(weekly)) ? weekly : "";
    return {id,title:clean(title),original:clean(original),start:date(start),media:idOK(media) ? media : 0,
      eps:count(eps),weekly:air,end:date(end),checked:date(checked),
      undated:(Array.isArray(data.undated) ? data.undated : []).filter(v => count(v?.ep) || count(v?.sort))
        .slice(0,100).map(v => ({ep:count(v.ep),sort:count(v.sort),eid:idOK(v.eid) ? v.eid : 0})),
      dates:(Array.isArray(dates) ? dates : []).filter(v => date(v?.day) && (count(v.ep) || count(v.sort)))
        .map(v => ({day:v.day,ep:count(v.ep),sort:count(v.sort),eid:idOK(v.eid) ? v.eid : 0}))
        .sort((a,b) => a.day.localeCompare(b.day)).slice(0,100)};
  }
  function index(items) {
    return items.map(([id,names,start,media,weekly,end,clock]) => {
      const item = source({id,title:names[0],original:names[1],start,media,weekly,end});
      // Keep precise premiere metadata in the offline index, out of saved sources and all-day dates.
      const premiere = item.start && typeof clock === "string" && /^(?:[01]\d|2[0-3]):[0-5]\d$/.test(clock)
        ? item.start+"T"+clock+"Z" : "";
      return {item,names:names.map(norm),premiere};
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
    for (const row of rows) {
      if (row.key.startsWith("bgm:")) ids.add(Number(row.key.slice(4)));
      if (sources[row.key]?.id) ids.add(sources[row.key].id);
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
    return response.json();
  }
  function subject(raw,local) {
    if (raw?.type !== 2 || raw.nsfw || !idOK(raw.id)) throw Error("不是可用的动画条目");
    return source({...local,id:raw.id,title:clean(raw.name_cn) || raw.name,original:raw.name,
      start:date(raw.date) || local?.start,eps:raw.eps});
  }
  async function online(query,list,signal) {
    const json = await fetchJSON("/v0/search/subjects?limit=15",signal,
      {keyword:query,sort:"match",filter:{type:[2],nsfw:false}});
    if (!Array.isArray(json.data)) throw Error("搜索结果格式变化");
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
    if (!Array.isArray(json?.data) || json.data.length > 50 || !Number.isSafeInteger(json.total) ||
        json.total < 0 || json.offset !== offset) throw Error("收藏分页格式变化，请重新读取");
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
    if (first.total > 100 && first.total <= 100000) pages.push(await page(Math.max(100,first.total-100)));
    if (pages.some(p => !Array.isArray(p.data))) throw Error("分集信息格式变化");
    const episodes = pages.flatMap(p => p.data).filter(e => e?.type === 0 && e.subject_id === item.id &&
      (count(e.ep) || count(e.sort))).map(e => ({day:e.airdate,ep:e.ep,sort:e.sort,eid:e.id}));
    const dates = episodes.filter(e => date(e.day)).sort((a,b) => a.day.localeCompare(b.day));
    const undated = episodes.filter(e => !e.day || /^2099(?:-|$)/.test(e.day));
    if ((first.total > 0 || item.dates.length) && !dates.length && !undated.length)
      throw Error("分集信息不完整，已保留原资料");
    // For very long shows keep the nearest upcoming dates and the most recent past ones.
    const future = dates.findIndex(d => d.day >= today);
    if (dates.length > 100) dates.splice(0,Math.min(dates.length-100,future < 0 ? dates.length : future));
    return source({...result,dates,undated,checked:today});
  }
  function suggestion(item,today) {
    if (!item || (item.end && item.end < today)) return null;
    const next = item.dates.find(v => v.day >= today);
    if (next) return {date:new Date(next.day+"T12:00"),time:"",next};
    // Don't project a historical weekly pattern indefinitely.
    const first = new Date(item.weekly);
    const now = new Date(today+"T00:00");
    if (!Number.isFinite(+first) || +now-+first > 366*86400000 || item.checked) return null;
    const d = new Date(+first+Math.max(0,Math.ceil((now-first)/604800000))*604800000);
    if (item.end && WatchPlanner.dateKey(d) > item.end) return null;
    return {date:d,time:String(d.getHours()).padStart(2,"0")+":"+String(d.getMinutes()).padStart(2,"0")};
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
  const decodeXml = s => String(s || "")
    .replace(/^<!\[CDATA\[([\s\S]*?)\]\]>$/u, "$1")
    .replace(/&(amp|lt|gt|quot|apos|#\d+|#x[0-9a-f]+);/giu, (full, ent) => {
      const lower = ent.toLowerCase();
      if (Object.hasOwn(XML_ENTITIES, lower)) return XML_ENTITIES[lower];
      const code = lower.startsWith("#x") ? parseInt(lower.slice(2), 16) : parseInt(lower.slice(1), 10);
      return Number.isInteger(code) && code >= 0x20 && code <= 0x10ffff && !(code >= 0xd800 && code <= 0xdfff)
        ? String.fromCodePoint(code) : full;
    });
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
    const maxItems = Math.max(1, Math.min(Number(limit) || 50, 200));
    const blocks = [...xmlText.matchAll(/<anime\b[^>]*>([\s\S]*?)<\/anime>/giu)];
    const tagVal = (block, tag) => {
      const m = new RegExp(`<${tag}\\b[^>]*>([\\s\\S]*?)<\\/${tag}>`, "iu").exec(block);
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

  function parseDelimitedRows(text) {
    const cleanText = String(text || "").replace(/^\ufeff/u, "");
    const firstLine = cleanText.split(/\r?\n/u, 1)[0] || "";
    const sep = (firstLine.match(/\t/g) || []).length > (firstLine.match(/,/g) || []).length ? "\t" : ",";
    const rows = [];
    let row = [];
    let cell = "";
    let inQuote = false;
    for (let i = 0; i < cleanText.length; i++) {
      const ch = cleanText[i];
      if (inQuote) {
        if (ch === "\"" && cleanText[i + 1] === "\"") {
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
        row.push(cell);
        cell = "";
      } else if (ch === "\r" || ch === "\n") {
        if (ch === "\r" && cleanText[i + 1] === "\n") i++;
        row.push(cell);
        if (row.some(c => c.trim())) rows.push(row);
        row = [];
        cell = "";
      } else {
        cell += ch;
      }
    }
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

    const maxItems = Math.max(1, Math.min(Number(limit) || 50, 200));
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
    const y = now.getFullYear(), m = String(now.getMonth() + 1).padStart(2, "0"), d = String(now.getDate()).padStart(2, "0");

    const groups = { watching: [], done: [], pending: [], hold: [], dropped: [] };
    let scoredCount = 0, scoreSum = 0;
    for (const row of safeRows) {
      if (!row || !row.key) continue;
      const progress = shelf.stats(row);
      const st = shelf.statusOf(row,safeStatuses,progress);
      const noteEntry = safeNotes[row.key];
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
      `> **导出日期**：${y}-${m}-${d} · **总追番**：${safeRows.length} 部 · **已看完**：${groups.done.length} 部 · **平均评分**：${avgText}`,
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
