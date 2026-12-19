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
  const equal = (a,b) => JSON.stringify(a) === JSON.stringify(b);
  function reference(item) {
    if (!Array.isArray(item) || item.length !== 4 || !validId(item[0]) ||
        !Number.isInteger(item[1]) || !labels[item[1]]) invalid();
    return S.cleanReference({status:labels[item[1]],episode:item[2],total:item[3]});
  }
  // Up to 100 compact tuples fit in one quota item. No partial generations or title text.
  function validate(snapshot) {
    if (snapshot?.v !== 1 || Object.keys(snapshot).length !== 3 ||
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
  function inventory({watchList,watchSources={},watchStatuses={},watchNotes={}}) {
    const byId = new Map();
    for (const row of S.validate(watchList)) {
      const id = S.pending(row) ? Number(row.key.slice(4)) : watchSources[row.key]?.id;
      if (!validId(id)) continue;
      const status = S.statusOf(row,watchStatuses);
      const item = [id,labels.indexOf(status),status === "done" ? row.total : row.latest,row.total];
      const old = S.cleanReference(watchNotes[row.key]?.reference);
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
    const current = inventory(state);
    const items = selected.map(({item,before}) => {
      const saved = current.get(item[0]);
      if (!saved || !equal(saved.before,before) || !equal(saved.item,item)) stale();
      return saved.item;
    });
    return validate({v:1,at,items});
  }
  function preview(state, incoming) {
    const current = inventory(state);
    const seen = new Set();
    return incoming.map(({item,source}) => {
      const ref = reference(item), id = item[0];
      if (source?.id !== id || seen.has(id)) invalid();
      seen.add(id);
      const saved = current.get(id);
      let kind = "new";
      if (saved === null) kind = "ambiguous";
      else if (saved) kind = equal(ref,saved.old) || (!saved.old && equal(item,saved.item)) ? "same" : "conflict";
      return {item,source,kind,saved,before:saved?.before ?? null,title:source.title};
    });
  }
  function apply(state, selected, now) {
    const changes = preview(state,selected);
    const watchList = [...state.watchList], watchNotes = {...state.watchNotes};
    const watchSources = {...state.watchSources}, watchStatuses = {...state.watchStatuses};
    let added = 0, updated = 0;
    for (const [i,{item,source,kind,saved,before}] of changes.entries()) {
      if (!equal(before,selected[i].before) || !["new","conflict"].includes(kind)) stale();
      const ref = reference(item), k = saved?.key || "bgm:"+item[0];
      if (saved) {
        updated++;
      } else {
        // Keep public identifying metadata, never imported summaries or episode names.
        const {id,title,original,start,media,weekly,end,eps} = source;
        const detail = C.source({id,title,original,start,media,weekly,end,eps});
        watchSources[k] = detail;
        watchList.push({key:k,title:detail.title,total:detail.eps || ref.total,active:false,
          latest:0,episodes:[],policy:""});
        if (S.validStatuses.has(ref.status)) watchStatuses[k] = ref.status;
        added++;
      }
      watchNotes[k] = S.cleanNote({...watchNotes[k],reference:ref,updatedAt:now});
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
    if (typeof text !== "string" || new TextEncoder().encode(text).length > maxFile) invalid();
    try { return validate(JSON.parse(text)); }
    catch { invalid(); }
  }
  const api = {key,maxFile,parseFile,reference,validate,outgoing,snapshotFor,preview,apply,fromSnapshot,equal};
  root.ShelfTransfer = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(globalThis);
