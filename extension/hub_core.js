/** Shared catalog policy for the extension, player and CI. No executable content from the registry. */
(function(root) {
  const base = "https://raw.githubusercontent.com/HuiDuw/spoiler-lock/main/";
  const seed = "frieren_s1";
  const maxPack = 4 * 1024 * 1024;
  const validId = id => typeof id === "string" && /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(id)
    && !["generic", "constructor", "prototype"].includes(id);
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
    check(Number(res.headers.get("Content-Length")) <= limit, "文件超过大小上限");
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
    for (const [id, item] of Object.entries(stored.hubPacks || {})) {
      const original = local.packs.find(e => e.id === id && e.builtin);
      if (!original || compare(item.entry.version, original.version) > 0) result[id] = item.pack;
    }
    return {...result, ...stored.customPacks};
  }
  function match(title, entries) {
    const norm = s => s.normalize("NFKC").toLowerCase().replace(/[《》\s]/g,"");
    const name = norm(title);
    if (/第(?:[二三四五六七八九十2-9]|\d{2,})季|第二期|剧场版|外传|命运石之门0|steins;?gate0|(?:season|s)0?[2-9](?:\D|$)/i.test(name)) return null;
    let best = 0, found = null;
    for (const p of entries) {
      for (const alias of [p.title,...(p.aliases || [])]) {
        const key = norm(alias);
        if (!key || !name.startsWith(key) || !/^(?:$|第\d+[话集]|[-_:：【(]|ep\d)/i.test(name.slice(key.length))) continue;
        if (key.length > best) { found = p; best = key.length; }
        else if (key.length === best && found !== p) found = null;
      }
    }
    return found;
  }

  const api = {catalog, advance, latest, compare, upgrade, verify, refresh, fetchPack, merge, match, seed};
  root.SpoilerHub = api;
  if (typeof module !== "undefined") module.exports = api;
})(globalThis);
