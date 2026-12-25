// Only explicit Bangumi IDs establish identity. A transfer never creates a playback cursor.
(function(root) {
  "use strict";
  const S = root.WatchShelf, C = root.AnimeCatalog;
  const key = "watchShelfTransfer";
  const maxFile = 8192;
  const labels = ["","pending","done","watching","hold","dropped"];
  const validId = n => Number.isInteger(n) && n > 0 && n < 1e9;
  const invalid = () => { throw Error("片单快照格式不完整或版本不支持，请重新生成"); };
  const stale = () => { throw Error("片单或快照已变化，请重新预览"); };
  const isPlain = v => Boolean(v) && typeof v === "object" && !Array.isArray(v) &&
    (Object.getPrototypeOf(v) === Object.prototype || Object.getPrototypeOf(v) === null);
  const tooLarge = () => { throw Error("请选择片单同步导出的精简文件（上限 8 KiB）"); };
  // 按结构深度比较并忽略对象键顺序，避免同步存储/跨端序列化重排键名造成误判。
  function equal(a,b) {
    if (a === b) return true;
    if (!a || !b || typeof a !== "object" || typeof b !== "object") return false;
    if (Array.isArray(a) || Array.isArray(b)) {
      if (!Array.isArray(a) || !Array.isArray(b) || a.length !== b.length) return false;
      for (let i = 0; i < a.length; i++) if (!equal(a[i],b[i])) return false;
      return true;
    }
    const ka = Object.keys(a), kb = Object.keys(b);
    if (ka.length !== kb.length) return false;
    for (const k of ka) if (!Object.hasOwn(b,k) || !equal(a[k],b[k])) return false;
    return true;
  }
  function reference(item) {
    if (!Array.isArray(item) || item.length !== 4 || !validId(item[0]) ||
        !Number.isInteger(item[1]) || !labels[item[1]]) invalid();
    return S.cleanReference({status:labels[item[1]],episode:item[2],total:item[3]});
  }
  // Up to 100 compact tuples fit in one quota item. No partial generations or title text.
  function validate(snapshot) {
    if (!isPlain(snapshot) || !Object.hasOwn(snapshot,"v") || !Object.hasOwn(snapshot,"at") ||
        !Object.hasOwn(snapshot,"items") || snapshot.v !== 1 || Object.keys(snapshot).length !== 3 ||
        !Number.isSafeInteger(snapshot.at) || snapshot.at < 1 || snapshot.at > 8640000000000000 ||
        !Array.isArray(snapshot.items) || !snapshot.items.length || snapshot.items.length > 100) invalid();
    const ids = new Set();
    for (const item of snapshot.items) {
      reference(item);
      if (ids.has(item[0])) invalid();
      ids.add(item[0]);
    }
    return snapshot;
  }
  function inventory({watchList,watchSources,watchStatuses,watchNotes}) {
    const sources = isPlain(watchSources) ? watchSources : {};
    const statuses = isPlain(watchStatuses) ? watchStatuses : {};
    const notes = isPlain(watchNotes) ? watchNotes : {};
    const byId = new Map();
    for (const row of S.validate(watchList)) {
      const id = S.pending(row) ? Number(row.key.slice(4)) :
        (Object.hasOwn(sources,row.key) ? sources[row.key]?.id : undefined);
      if (!validId(id)) continue;
      const status = S.statusOf(row,statuses);
      const item = [id,labels.indexOf(status),status === "done" ? row.total : row.latest,row.total];
      const old = S.cleanReference(Object.hasOwn(notes,row.key) ? notes[row.key]?.reference : null);
      // Snapshot only the fields being compared. Unrelated note edits and playback ticks survive.
      const before = [row.key,row.title,item,old && [old.status,old.episode,old.total]];
      byId.set(id,byId.has(id) ? null : {item,old,before,title:row.title,key:row.key});
    }
    return byId;
  }
  function outgoing(state) {
    return [...inventory(state).values()].filter(Boolean);
  }
  function snapshotFor(state, selected, at) {
    if (!Array.isArray(selected) || !selected.length) invalid();
    const current = inventory(state);
    const items = selected.map(entry => {
      if (!entry || typeof entry !== "object") invalid();
      const {item,before} = entry;
      if (!Array.isArray(item)) invalid();
      const saved = current.get(item[0]);
      if (!saved || !equal(saved.before,before) || !equal(saved.item,item)) stale();
      return saved.item;
    });
    return validate({v:1,at,items});
  }
  function preview(state, incoming) {
    if (!Array.isArray(incoming)) invalid();
    const current = inventory(state);
    const seen = new Set();
    return incoming.map(entry => {
      if (!entry || typeof entry !== "object") invalid();
      const {item,source} = entry;
      const ref = reference(item), id = item[0];
      if (!source || typeof source !== "object" || source.id !== id || seen.has(id)) invalid();
      seen.add(id);
      const saved = current.get(id);
      let kind = "new";
      if (saved === null) kind = "ambiguous";
      else if (saved) kind = equal(ref,saved.old) || (!saved.old && equal(item,saved.item)) ? "same" : "conflict";
      return {item,source,kind,saved,before:saved?.before ?? null,title:source.title};
    });
  }
  function apply(state, selected, now) {
    if (!Array.isArray(selected) || !selected.length) invalid();
    const changes = preview(state,selected);
    const watchList = [...state.watchList], watchNotes = {...(isPlain(state.watchNotes) ? state.watchNotes : {})};
    const watchSources = {...(isPlain(state.watchSources) ? state.watchSources : {})};
    const watchStatuses = {...(isPlain(state.watchStatuses) ? state.watchStatuses : {})};
    let added = 0, updated = 0;
    for (const [i,{item,source,kind,saved,before}] of changes.entries()) {
      if (!equal(before,selected[i].before) || !["new","conflict"].includes(kind)) stale();
      const ref = reference(item), k = saved?.key || "bgm:"+item[0];
      if (saved) {
        updated++;
        watchNotes[k] = S.cleanNote({...watchNotes[k],reference:ref,updatedAt:now});
      } else {
        // Keep public identifying metadata, never imported summaries or episode names.
        const {id,title,original,start,media,weekly,end,eps} = source;
        const detail = C.source({id,title,original,start,media,weekly,end,eps});
        watchSources[k] = detail;
        watchList.push({key:k,title:detail.title,total:detail.eps || ref.total,active:false,
          latest:0,episodes:[],policy:""});
        if (S.validStatuses.has(ref.status)) watchStatuses[k] = ref.status;
        else delete watchStatuses[k];
        // 新增条目不继承可能残留的孤立评分或短评，只写入本次导入参考。
        watchNotes[k] = S.cleanNote({reference:ref,updatedAt:now});
        added++;
      }
    }
    const patch = {watchNotes};
    if (added) Object.assign(patch,{watchList:S.validate(watchList),watchSources,watchStatuses});
    return {patch,added,updated};
  }
  function fromSnapshot(snapshot,lookup) {
    return validate(snapshot).items.map(item => ({
      item,source:lookup(item[0]) || C.source({id:item[0],title:"Bangumi #"+item[0]})
    }));
  }
  function parseFile(text) {
    if (typeof text !== "string") invalid();
    // 先按字符数快速拦截超大输入，避免为大文件分配 UTF-8 编码缓冲区。
    if (text.length > maxFile || new TextEncoder().encode(text).length > maxFile) tooLarge();
    // 兼容 Windows 记事本/PowerShell 保存 UTF-8 时附加的单个 BOM。
    const raw = text.startsWith("\uFEFF") ? text.slice(1) : text;
    try { return validate(JSON.parse(raw)); }
    catch { invalid(); }
  }
  const api = {key,maxFile,parseFile,reference,validate,outgoing,snapshotFor,preview,apply,fromSnapshot,equal};
  root.ShelfTransfer = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(globalThis);
