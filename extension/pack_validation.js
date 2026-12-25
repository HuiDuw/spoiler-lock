/** Validate before modifying storage. Keep missing timestamps distinct from zero. */
function validatePack(pack) {
  const check = (condition, label) => {
    if (!condition) throw new Error("知识包无效：" + label);
  };
  // 拒绝 C0 控制字符（保留 \t/\n/\r）、DEL 及双向覆写字符，防止隐蔽文本欺骗。
  const ctrlChar = /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f\u202a-\u202e\u2066-\u2069]/;
  const plainObject = v => v != null && typeof v === "object" && !Array.isArray(v);
  const text = s => typeof s === "string" && !!s.trim() && !ctrlChar.test(s);
  const optText = s => s === undefined || (typeof s === "string" && !ctrlChar.test(s));
  const ms = v => v === undefined || v === null || (Number.isInteger(v) && v >= 0 && v <= 2147483647);
  const array = (v, label) => {
    check(Array.isArray(v) && v.every(plainObject), label);
    return v;
  };
  const optArray = (v, label) => v === undefined ? [] : array(v, label);
  check(plainObject(pack) && text(pack.pack_id) && /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(pack.pack_id)
    && !["generic", "constructor", "prototype"].includes(pack.pack_id), "pack_id");
  check(text(pack.title) && Number.isSafeInteger(pack.total_episodes) && pack.total_episodes > 0
    && Number.isSafeInteger(pack.total_episodes + 1), "标题或集数");
  check(optText(pack.description), "作品简介");
  const packAliases = pack.aliases === undefined ? [] : pack.aliases;
  check(Array.isArray(packAliases) && packAliases.every(text), "作品别名");
  const when = (ep, time, limit = pack.total_episodes) => {
    check(Number.isInteger(ep) && ep >= 1 && ep <= limit && ms(time), "集数或毫秒越界");
    return [ep, time ?? Infinity];
  };
  const point = item => when(item.revealed_at_ep, item.revealed_at_ms);
  const later = (a, b) => a[0] > b[0] || (a[0] === b[0] && a[1] > b[1]);
  const ids = rows => {
    const seen = new Set();
    for (const row of rows) {
      check(text(row.id) && row.id === row.id.trim() && !seen.has(row.id), "重复或缺失 ID");
      seen.add(row.id);
    }
    return seen;
  };
  const entities = optArray(pack.entities, "实体");
  const names = ids(entities);
  const entityPoints = new Map();
  const terms = new Map();
  function register(term, at) {
    check(text(term), "空词条");
    const key = term.trim().toLowerCase();
    if (!terms.has(key) || later(terms.get(key), at)) terms.set(key, at);
  }
  for (const e of entities) {
    const entAt = point(e);
    check(["character", "organization", "concept"].includes(e.role_type === undefined ? "character" : e.role_type), "实体类型");
    entityPoints.set(e.id, entAt);
    register(e.name, entAt);
    for (const a of optArray(e.aliases, "实体别名")) {
      const alAt = point(a);
      check(!later(entAt, alAt), "实体别名早于本体登场");
      register(a.alias, alAt);
    }
    for (const p of optArray(e.profiles, "角色档案")) {
      check(text(p.summary), "空角色档案");
      check(!later(entAt, point(p)), "角色档案早于本体登场");
    }
  }
  const lexicon = optArray(pack.spoiler_lexicon, "词表");
  const key = value => value.normalize("NFKC").trim().toLowerCase();
  const inEdition = new Set([pack.title, ...packAliases, ...terms.keys()].map(key));
  for (const t of lexicon) {
    check(text(t.term), "空词条");
    check(optText(t.category), "词条类型");
    if (t.category !== "outside_edition") inEdition.add(key(t.term));
  }
  for (const t of lexicon) {
    check(t.entity_id == null || (typeof t.entity_id === "string" && names.has(t.entity_id)), "词表引用");
    if (t.category === "outside_edition") {
      check(t.revealed_at_ep === pack.total_episodes + 1 && t.revealed_at_ms == null &&
        t.entity_id == null, "本版未揭晓词条不能绑定集内时刻或实体");
      check(!inEdition.has(key(t.term)), "本版未揭晓词条与作品、实体、别名或普通词条冲突");
      register(t.term, when(t.revealed_at_ep, null, pack.total_episodes + 1));
    } else register(t.term, point(t));
  }
  function audit(value, at) {
    check(text(value), "内容为空");
    const lower = value.toLowerCase();
    for (const [term, unlock] of terms) {
      if (!later(unlock, at) || !lower.includes(term)) continue;
      const esc = term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      const pat = (/^[a-z0-9_]/.test(term) ? "(?<![a-z0-9_])" : "") + esc + (/[a-z0-9_]$/.test(term) ? "(?![a-z0-9_])" : "");
      if (!new RegExp(pat).test(lower)) continue;
      throw new Error("发现提前揭晓的内容，请在工作台审核");
    }
  }
  for (const e of entities) for (const p of e.profiles ?? []) audit(p.summary, point(p));
  check(array(pack.facts, "事实").length, "没有事实");
  ids(pack.facts);
  for (const f of pack.facts) {
    const at = point(f);
    audit(f.summary, at);
    const tags = f.tags === undefined ? [] : f.tags;
    check(Array.isArray(tags), "标签");
    for (const tag of tags) audit(tag, at);
    const factEntityIds = f.entity_ids === undefined ? [] : f.entity_ids;
    check(Array.isArray(factEntityIds) && factEntityIds.every(id => typeof id === "string" && names.has(id)), "事实引用");
    check(factEntityIds.every(id => !later(entityPoints.get(id), at)), "事实引用尚未登场实体");
    if (f.entity_ids === undefined) f.entity_ids = [];
    evidence(f);
  }
  const edges = optArray(pack.edges, "关系");
  ids(edges);
  for (const e of edges) {
    check(typeof e.source === "string" && names.has(e.source) &&
      typeof e.target === "string" && names.has(e.target), "关系引用");
    const at = when(e.valid_from_ep, e.valid_from_ms);
    check(!later(entityPoints.get(e.source), at) && !later(entityPoints.get(e.target), at), "关系早于实体登场");
    if (e.valid_to_ep != null) check(!later(at, when(e.valid_to_ep, null)), "关系时间倒置");
    audit(e.relation, at);
    check(optText(e.evidence), "关系证据");
    if (e.evidence) audit(e.evidence, at);
  }
  const foreshadowings = optArray(pack.foreshadowings, "伏笔");
  ids(foreshadowings);
  for (const f of foreshadowings) {
    const start = when(f.planted_ep, f.planted_ms);
    const end = when(f.resolved_ep, f.resolved_ms, pack.total_episodes + 1);
    check(!later(start, end), "伏笔时间倒置");
    audit(f.title, start);
    audit(f.planted_desc, start);
    check(optText(f.resolved_desc), "伏笔回收描述");
    if (f.resolved_desc) audit(f.resolved_desc, end);
  }
  function evidence(f) {
    const ev = f.evidence;
    if (ev != null) {
      check(plainObject(ev), "证据结构");
      check(text(ev.source) && Array.isArray(ev.cue_ids) && ev.cue_ids.length &&
        ev.cue_ids.every(n => Number.isSafeInteger(n) && n >= 0), "证据编号");
      check(ms(ev.start_ms) && ms(ev.end_ms) && (ev.start_ms == null) === (ev.end_ms == null)
        && (ev.end_ms == null || ev.start_ms <= ev.end_ms)
        && (f.revealed_at_ms == null || (ev.end_ms != null && f.revealed_at_ms >= ev.end_ms)), "早于证据结束时间");
    }
  }
  const schemaVersion = pack.schema_version === undefined ? 1 : pack.schema_version;
  check([1,2].includes(schemaVersion), "不支持的知识包版本");
  const events = optArray(pack.events, "剧情事件");
  check(events.length <= 500 && (!events.length || schemaVersion === 2), "事件版本或数量");
  ids(events);
  for (const e of events) {
    const at = point(e);
    check(e.id.length <= 80 && ["identity","death","return","betrayal","alliance","plot"].includes(e.kind === undefined ? "plot" : e.kind), "事件类型");
    const eventEntityIds = e.entity_ids === undefined ? [] : e.entity_ids;
    check(Array.isArray(eventEntityIds) && eventEntityIds.every(id => typeof id === "string" && names.has(id)), "事件引用");
    check(eventEntityIds.every(id => !later(entityPoints.get(id), at)), "事件引用尚未登场实体");
    check(Array.isArray(e.groups) && e.groups.length >= 2 && e.groups.length <= 8 &&
      e.groups.every(g => Array.isArray(g) && g.length && g.length <= 16 &&
        g.every(t => text(t) && t.trim().length <= 80 && t.length <= 80)), "事件触发词");
    check(e.revealed_at_ms == null || e.evidence != null, "秒级事件缺少证据");
    evidence(e);
    if (e.evidence) check(new Set(e.evidence.cue_ids).size === e.evidence.cue_ids.length, "重复字幕编号");
  }
  return pack;
}
if (typeof module !== "undefined") module.exports = validatePack;
