/** Shared catalog policy for the extension, player and CI. No executable content from the registry. */
(function(root) {
  const base = "https://raw.githubusercontent.com/HuiDuw/spoiler-lock/main/";
  const seed = "frieren_s1";
  const maxPack = 4 * 1024 * 1024;
  const validId = id => typeof id === "string" && /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(id)
    && !["generic", "constructor", "prototype", "__proto__"].includes(id);
  const label = str => typeof str === "string" && !!str.trim() && str.length <= 160 && !/[\u0000-\u001f]/.test(str);
  const positive = n => Number.isSafeInteger(n) && n > 0;
  const check = (ok, msg) => { if (!ok) throw Error(msg); };
  const parse = data => JSON.parse(new TextDecoder("utf-8",{fatal:true}).decode(data));
  const compare = (a,b) => {
    const x = a.split("."), y = b.split(".");
    for (let i=0; i<3; i++) if (x[i] !== y[i]) return Number(x[i])-Number(y[i]);
    return 0;
  };

  function catalog(data) {
    check(data?.format === 1 && positive(data.revision) && Array.isArray(data.packs) &&
      data.packs.length > 0 && data.packs.length <= 1000, "目录格式或版本不受支持");
    check(Object.keys(data).every(k => ["format","revision","packs"].includes(k)), "目录中有未知字段");
    const fields = new Set(["id","title","aliases","version","edition","episodes","timed","schema","builtin","bytes","sha256"]);
    const ids = new Set();
    for (const p of data.packs) {
      check(validId(p?.id) && Object.keys(p).every(k => fields.has(k)) && !ids.has(p.id) && label(p.title) && label(p.edition) &&
        Array.isArray(p.aliases) && p.aliases.length <= 64 && p.aliases.every(label) &&
        positive(p.episodes) && p.episodes <= 999 && Number.isInteger(p.timed) && p.timed >= 0 &&
        p.timed <= p.episodes && typeof p.builtin === "boolean" && [1,2].includes(p.schema) &&
        positive(p.bytes) && p.bytes <= maxPack && typeof p.sha256 === "string" && /^[0-9a-f]{64}$/.test(p.sha256) &&
        typeof p.version === "string" && /^(?:0|[1-9]\d{0,7})(?:\.(?:0|[1-9]\d{0,7})){2}$/.test(p.version),
        "目录条目无效或 ID 重复");
      ids.add(p.id);
    }
    return data;
  }

  function upgrade(previous, next) {
    const cmp = compare(next.version,previous.version);
    check(cmp > 0 || (cmp === 0 && previous.sha256 === next.sha256),
      "拒绝较旧版本或同版本不同内容，请稍后重新检查");
  }

  // chrome.storage may reorder object keys. Preserve array order while comparing revisions.
  const canonical = data => JSON.stringify(data, (_, value) => {
    if (!value || typeof value !== "object" || Array.isArray(value)) return value;
    return Object.fromEntries(Object.keys(value).sort().map(k => [k,value[k]]));
  });

  function advance(previous, next) {
    catalog(next);
    check(next.revision >= previous.revision, "目录版本过旧，保留当前目录");
    if (next.revision === previous.revision) {
      check(canonical(previous) === canonical(next), "同版本目录内容不一致");
    }
    const known = new Map(previous.packs.map(e => [e.id,e]));
    for (const item of next.packs) if (known.has(item.id)) upgrade(known.get(item.id),item);
    return next;
  }

  function latest(local, stored) {
    if (!stored || stored.revision <= local.revision) return local;
    try { return advance(local,stored); }
    catch { return local; }
  }

  async function verify(entry, data, validate) {
    check(data.byteLength === entry.bytes, "文件大小与目录不一致");
    const hash = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", data)),
      b => b.toString(16).padStart(2,"0")).join("");
    check(hash === entry.sha256, "SHA-256 校验失败，已取消安装");
    const pack = validate(parse(data));
    const timed = new Set(pack.facts.filter(f => f.revealed_at_ms != null).map(f => f.revealed_at_ep)).size;
    check(pack.pack_id === entry.id && pack.title === entry.title && pack.total_episodes === entry.episodes &&
      timed === entry.timed && (pack.schema_version ?? 1) === entry.schema &&
      entry.aliases.every(alias => (pack.aliases ?? []).includes(alias)), "包信息与目录不一致");
    return pack;
  }

  async function download(path, limit) {
    const res = await fetch(base + path, {cache:"no-store", redirect:"error", credentials:"omit",
      referrerPolicy:"no-referrer", signal:AbortSignal.timeout(15000)});
    check(res.ok && res.body, "GitHub 下载失败（" + res.status + "）");
    check(!res.url || res.url === base + path, "非指定仓库响应");
    const rawLength = res.headers.get("Content-Length");
    if (rawLength !== null && rawLength.trim() !== "") {
      const contentLength = Number(rawLength);
      check(Number.isFinite(contentLength) && contentLength >= 0 && contentLength <= limit, "文件超过大小上限");
    }
    const reader = res.body.getReader(), chunks = [];
    let total = 0;
    for (;;) {
      const {value,done} = await reader.read();
      if (done) break;
      total += value.length;
      if (total > limit) { await reader.cancel(); throw Error("文件超过大小上限"); }
      chunks.push(value);
    }
    const data = new Uint8Array(total);
    let offset = 0;
    for (const c of chunks) { data.set(c,offset); offset += c.length; }
    return data;
  }

  const refresh = async () => catalog(parse(await download("extension/assets/registry.json", 1024*1024)));
  function fetchPack(entry) {
    check(validId(entry.id), "知识包 ID 无效");
    return download((entry.builtin ? "data/" : "hub/") + "packs/" + entry.id + ".json", entry.bytes);
  }
  function merge(bundled, stored, local) {
    const result = {...bundled};
    const safeStored = stored && typeof stored === "object" ? stored : {};
    const localPacks = Array.isArray(local?.packs) ? local.packs : [];
    for (const [id, item] of Object.entries(safeStored.hubPacks || {})) {
      // 防御损坏的存储条目（缺 pack/entry/version）抛出 TypeError
      if (!validId(id) || !item || typeof item !== "object" || !item.pack || typeof item.pack !== "object") continue;
      if (!item.entry || typeof item.entry !== "object" || typeof item.entry.version !== "string") continue;
      const original = localPacks.find(e => e.id === id && e.builtin);
      if (!original || compare(item.entry.version, original.version) > 0) result[id] = item.pack;
    }
    const custom = safeStored.customPacks && typeof safeStored.customPacks === "object" ? safeStored.customPacks : {};
    return {...result, ...custom};
  }
  const normalize = s => s.normalize("NFKC").toLowerCase().replace(/[\u200b-\u200f\ufeff]/gu, "");
  const norm = s => normalize(s).replace(/[《》\s]/gu, "");
  const numeral = "[零〇一二两三四五六七八九十]";
  const ordinal = "(?:[0-9]{1,3}|" + numeral + "{1,3})";
  const numbered = new RegExp("第(" + ordinal + ")[集话話]", "gu");
  const english = /(?:^|[^a-z0-9])(?:ep(?:isode)?[. ]*|s[0-9]{1,3}\s*e)([0-9]{1,3})(?![a-z0-9]|\.\d)/gu;
  const titleStart = new RegExp("^(?:$|第" + ordinal + "[集话話]|[-_:：【(]|ep(?:isode)?\\.?[0-9]|s0*[0-9]+e[0-9])", "u");

  function parseEpisode(value) {
    if (/^\d{1,3}$/.test(value)) return Number(value);
    const digits = value.replace(/[零〇一二两三四五六七八九]/gu, c =>
      c === "〇" ? "0" : c === "两" ? "2" : String("零一二三四五六七八九".indexOf(c)));
    if (/^\d{1,3}$/.test(digits)) return Number(digits);
    const tens = /^([1-9]?)十([1-9]?)$/.exec(digits);
    return tens ? Number(tens[1] || 1) * 10 + Number(tens[2]) : 0;
  }

  const range = /(?:第|ep\.?)[0-9零〇一二两三四五六七八九十]+[集话話]?[-~～—至到、](?:第|ep\.?)?[0-9零〇一二两三四五六七八九十]+/u;
  // Title and selected episode must agree. A URL's ep ID is not an episode number.
  // Watch-list numbering is independent of the knowledge-pack unlock boundary.
  const longNumber = /第([0-9]{4})[集话話]/gu;
  const longEnglish = /(?:^|[^a-z0-9])(?:ep(?:isode)?[. ]*|s[0-9]{1,3}\s*e)([0-9]{4})(?![a-z0-9]|\.\d)/gu;
  function playback(title, selected = [], watch = false) {
    const text = normalize(title);
    const compact = text.replace(/\s+/gu, "");
    const candidates = new Set();
    let multi = range.test(compact);
    if (watch) {
      if ([title,...selected].some(s => /预告|預告|先导片|花絮|特别篇|特別篇|番外|(?:^|[^a-z])(?:ova|oad|sp|pv)(?![a-z])|第\s*\d+\.\d+\s*[集话話]/iu.test(normalize(s))))
        return {episode:0, conflict:true};
      for (const item of compact.matchAll(longNumber)) candidates.add(Number(item[1]));
      for (const item of text.matchAll(longEnglish)) candidates.add(Number(item[1]));
    }
    for (const match of compact.matchAll(numbered)) candidates.add(parseEpisode(match[1]));
    for (const match of text.matchAll(english)) candidates.add(Number(match[1]));
    for (const raw of selected) {
      const label = normalize(raw).trim();
      if (range.test(label.replace(/\s+/gu, "")) || /^\d+\s*[-~～—至到、]\s*\d/u.test(label)) multi = true;
      const item = /^(?:第\s*|ep(?:isode)?[. ]*)?(\d{1,3})(?:[集话話]|$|[\s:、-]|\.(?!\d))/u.exec(label);
      const extended = watch && /^(?:第\s*|ep(?:isode)?[. ]*)?(\d{4})(?:[集话話]|$|[\s:、-]|\.(?!\d))/u.exec(label);
      if (extended) candidates.add(Number(extended[1]));
      else if (item) candidates.add(Number(item[1]));
      else if (label.startsWith("第")) {
        const first = label.replace(/\s+/gu, "").matchAll(numbered).next().value;
        if (first?.index === 0) candidates.add(parseEpisode(first[1]));
      }
    }
    const conflict = candidates.size > 1 || multi;
    const episode = conflict ? 0 : candidates.values().next().value || 0;
    return {episode, conflict};
  }

  function seasonsOf(name) {
    const seasons = new Set();
    for (const m of name.matchAll(/第([0-9零〇一二两三四五六七八九十百]+)[季期]/gu)) {
      const n = parseEpisode(m[1]);
      if (n > 0) seasons.add(n);
    }
    for (const m of name.matchAll(/(?<![a-z0-9])(?:season|s)([0-9]+)(?![0-9])/gu)) {
      const n = Number(m[1]);
      if (n > 0) seasons.add(n);
    }
    return seasons;
  }

  function incompatible(name) {
    return /剧场版|劇場版|外传|外傳|新编集版|新編集版|总集篇|總集篇|合集|命运石之门0|steins;?gate0/u.test(name);
  }

  function match(title, entries) {
    const name = norm(title);
    if (incompatible(name)) return null;
    const titleSeasons = seasonsOf(name);
    if (titleSeasons.size > 1) return null;
    const titleSeason = titleSeasons.size === 1 ? titleSeasons.values().next().value : null;
    let best = 0, found = null;
    for (const p of entries) {
      const packSeasons = seasonsOf(norm([p.title, ...(p.aliases || [])].join(" ")));
      if (titleSeason != null && titleSeason !== 1 && !packSeasons.has(titleSeason)) continue;
      if (titleSeason === 1 && packSeasons.size > 0 && !packSeasons.has(1)) continue;
      for (const alias of [p.title,...(p.aliases || [])]) {
        const key = norm(alias);
        if (!key || !name.startsWith(key) || !titleStart.test(name.slice(key.length))) continue;
        if (key.length > best) { found = p; best = key.length; }
        else if (key.length === best && found !== p) found = null;
      }
    }
    return found;
  }

  /**
   * 在本地将追番片单与知识包目录按标题/关联标题匹配，去重并保留最远观看集数。
   */
  function matchWatchList(watchList, entries, sources = {}) {
    if (!Array.isArray(watchList) || !Array.isArray(entries) || !entries.length) return [];
    const byId = new Map();
    for (const row of watchList) {
      if (!row || typeof row !== "object") continue;
      const candidates = [row.title, sources?.[row.key]?.title].filter(Boolean);
      let matched = null;
      for (const name of candidates) {
        matched = match(name, entries);
        if (matched) break;
      }
      if (!matched) continue;
      let rawMax = 0;
      for (const ep of row.episodes || []) {
        if (Number.isInteger(ep?.number) && ep.number > rawMax) rawMax = ep.number;
      }
      const highestEp = Math.min(matched.episodes, Math.max(0, rawMax));
      const prev = byId.get(matched.id);
      if (!prev || highestEp > prev.highestEp) {
        byId.set(matched.id, {
          entry: matched,
          rowKey: row.key || "",
          rowTitle: row.title || matched.title,
          highestEp,
        });
      }
    }
    return Array.from(byId.values());
  }

  const api = {catalog, advance, latest, compare, upgrade, verify, refresh, fetchPack, merge, match, matchWatchList, playback, seed, validId};
  root.SpoilerHub = api;
  if (typeof module !== "undefined") module.exports = api;
})(globalThis);
