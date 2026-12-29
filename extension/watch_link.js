// Match only a first-party episode and an unambiguous edition from the bundled catalog.
// The player receives one confirmation candidate, never the rest of the library or its notes.
(function(root) {
  "use strict";
  const name = s => typeof s === "string" ? s.normalize("NFKC").replace(/\s+/gu,"").toLowerCase() : "";
  const own = (map,key) => Boolean(map && Object.hasOwn(map,key));
  function editions(items) {
    const byName = new Map();
    for (const [id,titles] of items) {
      if (!Number.isInteger(id) || !Array.isArray(titles)) continue;
      for (const title of titles) {
        const normalized = name(title);
        if (!normalized) continue;
        if (!byName.has(normalized)) byName.set(normalized,id);
        else if (byName.get(normalized) !== id) byName.set(normalized,null);
      }
    }
    return byName;
  }
  function match(index,action,state) {
    const {watchList,watchSources,watchStatuses,watchUpdates} = state;
    if (!Array.isArray(watchList) || !action) return null;
    const {key,title,detected,number,total,path} = action;
    if (typeof key !== "string" || typeof path !== "string" ||
        !/^(?:ss:[1-9]\d{0,15}|title:.+|pack:[a-zA-Z0-9_-]{1,64})$/.test(key) ||
        !/^\/bangumi\/play\/(?:ep|ss)[1-9]\d{0,15}$/.test(path) ||
        (key.startsWith("ss:") && path !== "/bangumi/play/ss"+key.slice(3)) ||
        !Number.isInteger(number) || number <= 0 || number > WatchShelf.maxEpisode ||
        !Number.isInteger(total) || total < 0 || total > WatchShelf.maxEpisode) return null;
    const id = index.get(name(detected));
    if (!id || index.get(name(title)) !== id) return null;
    const from = "bgm:"+id, row = watchList.find(r=>r?.key === from);
    if (!row || watchStatuses?.[from] || watchStatuses?.[key]) return null;
    const source = watchSources?.[from];
    if (source && source.id !== id) return null;
    if (!source && index.get(name(row.title)) !== id) return null;
    if (watchList.some(r => r?.key === key || (r !== row && (watchSources?.[r?.key]?.id === id ||
        r?.episodes?.some(ep=>ep?.path === path))))) return null;
    const totals = new Set([total,row.total,source?.eps].filter(Boolean));
    const count = totals.values().next().value || 0;
    if (totals.size > 1 || (count && (count < number ||
        watchUpdates?.[from]?.confirmed?.some(n=>n > count))) || watchUpdates?.[from]?.skipped?.includes(number))
      return null;
    return {from,id,label:row.title,edition:source?.title || row.title,total:count};
  }
  // Replace the pending slot in the same write as the first real playback record. This
  // works even on a full 100-title shelf. Never invent an earlier episode or completion.
  function promote(state,action,candidate) {
    const {from,id,total,label} = candidate, {key} = action;
    const old = state.watchList.find(r=>r.key === from);
    if (!old || !WatchShelf.pending(old)) throw Error("待看记录已变化，请刷新后重试。");
    const watchList = WatchShelf.update(state.watchList.filter(r => r !== old),
      {...action,type:"join",title:label,total});
    const patch = {watchList};
    for (const field of ["watchSources","watchPlans","watchNotes","watchUpdates","watchStatuses"]) {
      const meta = state[field] || {};
      if (own(meta,key)) throw Error("已有同名记录，请到追番中心核对。");
      if (!own(meta,from) && field !== "watchSources") continue;
      const moved = {...meta};
      moved[key] = field === "watchSources" && !meta[from] ? AnimeCatalog.source({id,title:label}) : meta[from];
      delete moved[from];
      patch[field] = moved;
    }
    const activity = {...state.watchActivity};
    for (const [day,values] of Object.entries(activity)) {
      if (!own(values,from)) continue;
      if (own(values,key)) throw Error("观看时长有冲突，请到追番中心核对。");
      activity[day] = {...values,[key]:values[from]};
      delete activity[day][from];
      patch.watchActivity = activity;
    }
    return patch;
  }
  let cached;
  function catalog() {
    if (!cached) cached = fetch(chrome.runtime.getURL("assets/anime_index.json"))
      .then(res=>res.json()).then(data=>editions(data.items))
      .catch(err=>{cached=null;throw err;});
    return cached;
  }
  const api = {editions,match,promote,catalog};
  root.WatchLink = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(globalThis);
