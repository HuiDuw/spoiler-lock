// An unreadable watch list is never an empty one. Only select records from
// current storage. The rescue file is proof of a saved copy, not import data.
(function(root) {
  "use strict";
  const S = root.WatchShelf;
  const names = ["watchList","watchPlans","watchSources","watchUpdates","watchActivity",
    "watchStatuses","watchNotes","customKeywords","watchMoments"];
  const invalid = "本机片单无法完整读取。已暂停写入，请到「我的追番」核对记录。";
  const changed = "本机记录已变化，请刷新后重新保存副本。";
  function inspect(raw) {
    try { S.validate(raw); return null; } catch { /* Validate each work below. */ }
    const candidates = [], counts = new Map();
    const rows = Array.isArray(raw) ? raw : [];
    for (const [index,row] of rows.entries()) {
      if (typeof row?.key === "string") counts.set(row.key,(counts.get(row.key) || 0)+1);
      try { S.validate([row]); } catch { continue; }
      candidates.push({index,row});
    }
    for (const c of candidates) c.duplicate = counts.get(c.row.key) > 1;
    return {candidates,unreadable:rows.length-candidates.length,wrongType:!Array.isArray(raw)};
  }
  function copy(data) {
    const state = {};
    for (const name of names) if (Object.hasOwn(data,name)) state[name] = data[name];
    // Transient player hints and pending notification times stay on this device.
    const raw = state.watchUpdates;
    if (raw && typeof raw === "object") {
      state.watchUpdates = structuredClone(raw);
      for (const update of Object.values(state.watchUpdates)) {
        if (update && typeof update === "object") {
          delete update.nextLink;
          delete update.lengths;
          delete update.quietChangeAt;
        }
      }
    }
    return JSON.stringify({format:"spoilerlock-watchlist-recovery-v1",state});
  }
  async function fingerprint(text) {
    const digest = await crypto.subtle.digest("SHA-256",new TextEncoder().encode(text));
    return Array.from(new Uint8Array(digest),n=>n.toString(16).padStart(2,"0")).join("");
  }
  function selected(data,indices) {
    const report = inspect(data.watchList);
    if (!report) throw Error(changed);
    if (!Array.isArray(indices) || indices.length > 100) throw Error("每次最多保留 100 部作品。");
    if (!indices.length && report.candidates.length) throw Error("请选择要保留的记录。");
    const allowed = new Map(report.candidates.map(c=>[c.index,c.row]));
    const rows = indices.map((index,i)=>{
      if (!allowed.has(index) || (i && indices[i-1] >= index)) throw Error("选中的记录已变化。");
      return allowed.get(index);
    });
    if (new Set(rows.map(r=>r.key)).size !== rows.length) throw Error("同一作品请只保留一条记录。");
    return S.validate(rows);
  }
  function extract(data,indices) {
    const rows = selected(data,indices);
    // One malformed annotation must not block a viewer from recovering
    // every position. Its original value remains in their private copy.
    const notes = {}, moments = {}, keywords = {global:[],works:{}};
    let skipped = 0;
    try { keywords.global = S.cleanKeywords({global:data.customKeywords?.global}).global; }
    catch { skipped++; }
    for (const row of rows) {
      const {key} = row;
      try {
        const saved = S.cleanMoments(row,data.watchMoments?.[key]);
        if (saved.length) moments[key] = saved;
      } catch { skipped++; }
      try {
        const note = S.cleanNote(data.watchNotes?.[key]);
        if (note) notes[key] = note;
      } catch { skipped++; }
      try {
        const list = S.cleanKeywords({global:data.customKeywords?.works?.[key]}).global;
        if (list.length) keywords.works[key] = list;
      } catch { skipped++; }
    }
    const state = {rows,plans:data.watchPlans,sources:data.watchSources,updates:data.watchUpdates,
      activity:data.watchActivity,statuses:data.watchStatuses,notes,keywords,moments};
    const text = JSON.stringify(S.backupBundle(state));
    const clean = S.parseBundle(text);
    // Keyword groups may belong to untracked works. Recovery only rewrites
    // the watch fields. Keywords are still validated for the portable file.
    return {text,skipped,patch:{watchList:clean.rows,watchPlans:clean.plans,watchSources:clean.sources,
      watchUpdates:clean.updates,watchActivity:clean.activity,watchStatuses:clean.statuses,
      watchNotes:clean.notes,watchMoments:clean.moments || {}}};
  }
  async function recover(action) {
    const data = await chrome.storage.local.get(names);
    if (!Object.hasOwn(data,"watchList") || await fingerprint(copy(data)) !== action.before)
      throw Error(changed);
    // Rebuild under the watch and keyword locks, with the same strict validation
    // and opt-in defaults as a normal backup restore. Never write a supplied row.
    const {patch} = extract(data,action.indices);
    await chrome.storage.local.set(patch);
    return patch.watchList.length;
  }
  root.WatchRecovery = {names,invalid,inspect,copy,fingerprint,extract,recover};
})(globalThis);
