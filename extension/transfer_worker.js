// Invoked only by the shelf inside the watch-list lock. Sync storage is opt-in per action.
const transferAccess = chrome.storage.sync?.setAccessLevel?.({accessLevel:"TRUSTED_CONTEXTS"})
  .then(() => true,() => false);

async function transferShelf(action,watchList) {
  if (!action || typeof action !== "object") return {ok:false};
  const T = ShelfTransfer, sync = chrome.storage.sync, key = T.key;
  const {mode,selected} = action;
  const remote = async () => {
    if (!await transferAccess) throw Error("此浏览器的同步存储不可用，仍可导出本机备份");
    const data = await sync.get(key);
    return data && Object.hasOwn(data,key) ? (data[key] ?? null) : null;
  };
  if (mode === "read") return {ok:true,snapshot:await remote()};
  if (!["save","remove","import","collection","exportFile","importFile"].includes(mode)) return {ok:false};
  const checkSnapshot = async () => {
    const current = await remote();
    if (!T.equal(current,action.snapshot)) throw Error("同步快照已变化，请重新预览");
    return current;
  };
  if (mode === "remove") {
    if (await checkSnapshot() !== null) {
      try { await sync.remove(key); }
      catch { throw Error("清除同步快照失败，请稍后重试"); }
    }
    return {ok:true};
  }
  if (!Array.isArray(selected) || !selected.length || selected.length > (mode === "collection" ? 50 : 100) ||
      selected.some(row => !row || typeof row !== "object"))
    throw Error("请重新选择要同步的作品");
  const details = await chrome.storage.local.get({watchSources:{},watchStatuses:{},watchNotes:{}});
  const state = {watchList,...details};
  if (mode === "save" || mode === "exportFile") {
    const snapshot = T.snapshotFor(state,selected,Date.now());
    if (mode === "exportFile") return {ok:true,snapshot};
    if (!await transferAccess) throw Error("此浏览器的同步存储不可用，仍可导出精简片单");
    const bytes = key.length + new TextEncoder().encode(JSON.stringify(snapshot)).length;
    const [used,old] = await Promise.all([sync.getBytesInUse(null),sync.getBytesInUse(key)]);
    const itemQuota = Number.isFinite(sync.QUOTA_BYTES_PER_ITEM) ? sync.QUOTA_BYTES_PER_ITEM : T.maxFile;
    const totalQuota = Number.isFinite(sync.QUOTA_BYTES) ? sync.QUOTA_BYTES : 102400;
    const projected = Math.max(0,(Number(used) || 0) - (Number(old) || 0)) + bytes;
    if (bytes > itemQuota || projected > totalQuota)
      throw Error("同步空间不足，请减少选中的作品或使用本机备份");
    await checkSnapshot();
    try { await sync.set({[key]:snapshot}); }
    catch { throw Error("写入同步存储失败，请检查浏览器容量或稍后重试"); }
    return {ok:true,count:snapshot.items.length};
  }
  if (mode === "import" || mode === "importFile") {
    const snapshot = T.validate(mode === "importFile" ? action.snapshot : await checkSnapshot());
    if (selected.some(row => !snapshot.items.some(item => T.equal(item,row.item))))
      throw Error("所选条目与快照不符，请重新预览");
  }
  const {patch,added,updated} = T.apply(state,selected,Date.now());
  await chrome.storage.local.set(patch);
  return {ok:true,added,updated};
}
