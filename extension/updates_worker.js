// One due subject per wake-up. Network waits must never hold the player bookmark lock.
const WatchSync = (() => {
  "use strict";
  const alarmName = "watch-subjects", minute = 60000, interval = 6*60*minute;
  const origins = [AnimeCatalog.origin+"/*"];
  const allowed = () => chrome.permissions.contains({origins});
  const read = () => chrome.storage.local.get({watchList:[],watchSources:{},watchUpdates:{},watchStatuses:{},watchRetryAt:0});
  const active = new Map();
  function targets(data) {
    return data.watchList.filter(row => !data.watchStatuses?.[row.key] && data.watchUpdates[row.key]?.auto &&
      data.watchSources[row.key] && !WatchShelf.stats(row).finished)
      .sort((a,b) => data.watchUpdates[a.key].next-data.watchUpdates[b.key].next);
  }
  async function revoke() {
    for (const controller of active.values()) controller.abort();
    const {watchUpdates} = await read();
    let changed = false;
    for (const state of Object.values(watchUpdates)) if (state.auto) {
      Object.assign(state,{auto:false,alerts:false,next:0,error:"联网权限已撤销"});
      changed = true;
    }
    if (changed) await chrome.storage.local.set({watchUpdates});
    await chrome.alarms.clear(alarmName);
  }
  async function schedule() {
    const data = await read();
    const due = targets(data)[0], alarm = await chrome.alarms.get(alarmName);
    if (!due) {
      if (alarm) await chrome.alarms.clear(alarmName);
      return;
    }
    if (!await allowed()) return revoke();
    const now = Date.now();
    const earliest = Math.max(data.watchRetryAt,data.watchUpdates[due.key].next || 0);
    // Repeated worker starts must not push an already imminent alarm into the future.
    if (alarm && alarm.scheduledTime >= now && alarm.scheduledTime >= earliest && alarm.scheduledTime <= Math.max(earliest,now+minute)) return;
    await chrome.alarms.create(alarmName,{when:Math.max(now+minute,earliest)});
  }
  function baseline(state,previous,item) {
    if (!state.baseline?.length) state.baseline = previous?.checked && previous.dates.length ?
      previous.dates : item.dates;
    state.last = Date.now();
    state.error = "";
    state.failures = 0;
    if (state.auto) state.next = state.last+interval;
  }
  async function binding(patch,sources,action) {
    const {watchUpdates,watchSources} = await read();
    const key = action.key, item = sources[key], previous = watchSources[key];
    const state = watchUpdates[key] || {};
    if (action.type === "remove") delete watchUpdates[key];
    else {
      // Platform confirmations belong to the player row, never to the remote subject.
      if (!item || previous?.id !== item.id) {
        for (const field of ["auto","alerts","last","next","baseline","error","failures","noticeFailed"]) delete state[field];
      }
      if (item?.checked && (!previous || JSON.stringify(previous.dates) !== JSON.stringify(item.dates) ||
          item.checked !== previous.checked)) baseline(state,previous?.id === item.id ? previous : null,item);
      watchUpdates[key] = state;
    }
    active.get(key)?.abort();
    if (item && key !== "bgm:"+item.id && action.merge) {
      active.get("bgm:"+item.id)?.abort();
      delete watchUpdates["bgm:"+item.id];
    }
    patch.watchUpdates = watchUpdates;
  }

  async function changesNotice(row,state,start,item) {
    if (!state.alerts || !state.auto || !start.checked || !start.dates.length) return;
    if (!await canNotify()) { state.alerts = false; return; }
    const today = WatchPlanner.dateKey(new Date());
    const {changes} = WatchUpdates.schedule(item,{baseline:start.dates},today);
    if (!changes.length) return;
    const kinds = [...new Set(changes.map(e => e.kind))].join("、");
    try {
      await chrome.notifications.create("watch-changes-"+item.id+"-"+state.last,{
        type:"basic",iconUrl:chrome.runtime.getURL("mark.png"),title:"Bangumi 排期变动",
        message:"《"+row.title+"》"+changes.length+" 条"+kinds+"，点击查看放送参考。"
      });
      state.noticeFailed = false;
    } catch { state.noticeFailed = true; }
  }
  async function refresh(key,id,automatic) {
    const task = new AbortController();
    const start = await watchLock(async () => {
      const data = await read();
      const row = data.watchList.find(r => r.key === key);
      const item = data.watchSources[key];
      if (!row || !item || item.id !== id) throw Error("关联已变更，请重新选择");
      if (automatic && (!data.watchUpdates[key]?.auto || WatchShelf.stats(row).finished ||
          Boolean(data.watchStatuses?.[key]) || data.watchUpdates[key].next > Date.now())) return;
      if (active.has(key)) throw Error("这部作品正在刷新");
      if (data.watchRetryAt > Date.now()) throw Error("请求受限，请稍后再试");
      if (!await allowed()) throw Error("请先允许访问 Bangumi");
      active.set(key,task);
      return item;
    });
    if (!start) return {ok:false};
    let item, failure;
    const timer = setTimeout(() => task.abort("timeout"),18000);
    try {
      item = await AnimeCatalog.details(start,WatchPlanner.dateKey(new Date()),task.signal);
    } catch (err) { failure = err; }
    finally { clearTimeout(timer); }

    try {
      return await watchLock(async () => {
        const data = await read();
        const {watchSources,watchUpdates} = data;
        const state = watchUpdates[key] ||= {};
        const row = data.watchList.find(r => r.key === key);
        if (!row || watchSources[key]?.id !== id || (task.signal.aborted && task.signal.reason !== "timeout") ||
            (automatic && (!state.auto || WatchShelf.stats(row).finished || Boolean(data.watchStatuses?.[key]))) || !await allowed())
          return {ok:false,error:"查询已取消"};
        const patch = {watchUpdates};
        if (failure) {
          state.failures = Math.min(6,(state.failures || 0)+1);
          state.error = failure.retryAt ? "请求受限，稍后重试" : "刷新失败，保留上次资料";
          if (failure.retryAt) patch.watchRetryAt = failure.retryAt;
          if (state.auto) state.next = Math.max(failure.retryAt || 0,
            Date.now()+Math.min(interval,15*minute*2**(state.failures-1)));
        } else {
          baseline(state,start,item);
          watchSources[key] = item;
          patch.watchSources = watchSources;
        }
        await chrome.storage.local.set(patch);
        // Persist the new snapshot before notifying so a restarted worker cannot replay it.
        if (!failure && automatic && state.alerts) {
          await changesNotice(row,state,start,item);
          await chrome.storage.local.set({watchUpdates});
        }
        await schedule();
        return {ok:!failure,error:state.error};
      });
    } finally { active.delete(key); }
  }
  async function action(input) {
    const {key,type,id} = input;
    if (type === "refresh") return refresh(key,id,false);
    return watchLock(async () => {
      const {watchList,watchSources,watchUpdates} = await read();
      const row = watchList.find(r => r.key === key), item = watchSources[key];
      if (!row || id !== (item?.id || 0)) throw Error("关联已变化，请重新打开");
      const state = watchUpdates[key] ||= {};
      if (type === "auto") {
        if (!item || typeof input.enabled !== "boolean") throw Error("请先补全作品资料");
        if (input.enabled && !await allowed()) throw Error("请先允许访问 Bangumi");
        if (!input.enabled) {
          active.get(key)?.abort();
          state.alerts = false;
          state.noticeFailed = false;
        }
        Object.assign(state,{auto:input.enabled,next:input.enabled ? Date.now()+minute : 0,error:""});
      } else if (type === "alerts") {
        if (!state.auto || !item) throw Error("请先开启自动刷新");
        if (input.enabled && !await canNotify()) throw Error("请先允许通知");
        state.alerts = input.enabled === true;
        state.noticeFailed = false;
      } else if (type === "checkIn") {
        if (WatchShelf.pending(row)) throw Error("请先关联播放记录");
        if (input.before !== JSON.stringify([state.confirmed || [],state.skipped || []]))
          throw Error("核对记录已变化，请重新打开");
        watchUpdates[key] = WatchUpdates.checkIn(row,state,input);
      } else if (type === "acknowledge") {
        if (input.last !== state.last) throw Error("资料刚刚刷新，请重新核对");
        state.baseline = item?.dates || [];
        state.added = [];
      }
      await chrome.storage.local.set({watchUpdates});
      await schedule();
      return {ok:true};
    });
  }
  async function run() {
    const data = await read(), due = targets(data)[0];
    try {
      if (due && data.watchRetryAt <= Date.now() && data.watchUpdates[due.key].next <= Date.now())
        await refresh(due.key,data.watchSources[due.key].id,true);
    } finally { await watchLock(schedule); }
  }
  const report = err => console.warn("追番资料刷新失败",err);
  chrome.alarms.onAlarm.addListener(alarm => {
    if (alarm.name === alarmName) run().catch(report);
  });
  chrome.permissions.onRemoved.addListener(change => {
    if (change.origins?.some(o => origins.includes(o))) watchLock(revoke).catch(report);
    if (change.permissions?.includes("notifications")) watchLock(async () => {
      const {watchUpdates} = await read();
      const enabled = Object.values(watchUpdates).filter(state => state.alerts);
      for (const state of enabled) state.alerts = false;
      if (enabled.length) await chrome.storage.local.set({watchUpdates});
    }).catch(report);
  });
  chrome.runtime.onStartup.addListener(() => watchLock(schedule).catch(report));
  watchLock(schedule).catch(report);
  return {action,binding,schedule};
})();
