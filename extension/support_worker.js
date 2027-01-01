// All inputs stay in the worker. Each check emits one fixed status, never raw
// records, exception messages, timestamps, local addresses or browser identifiers.
const SupportWorker = (() => {
  "use strict";
  const fields = {watchList:[],watchStatuses:{},watchPlans:{},watchSources:{},watchUpdates:{},
    watchNoticeFailed:false,watchNoticePrefs:null,runMode:"standalone",apiBase:PREFERENCE_DEFAULTS.apiBase};
  const check = async fn => {
    try { return await fn(); }
    catch { return "unknown"; }
  };
  async function model() {
    await ensureStandaloneLoaded();
    if (!standaloneEngine.loaded) return "failed";
    const sample = [{id:"a",text:"这集画面好漂亮",video_time_sec:20}];
    // A harmless comment can exit the filter through a rule before inference.
    const {label,confidence} = standaloneEngine.predict(sample[0].text);
    if (!label || !Number.isFinite(confidence) || confidence < 0 || confidence > 1) return "failed";
    const {decisions} = standaloneEngine.filterBatchStandalone("generic",1,sample,{},false,0,true,"protect");
    return decisions?.length === 1 && typeof decisions[0].blocked === "boolean" ? "ready" : "failed";
  }
  async function quota() {
    const bytes = await chrome.storage.local.getBytesInUse(null), limit = chrome.storage.local.QUOTA_BYTES;
    if (!Number.isFinite(bytes) || !Number.isFinite(limit) || limit < 1) return "unknown";
    return bytes >= limit*.9 ? "high" : "ready";
  }
  async function checkPermissions() {
    if (!await canNotify()) return "permission";
    if (chrome.notifications?.getPermissionLevel &&
        await chrome.notifications.getPermissionLevel() === "denied") return "denied";
    return "ready";
  }
  function active(data) {
    return data.watchList.filter(r=>!data.watchStatuses[r.key] && !WatchShelf.stats(r).finished);
  }
  function noticeSchedule(data,now) {
    const rows = active(data);
    const prefs = WatchPlanner.noticePrefs(data.watchNoticePrefs);
    const reminders = WatchPlanner.reminders(rows,data.watchPlans,now,prefs);
    const held = changeQueue(rows,data.watchUpdates,data.watchSources,now,prefs);
    return {due:reminders.due.length + held.due.length,next:Math.min(reminders.next,held.next)};
  }
  async function calendar(data,now) {
    const optedIn = row=>data.watchPlans[row.key]?.notify === true || !!data.watchUpdates[row.key]?.quietChangeAt;
    const any = data.watchList.some(optedIn);
    if (!any) return "off";
    const rows = active(data);
    if (!rows.some(optedIn)) return "inactive";
    const level = await checkPermissions();
    if (level !== "ready") return level;
    const {due,next} = noticeSchedule(data,now);
    if (due) return "due";
    if (!Number.isFinite(next)) return data.watchNoticeFailed ? "failed" : "ended";
    const alarm = await chrome.alarms.get(watchAlarm);
    // A midnight maintenance alarm may precede the actual next reminder.
    if (!alarm || !Number.isFinite(alarm.scheduledTime) || alarm.scheduledTime < now-60000 ||
        alarm.scheduledTime > next+60000) return "missing";
    return data.watchNoticeFailed ? "failed" : "ready";
  }
  async function updates(data,now) {
    const rows = WatchSync.targets(data);
    if (!rows.length) return "off";
    if (!await chrome.permissions.contains({origins:[AnimeCatalog.origin+"/*"]})) return "permission";
    const states = rows.map(r=>data.watchUpdates[r.key]);
    const alarm = await chrome.alarms.get(WatchSync.alarmName);
    if (!alarm || !Number.isFinite(alarm.scheduledTime) || alarm.scheduledTime < now-60000) return "missing";
    if (states.some(s=>s.alerts) && await checkPermissions() !== "ready") return "notice";
    if (states.some(s=>s.error)) return "retry";
    return "ready";
  }
  async function read() {
    const data = await chrome.storage.local.get(fields);
    const valid = ["watchStatuses","watchPlans","watchSources","watchUpdates"].every(f=>isPlainObj(data[f]));
    try { WatchShelf.validate(data.watchList); }
    catch { return {data,list:"damaged"}; }
    return {data,list:!valid ? "metadata" : data.watchList.length ? "ready" : "empty"};
  }
  async function inspect() {
    const [loaded,space,engine] = await Promise.all([read().catch(()=>null),check(quota),check(model)]);
    if (!loaded) return {list:"unknown",calendar:"unknown",refresh:"unknown",local:"unknown",space,engine};
    const {list,data} = loaded, now = Date.now();
    const blocked = list === "damaged" || list === "metadata";
    const [reminder,refresh,local] = await Promise.all([
      blocked ? "blocked" : check(()=>calendar(data,now)),
      blocked ? "blocked" : check(()=>updates(data,now)),
      check(async()=>data.runMode === "standalone" ? "off" : !SpoilerLoopback.endpoint(data.apiBase) ?
        "invalid" : await SpoilerLoopback.allowed(data.apiBase) ? "allowed" : "permission")
    ]);
    return {list,calendar:reminder,refresh,local,space,engine};
  }
  async function repair() {
    // Only reschedule a task the user already enabled. Never request permissions,
    // trigger a refresh now or deliver a test notification.
    return watchLock(async()=>{
      const {list,data} = await read();
      if (list !== "ready") return;
      const now = Date.now();
      if (await calendar(data,now) === "missing") {
        const {next} = noticeSchedule(data,now);
        if (Number.isFinite(next)) {
          const when = Math.min(next,WatchPlanner.day(new Date(now),1).getTime());
          await chrome.alarms.create(watchAlarm,{when});
        }
      }
      if (await updates(data,now) === "missing") await WatchSync.schedule();
    });
  }
  return {inspect,repair};
})();
