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
    return items.map(([id,names,start,media,weekly,end]) => ({
      item:source({id,title:names[0],original:names[1],start,media,weekly,end}),
      names:names.map(norm)
    }));
  }
  function search(list,query) {
    const q = norm(query);
    if (!q) return [];
    const groups = [[],[],[]];
    for (const {item,names} of list) {
      if (String(item.id) === q || names.includes(q)) groups[0].push(item);
      else if (names.some(s => s.startsWith(q))) groups[1].push(item);
      else if (names.some(s => s.includes(q))) groups[2].push(item);
    }
    return groups.flat().slice(0,30);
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
      const hits = query ? search(indexEntries, query) : [];
      results.push({
        line,
        query,
        matched: hits[0] || null,
        epHint,
        totalHint,
      });
    }
    return results;
  }
  root.AnimeCatalog = {source,index,search,online,details,suggestion,parseBatchLines,origin};
})(globalThis);
