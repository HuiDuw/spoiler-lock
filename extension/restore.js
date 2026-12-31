// Review a private backup in the worker. Return titles, progress summaries
// and choices, never note text, keywords, watch URLs or episode subtitles.
(function(root) {
  "use strict";
  const S = root.WatchShelf;
  const normalize = title => title.normalize("NFKC").toLowerCase().replace(/\s+/gu,"");
  const independent = ep => ep.path.startsWith("/bangumi/play/ep") || ep.path.startsWith("/video/");
  const idOf = (row,sources) => S.pending(row) ? Number(row.key.slice(4)) : sources?.[row.key]?.id || 0;
  const skipped = (updates,key) => {
    const value = updates?.[key]?.skipped;
    if (value !== undefined && !Array.isArray(value)) throw Error("请先核对本机跳过的集号。");
    return value || [];
  };
  const fail = () => { throw Error("片单或所选项目已变化。请重新核对备份。"); };

  function inventory(rows,sources) {
    const ids = new Map(), paths = new Map(), titles = new Map();
    const mark = (map,k,key) => {
      if (map.has(k) && map.get(k) !== key) map.set(k,null);
      else map.set(k,key);
    };
    for (const row of rows) {
      const id = idOf(row,sources);
      if (id) mark(ids,id,row.key);
      mark(titles,normalize(row.title),row.key);
      for (const ep of row.episodes) if (independent(ep)) mark(paths,ep.path,row.key);
    }
    return {ids,paths,titles};
  }
  const other = (map,id,key) => map.has(id) && map.get(id) !== key;
  const duplicate = (inv,row,id) =>
    (id && other(inv.ids,id,row.key)) || row.episodes.some(ep=>independent(ep) && other(inv.paths,ep.path,row.key));
  function ambiguousPaths(row) {
    const paths = new Set();
    for (const ep of row.episodes) if (independent(ep)) {
      if (paths.has(ep.path)) return true;
      paths.add(ep.path);
    }
    return false;
  }

  function inspect(state,bundle) {
    const rows = state.watchList;
    const local = inventory(rows,state.watchSources), incoming = inventory(bundle.rows,bundle.sources);
    const byKey = new Map(rows.map(row=>[row.key,row]));
    // A leftover plan or old background refresh must never be reactivated by
    // attaching an unrelated backup to a previously deleted key.
    const metadata = [state.watchPlans,state.watchSources,state.watchNotes,state.watchUpdates,
      state.watchStatuses,state.watchMoments,...Object.values(state.watchActivity || {})];
    const linked = new Set(metadata.flatMap(map=>map && typeof map === "object" ? Object.keys(map) : []));
    function review(row) {
      const {key,title,episodes} = row, old = byKey.get(key);
      const id = idOf(row,bundle.sources);
      const base = {key,title,total:row.total,id};
      const skip = reason=>({...base,mode:"skip",reason});
      if (ambiguousPaths(row) || (old && ambiguousPaths(old))) return skip("同一播放地址对应不同集号");
      if (duplicate(local,row,id)) return skip("另一条本机记录已使用这部的条目编号或播放地址");
      const overlap = !!duplicate(incoming,row,id);
      const notes = bundle.moments?.[key] || [];
      if (!old) {
        if (linked.has(key)) return skip("本机仍有该作品的关联记录，请先核对");
        const similar = other(local.titles,normalize(title),key) || other(incoming.titles,normalize(title),key);
        return {...base,mode:"add",episodes:episodes.length,latest:row.latest,
          done:S.stats(row).completed,manual:row.priorDone?.length || 0,
          notes:notes.length,plan:!!bundle.plans?.[key],
          reason:overlap ? "与备份中的另一条记录共用编号或地址，只能选一条" : similar ? "存在同名作品，请核对版本后再选" : ""};
      }
      if (S.pending(old) || !episodes.length) return skip("本机已有这部待看");
      if (duplicate(local,old,idOf(old,state.watchSources))) return skip("本机多部作品共用编号或分集地址");
      if (overlap) return skip("备份中有多条记录共用编号或播放地址");
      if (state.watchStatuses?.[key] || bundle.statuses?.[key]) return skip("涉及搁置或弃番，保留本机记录");
      const oldId = idOf(old,state.watchSources);
      if (id && oldId && oldId !== id) return skip("关联的 Bangumi 编号不同");
      const limits = [row.total,old.total,bundle.sources?.[key]?.eps,state.watchSources?.[key]?.eps].filter(Boolean);
      if (new Set(limits).size > 1 || (limits.length && Math.max(S.stats(row).highest,S.stats(old).highest) > limits[0]))
        return skip("总集数或集序不一致");
      const saved = new Map(old.episodes.map(ep=>[ep.number,ep]));
      const paths = new Map(old.episodes.filter(independent).map(ep=>[ep.path,ep.number]));
      const reserved = new Set([...(old.priorDone || []),...skipped(state.watchUpdates,key),...skipped(bundle.updates,key)]);
      const missing = [];
      let shared = false;
      for (const ep of episodes) {
        const present = saved.get(ep.number);
        if (independent(ep)) {
          if (paths.has(ep.path) && paths.get(ep.path) !== ep.number) return skip("同一播放地址对应不同集号");
          paths.set(ep.path,ep.number);
          if (present && independent(present)) {
            if (present.path !== ep.path) return skip("相同集号的分集地址不一致");
            shared = true;
          }
        }
        if (!present && !reserved.has(ep.number) && independent(ep)) missing.push(ep);
      }
      if (!missing.length) return skip("本机已有，未找到可补入的独立分集");
      if (key.startsWith("title:") && !shared && !(id && id === oldId))
        return skip("仅有相同片名，无法确认是同一季");
      const numbers = missing.map(ep=>ep.number).sort((a,b)=>a-b);
      const extra = notes.filter(note=>numbers.includes(note.number));
      const savedNotes = state.watchMoments?.[key] || [];
      if (extra.length && (!Array.isArray(savedNotes) || savedNotes.length+extra.length > S.momentLimit))
        return skip("补入后便签超过上限，请先整理本机便签");
      return {...base,mode:"fill",numbers,localTitle:old.title,localId:oldId,latest:old.latest,
        done:missing.filter(ep=>ep.done).length,notes:extra.length};
    }
    return {items:bundle.rows.map(review),room:100-rows.length,globalCount:bundle.keywords?.global?.length || 0};
  }

  function apply(state,bundle,review,selection) {
    if (!Array.isArray(selection?.items) || typeof selection.global !== "boolean" ||
        (!selection.items.length && !(selection.global && review.globalCount))) fail();
    const chosen = new Map(selection.items.map(item=>[item?.key,item]));
    if (chosen.size !== selection.items.length) fail();
    const fresh = new Map(review.items.map(item=>[item.key,item]));
    for (const [key,item] of chosen) {
      const current = fresh.get(key);
      if (!current || current.mode === "skip" || JSON.stringify(current) !== JSON.stringify(item)) fail();
    }
    const added = bundle.rows.filter(row=>chosen.get(row.key)?.mode === "add");
    if (added.length > review.room) throw Error("片单最多 100 部，请减少所选的新作品。");
    const selected = inventory(added,bundle.sources);
    if (added.some(row=>duplicate(selected,row,idOf(row,bundle.sources)))) throw Error("同一编号或分集地址只能选一条。");
    const byKey = new Map(bundle.rows.map(row=>[row.key,row]));
    const moments = {};
    let count = 0, filled = 0;
    const rows = state.watchList.map(row=>{
      const key = row.key, pick = fresh.get(key);
      if (!chosen.has(key) || pick.mode !== "fill") return row;
      const chosenNumbers = new Set(pick.numbers);
      const incoming = byKey.get(key).episodes.filter(ep=>chosenNumbers.has(ep.number));
      // Append older evidence before local history. Never change the local
      // latest, autoplay, status, bindings, manual completions, or positions.
      const next = {...row,episodes:[...incoming,...row.episodes]};
      const notes = (bundle.moments?.[key] || []).filter(n=>chosenNumbers.has(n.number));
      if (notes.length) moments[key] = S.cleanMoments(next,[...(state.watchMoments?.[key] || []),...notes]);
      count += incoming.length;
      filled++;
      return next;
    });
    return {watchList:S.validate([...rows,...added]),added,filled,count,moments};
  }
  root.WatchRestore = {inspect,apply};
  if (typeof module !== "undefined" && module.exports) module.exports = root.WatchRestore;
})(globalThis);
