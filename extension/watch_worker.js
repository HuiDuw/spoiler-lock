// Serialize list edits, reminder delivery and viewing ticks against the same local data.
const watchLock = task => navigator.locks.request("spoilerlock-watchlist",task);
const watchAlarm = "watch-calendar";
const noticePrefix = "watch-update-";
const maxDailyActivityMs = 86400000;
const isPlainObj = v => Boolean(v) && typeof v === "object" && !Array.isArray(v);
const asObj = v => isPlainObj(v) ? v : {};
const asArray = v => Array.isArray(v) ? v : [];
const hasOwn = (obj, key) => Object.hasOwn(obj, key);
const canNotify = async () => {
  if (!chrome.permissions?.contains) return false;
  return Boolean(await chrome.permissions.contains({permissions:["notifications"]}));
};

// 已落盘后的收尾同步不得在 watchLock 内重入加锁，也不得因闹钟/权限瞬时异常误报写入失败。
async function syncAfterWrite(withSchedule = false) {
  try { await reconcileWatch(); }
  catch (err) { console.warn("追番日历同步失败",err); }
  if (withSchedule) {
    try { await WatchSync.schedule(); }
    catch (err) { console.warn("追番资料刷新调度失败",err); }
  }
}

// A deferred change contains a timestamp only. Recheck the current binding
// and unread changes before notifying, so a correction or acknowledgement
// during quiet hours automatically cancels a stale alert.
function changeQueue(rows,updates,sources,now,prefs) {
  const eligible = new Map(rows.map(r=>[r.key,r]));
  const due = [], clear = [];
  let next = Infinity;
  for (const [key,state] of Object.entries(updates)) {
    const at = state?.quietChangeAt;
    if (at === undefined) continue;
    const row = eligible.get(key);
    const held = row && state.auto === true && state.alerts === true && prefs?.quiet &&
      Number.isSafeInteger(at) && at <= now && at >= prefs.since && !WatchShelf.stats(row).finished &&
      WatchUpdates.schedule(sources[key],state,WatchPlanner.dateKey(new Date(now))).changes.length;
    const when = held && WatchPlanner.notifyAt(at,prefs);
    if (when > now) { next = Math.min(next,when); continue; }
    clear.push(key);
    if (held && when > at && now-when <= 3600000 && WatchPlanner.notifyAt(now,prefs) === now) due.push(row);
  }
  return {due,clear,next};
}

async function reconcileWatch(revoked = false) {
  const raw = await chrome.storage.local.get({
    watchList:[],watchPlans:{},watchActivity:{},watchNoticeFailed:false,watchStatuses:{},
    watchUpdates:{},watchSources:{},watchNoticePrefs:null
  });
  // Keep permission revocation effective but never send reminders from a
  // broken list. The next successful recovery reconciles the alarm again.
  let watchList, readable = true;
  try { watchList = WatchShelf.validate(raw.watchList); }
  catch { watchList = []; readable = false; }
  const watchPlans = asObj(raw?.watchPlans);
  const watchActivity = asObj(raw?.watchActivity);
  const watchNoticeFailed = Boolean(raw?.watchNoticeFailed);
  const watchStatuses = asObj(raw?.watchStatuses);
  const now = Date.now(), today = new Date(now);
  const kept = WatchPlanner.recent(watchActivity,today);
  const patch = {};
  if (Object.keys(kept).length !== Object.keys(watchActivity).length) patch.watchActivity = kept;
  const enabled = Object.values(watchPlans).filter(p => p?.notify);
  const updates = asObj(raw.watchUpdates);
  const pending = Object.values(updates).some(v=>v?.quietChangeAt !== undefined);
  const permitted = !revoked && (enabled.length || pending) && await canNotify();
  if (enabled.length && !permitted) {
    for (const p of enabled) p.notify = false;
    patch.watchPlans = watchPlans;
  }
  const activeRows = watchList.filter(r => r && !(hasOwn(watchStatuses,r.key) && watchStatuses[r.key]));
  let prefs;
  try { prefs = WatchPlanner.noticePrefs(raw.watchNoticePrefs); }
  catch { patch.watchNoticeFailed = true; }
  const schedule = prefs ? WatchPlanner.reminders(activeRows,watchPlans,now,prefs) : {due:[],next:Infinity};
  const changes = changeQueue(permitted ? activeRows : [],readable ? updates : {},asObj(raw.watchSources),now,prefs);
  const {due} = schedule, next = Math.min(schedule.next,changes.next);
  // Repair the one-shot alarm on worker start. Also expire old activity without opening the UI.
  const when = Object.keys(kept).length || Number.isFinite(next)
    ? Math.min(next,WatchPlanner.day(today,1).getTime()) : Infinity;
  try {
    const alarm = await chrome.alarms.get(watchAlarm);
    if (!Number.isFinite(when)) {
      if (alarm) await chrome.alarms.clear(watchAlarm);
    } else if (!alarm || !Number.isFinite(alarm.scheduledTime) ||
        alarm.scheduledTime < now || Math.abs(alarm.scheduledTime - when) > 500) {
      await chrome.alarms.create(watchAlarm,{when});
    }
  } catch (err) {
    console.warn("追番日历闹钟同步失败",err);
  }
  if (changes.clear.length) {
    for (const key of changes.clear) delete updates[key].quietChangeAt;
    patch.watchUpdates = updates;
  }
  // Claim due reminders under the watch lock before talking to the OS. A
  // restarted worker must not replay a group after the notification was sent.
  if (due.length) {
    for (const e of due) e.plan.sent = Math.max(e.plan.sent || 0,e.at);
    patch.watchPlans = watchPlans;
  }
  if (Object.keys(patch).length) {
    try { await chrome.storage.local.set(patch); }
    catch (err) {
      // Nothing was presented. Retry within the one-hour grace period without
      // postponing any earlier scheduled alarm or spinning on a full disk.
      if (due.length || changes.due.length)
        await chrome.alarms.create(watchAlarm,{when:Math.min(when,now+5*60000)});
      throw err;
    }
  }
  const delivery = {};
  if (changes.due.length) {
    const group = changes.due;
    const detail = prefs.hideTitles ? "" : group.slice(0,3).map(row=>"《"+row.title+"》").join("、")+
      (group.length > 3 ? " 等" : "")+"，";
    let failed = false;
    try {
      await chrome.notifications.create("watch-changes-quiet-"+now,{
        type:"basic",iconUrl:chrome.runtime.getURL("mark.png"),
        title:"免打扰期间 · "+group.length+" 部作品排期变动",message:detail+"点击查看最新放送参考。"
      });
    } catch { failed = true; }
    for (const row of group) {
      if (!!updates[row.key].noticeFailed !== failed) {
        updates[row.key].noticeFailed = failed;
        delivery.watchUpdates = updates;
      }
    }
  }
  if (due.length) {
    // A late wakeup and an advance reminder can straddle midnight (or Sunday/Monday).
    // Keep one destination per group so every title in the notice is on the linked date.
    const byDate = new Map();
    for (const event of due) {
      const key = WatchPlanner.dateKey(event.date);
      if (!byDate.has(key)) byDate.set(key,[]);
      byDate.get(key).push(event);
    }
    let failed = false;
    for (const [date,group] of byDate) {
      const message = group.slice(0,3).map(e => (e.changed ? "改期 " : "") +
        (date === WatchPlanner.dateKey(today) ? "" : date.slice(5)+" ") +
        e.time + (prefs.hideTitles ? "" : " 《" + e.row.title + "》")).join(" · ");
      const delayed = group.some(e=>e.delivery > e.due);
      try {
        await chrome.notifications.create(noticePrefix + group[0].due + "/" + date, {
          type:"basic",iconUrl:chrome.runtime.getURL("mark.png"),
          title:(delayed ? "免打扰汇总" : "追番日历")+" · " + group.length + " 场预计更新",
          message:message + (group.length > 3 ? " 等" : "") + "，点击查看排期。"
        });
      } catch { failed = true; }
    }
    if (failed !== watchNoticeFailed) delivery.watchNoticeFailed = failed;
  }
  if (Object.keys(delivery).length) await chrome.storage.local.set(delivery);
}

function openCalendar(id) {
  if (typeof id !== "string") return;
  if (id.startsWith(noticePrefix)) {
    const date = id.split("/")[1];
    const suffix = WatchPlanner.validDay(date) ? "/"+date : "";
    chrome.tabs.create({url:chrome.runtime.getURL("shelf.html#calendar"+suffix)});
  }
  if (id.startsWith("watch-changes-")) chrome.tabs.create({url:chrome.runtime.getURL("shelf.html#updates")});
}
function bindNotices() {
  const clicks = chrome.notifications?.onClicked;
  if (clicks && !clicks.hasListener(openCalendar)) clicks.addListener(openCalendar);
}
function repairWatch(revoked = false) {
  return watchLock(() => reconcileWatch(revoked)).catch(err => console.warn("追番日历同步失败",err));
}

// Work-specific filters and shelf metadata must change keys atomically on both binding paths.
async function writeWithKeywords(patch,from,key) {
  await navigator.locks.request("spoilerlock-keywords",async () => {
    const {customKeywords} = await chrome.storage.local.get("customKeywords");
    const moved = WatchShelf.moveKeywords(customKeywords,from,key);
    if (moved) patch.customKeywords = moved;
    await chrome.storage.local.set(patch);
  });
}

async function savePlayback(patch,sender,action,previous,changed,save) {
  // The optional fields are assigned on a separate object. If adding them
  // fails (e.g. quota), retry the required position and metadata atomically.
  const withHints = {...patch};
  try { await updatePlayerHints(withHints,sender,action,previous); }
  catch { /* Keep the position and any already migrated metadata intact. */ }
  if (withHints.watchUpdates !== patch.watchUpdates) {
    try { await save(withHints); return true; }
    catch { /* Try only the essential data below. */ }
  }
  if (changed) await save(patch);
  return changed;
}
async function updatePlayerHints(patch,sender,action,previous) {
  const {key,path,number,nextLink,duration} = action;
  const row = patch.watchList.find(r=>r.key===key);
  if (!row?.active || row.latest !== number ||
      (!nextLink && !duration && (!previous || (previous.latest === number && WatchShelf.episode(previous)?.path === path)))) return;
  let watchUpdates = patch.watchUpdates;
  if (!watchUpdates) watchUpdates = asObj((await chrome.storage.local.get({watchUpdates:{}})).watchUpdates);
  const state = {...asObj(watchUpdates[key])};
  const trusted = sender.frameId === 0 && WatchShelf.pathFor(sender.url) === path;
  const lengths = trusted && duration && WatchUpdates.rememberLength(row,state,action);
  if (lengths) state.lengths = lengths;
  const now = Date.now();
  const link = trusted && nextLink && WatchUpdates.adjacent(row,state,now,nextLink);
  if (link && (link.path !== state.nextLink?.path || link.from !== state.nextLink?.from ||
      link.number !== state.nextLink?.number || !Number.isFinite(state.nextLink?.seen) ||
      Math.abs(now-state.nextLink.seen) >= 86400000)) {
    state.nextLink = link;
  } else if (state.nextLink && !WatchUpdates.adjacent(row,state,now)) {
    delete state.nextLink;
  } else if (!lengths) return;
  patch.watchUpdates = {...watchUpdates,[key]:state};
}
bindNotices();
chrome.permissions.onAdded.addListener(bindNotices);
chrome.permissions.onRemoved.addListener(change => {
  if (change.permissions?.includes("notifications")) repairWatch(true);
});
chrome.alarms.onAlarm.addListener(alarm => {
  if (alarm.name === watchAlarm) repairWatch();
});
chrome.runtime.onStartup.addListener(() => repairWatch());
repairWatch();

async function saveWatchList(sender, action) {
  if (!isPlainObj(sender) || !isPlainObj(action) || typeof action.type !== "string") return {ok:false};
  const fromCenter = sender.url?.split("#")[0] === chrome.runtime.getURL("shelf.html");
  const player = sender.tab && sender.url?.startsWith("https://www.bilibili.com/");
  if (["join","track","view","pendingMatch","joinPending"].includes(action.type) ? !player : !fromCenter)
    return {ok:false};
  if (["pendingMatch","joinPending"].includes(action.type) &&
      (sender.frameId > 0 || new URL(sender.url).pathname.replace(/\/$/,"") !== action.path))
    return {ok:false,error:"播放页已变化，请重新核对。"};
  if (fromCenter && ["refresh","auto","alerts","checkIn","acknowledge"].includes(action.type))
    return WatchSync.action(action);
  return watchLock(async () => {
    const {type,key} = action;
    if (type === "noticePrefs") {
      const {watchNoticePrefs:previous} = await chrome.storage.local.get({watchNoticePrefs:null});
      if (!ShelfTransfer.equal(action.before ?? null,previous ?? null))
        throw Error("提醒设置已在另一页修改，请重新打开核对。");
      if (!isPlainObj(action.prefs)) throw Error("请检查提醒设置。");
      let old;
      try { old = WatchPlanner.noticePrefs(previous); } catch { /* Permit repairing an invalid preference. */ }
      const prefs = WatchPlanner.noticePrefs({...action.prefs,since:0});
      const changed = !old || old.quiet !== prefs.quiet ||
        (prefs.quiet && (prefs.start !== old.start || prefs.end !== old.end));
      prefs.since = changed ? Date.now() : old.since;
      await chrome.storage.local.set({watchNoticePrefs:prefs});
      await syncAfterWrite();
      return {ok:true};
    }
    if (type === "seasonPreference" && fromCenter) {
      const {seasonPreferences} = await chrome.storage.local.get("seasonPreferences");
      const next = WatchSeasons.change(seasonPreferences, action);
      if (WatchSeasons.count(next)) await chrome.storage.local.set({seasonPreferences:next});
      else await chrome.storage.local.remove("seasonPreferences");
      return {ok:true};
    }
    if (type === "recover" && fromCenter) {
      const kept = await navigator.locks.request("spoilerlock-keywords",()=>WatchRecovery.recover(action));
      await syncAfterWrite(true);
      return {ok:true,kept};
    }
    const storedList = await chrome.storage.local.get({watchList:[]});
    let watchList;
    try { watchList = WatchShelf.validate(storedList.watchList); }
    catch { return {ok:false,error:WatchRecovery.invalid}; }
    if (type === "pendingMatch" || type === "joinPending") {
      const state = {watchList,...await chrome.storage.local.get({watchSources:{},watchUpdates:{},watchStatuses:{}})};
      const index = await WatchLink.catalog();
      const candidate = WatchLink.continuation(index,action,state) ||
        (watchList.some(WatchShelf.pending) ? WatchLink.match(index,action,state) : null);
      if (type === "pendingMatch") return {ok:true,candidate};
      if (!candidate || !ShelfTransfer.equal(candidate,action.before))
        throw Error(action.before?.kind === "continue" ? "进度已变化，请重新确认关联。" : "待看记录已变化，请重新确认关联。");
      if (candidate.kind === "continue") {
        const previous = watchList.find(r=>r.key === candidate.from);
        const patch = {watchList:WatchLink.connect(watchList,action,candidate)};
        await savePlayback(patch,sender,{...action,key:candidate.from},previous,true,p=>chrome.storage.local.set(p));
        return {ok:true,continued:true};
      }
      const extra = await chrome.storage.local.get({watchPlans:{},watchNotes:{},watchActivity:{}});
      const patch = WatchLink.promote({...state,...extra},action,candidate);
      await savePlayback(patch,sender,action,null,true,p=>writeWithKeywords(p,candidate.from,key));
      await syncAfterWrite(true);
      return {ok:true,linked:true};
    }
    if (type === "transfer" && fromCenter) return transferShelf(action,watchList);
    if (type === "batchAdd") {
      if (!fromCenter) return {ok:false};
      const items = Array.isArray(action.items) ? action.items : [];
      const rawDetails = await chrome.storage.local.get({watchSources:{},watchNotes:{},watchStatuses:{}});
      const watchSources = asObj(rawDetails?.watchSources);
      const watchNotes = asObj(rawDetails?.watchNotes);
      const watchStatuses = asObj(rawDetails?.watchStatuses);
      const existing = AnimeCatalog.trackedSubjects(watchList,watchSources);
      const additions = [];
      const nextSources = {...watchSources};
      const nextNotes = {...watchNotes};
      const nextStatuses = {...watchStatuses};
      const nowMs = Date.now();
      let notesChanged = false;
      let statusesChanged = false;
      let added = 0, skipped = 0;
      for (const raw of items.slice(0, 50)) {
        try {
          const item = AnimeCatalog.source(raw?.source || raw);
          const pendingKey = "bgm:" + item.id;
          if (existing.has(item.id) || watchList.length + additions.length >= 100) {
            skipped++;
            continue;
          }
          const reference = WatchShelf.cleanReference(raw?.reference);
          const entry = WatchShelf.cleanNote({score:raw?.score,note:raw?.note,updatedAt:nowMs,reference});
          existing.add(item.id);
          additions.push({
            key: pendingKey,
            title: item.title,
            total: item.eps || (Number.isInteger(raw?.totalHint) && raw.totalHint > 0 && raw.totalHint <= WatchShelf.maxEpisode ? raw.totalHint : 0),
            policy: "",
            active: false,
            latest: 0,
            episodes: [],
          });
          nextSources[pendingKey] = item;
          if (raw?.status === "hold" || raw?.status === "dropped") {
            nextStatuses[pendingKey] = raw.status;
            statusesChanged = true;
          }
          if (entry) {
            nextNotes[pendingKey] = entry;
            notesChanged = true;
          }
          added++;
        } catch {
          skipped++;
        }
      }
      if (added) {
        const nextList = WatchShelf.validate([...watchList, ...additions]);
        const patch = {watchList: nextList, watchSources: nextSources};
        if (notesChanged) patch.watchNotes = nextNotes;
        if (statusesChanged) patch.watchStatuses = nextStatuses;
        await chrome.storage.local.set(patch);
        await syncAfterWrite(true);
      }
      return {ok: true, added, skipped};
    }
    if (type === "moment" && fromCenter) {
      const row = watchList.find(r=>r.key === key);
      if (!row) throw Error("作品已移除，请重新选择。");
      const {watchUpdates,watchStatuses,watchMoments} = await chrome.storage.local.get({
        watchUpdates:{},watchStatuses:{},watchMoments:{}});
      if (!isPlainObj(watchMoments) || !isPlainObj(watchUpdates) || !isPlainObj(watchStatuses))
        throw Error("无法核对便签，请检查本机记录。");
      const next = WatchShelf.editMoment(row,watchUpdates[key],watchStatuses[key],watchMoments[key],action);
      if (next.length) watchMoments[key] = next;
      else delete watchMoments[key];
      await chrome.storage.local.set({watchMoments});
      return {ok:true};
    }
    if (type === "edit" || type === "completion") {
      const rawDetails = await chrome.storage.local.get({watchUpdates:{},watchStatuses:{},watchNotes:{}});
      const details = {
        watchUpdates: asObj(rawDetails?.watchUpdates),
        watchStatuses: asObj(rawDetails?.watchStatuses),
        watchNotes: asObj(rawDetails?.watchNotes),
      };
      let edit = action;
      if (type === "completion") {
        const row = watchList.find(r => r?.key === key);
        const ep = row && WatchShelf.episode(row,action.number);
        if (!ep || (hasOwn(details.watchStatuses,key) && details.watchStatuses[key]) ||
            (hasOwn(details.watchUpdates,key) && details.watchUpdates[key]?.skipped?.includes(ep.number)) ||
            !["path","at","peak","done"].every(field => ep[field] === action.before?.[field]))
          throw Error("播放记录已变化，请核对后重试");
        edit = {type:"edit",key,number:ep.number,before:{done:ep.done},done:!ep.done};
      }
      const patch = WatchShelf.editPatch({watchList,...details}, edit, Date.now());
      await chrome.storage.local.set(patch);
      await syncAfterWrite(true);
      return {ok:true};
    }
    if (["join","track","restore","previewRestore"].includes(type)) {
      if (type === "restore" || type === "previewRestore") {
        const restoreFields = {
          watchPlans:{},watchSources:{},watchUpdates:{},watchActivity:{},watchStatuses:{},watchNotes:{},watchMoments:{}
        };
        const rawRestore = await chrome.storage.local.get(restoreFields);
        const watchPlans = asObj(rawRestore?.watchPlans);
        const watchSources = asObj(rawRestore?.watchSources);
        const watchUpdates = asObj(rawRestore?.watchUpdates);
        const watchActivity = asObj(rawRestore?.watchActivity);
        const watchStatuses = asObj(rawRestore?.watchStatuses);
        const watchNotes = asObj(rawRestore?.watchNotes);
        const now = Date.now();
        const bundle = WatchShelf.parseBundle(action.text,now);
        // Older profiles can contain an explicit null in place of an absent
        // per-work map. Preserve that compatibility without discarding data.
        if (Object.keys(restoreFields).some(k=>rawRestore[k] != null && !isPlainObj(rawRestore[k])))
          throw Error("请先核对本机片单附加资料。");
        const state = {watchList,watchPlans,watchSources,watchUpdates,watchActivity,watchStatuses,watchNotes,
          watchMoments:asObj(rawRestore.watchMoments)};
        const review = WatchRestore.inspect(state,bundle);
        if (type === "previewRestore") return {ok:true,review};
        const selected = WatchRestore.apply(state,bundle,review,action.selection);
        const addedRows = selected.added;
        const addedKeys = new Set(addedRows.map(r => r.key));
        const patch = {watchList:selected.watchList};
        if (Object.keys(selected.moments).length) patch.watchMoments = {...state.watchMoments,...selected.moments};
        const nextPlans = {...watchPlans};
        const nextSources = {...watchSources};
        const nextUpdates = {...watchUpdates};
        const nextStatuses = {...watchStatuses};
        const nextNotes = {...watchNotes};
        const nextActivity = WatchPlanner.recent(watchActivity,new Date(now));
        let addedPlans = 0, addedSources = 0, addedUpdates = 0, addedActivityDays = 0, addedStatuses = 0, addedKeywords = 0, addedNotes = 0;

        for (const k of addedKeys) {
          if (hasOwn(bundle.plans,k)) {
            nextPlans[k] = bundle.plans[k];
            addedPlans++;
          }
          if (hasOwn(bundle.sources,k)) {
            nextSources[k] = bundle.sources[k];
            addedSources++;
          }
          if (hasOwn(bundle.updates,k)) {
            nextUpdates[k] = bundle.updates[k];
            addedUpdates++;
          }
          if (hasOwn(bundle.statuses || {},k)) {
            nextStatuses[k] = bundle.statuses[k];
            addedStatuses++;
          }
          if (bundle.notes && hasOwn(bundle.notes,k)) {
            nextNotes[k] = bundle.notes[k];
            addedNotes++;
          }
          if (hasOwn(bundle.moments || {},k)) {
            if (hasOwn(state.watchMoments,k))
              throw Error("本机已有此作品的便签，请先核对。");
            patch.watchMoments ||= {...state.watchMoments};
            patch.watchMoments[k] = bundle.moments[k];
          }
        }
        for (const [dateKey,values] of Object.entries(bundle.activity)) {
          let dayAdded = false;
          for (const [k,ms] of Object.entries(values)) {
            if (!addedKeys.has(k)) continue;
            nextActivity[dateKey] ||= {};
            nextActivity[dateKey][k] = ms;
            dayAdded = true;
          }
          if (dayAdded) addedActivityDays++;
        }
        if (addedPlans) patch.watchPlans = nextPlans;
        if (addedSources) patch.watchSources = nextSources;
        if (addedUpdates) patch.watchUpdates = nextUpdates;
        if (addedStatuses) patch.watchStatuses = nextStatuses;
        if (addedNotes) patch.watchNotes = nextNotes;
        if (addedActivityDays) patch.watchActivity = WatchPlanner.recent(nextActivity,new Date(now));

        const globalWords = action.selection.global ? bundle.keywords?.global || [] : [];
        const hasKeywordBundle = !!(
          globalWords.length ||
          (bundle.keywords?.works && [...addedKeys].some(k => hasOwn(bundle.keywords.works, k)))
        );
        if (hasKeywordBundle) {
          await navigator.locks.request("spoilerlock-keywords", async () => {
            const rawKw = await chrome.storage.local.get({customKeywords:{global:[],works:{}}});
            const customKeywords = asObj(rawKw?.customKeywords);
            const nextKeywords = {
              global: asArray(customKeywords.global).filter(w => typeof w === "string"),
              works: {...asObj(customKeywords.works)},
            };
            for (const k of addedKeys) {
              if (bundle.keywords?.works && hasOwn(bundle.keywords.works,k) && !hasOwn(nextKeywords.works,k)) {
                nextKeywords.works[k] = [...bundle.keywords.works[k]];
                addedKeywords += bundle.keywords.works[k].length;
              }
            }
            const seenGlobal = new Set(nextKeywords.global.map(w => w.toLowerCase()));
            for (const w of globalWords) {
              const low = w.toLowerCase();
              if (!seenGlobal.has(low) && nextKeywords.global.length < 80) {
                seenGlobal.add(low);
                nextKeywords.global.push(w);
                addedKeywords++;
              }
            }
            if (addedKeywords) patch.customKeywords = nextKeywords;
            if (addedRows.length || selected.filled || addedKeywords) await chrome.storage.local.set(patch);
          });
        } else if (addedRows.length || selected.filled) await chrome.storage.local.set(patch);

        if (addedRows.length || selected.filled) await syncAfterWrite(true);
        return {
          ok:true,
          added:addedRows.length,
          filled:selected.filled,episodes:selected.count,
          details:{plans:addedPlans,sources:addedSources,updates:addedUpdates,activityDays:addedActivityDays,statuses:addedStatuses,keywords:addedKeywords,notes:addedNotes}
        };
      }
      const previous = watchList.find(r=>r?.key===key);
      if (type === "track" && (!previous?.active ||
          action.before !== WatchShelf.bookmark(previous,action.number))) {
        return {ok:false,stale:true,error:"进度已变化，已保留较新的记录。要使用本页位置，请点「记录到这里」。"};
      }
      if (type === "join" && previous)
        return {ok:false,stale:true,error:"这部作品已在其他页面加入，请核对后再记录。"};
      const next = WatchShelf.update(watchList,action);
      const patch = {watchList:next};
      const wrote = await savePlayback(patch,sender,action,previous,next !== watchList,
        data=>chrome.storage.local.set(data));
      if (wrote && action.ended) await syncAfterWrite(true);
      return {ok:true,added:next.length-watchList.length};
    }
    const row = watchList.find(r => r?.key === key);
    const rawMeta = await chrome.storage.local.get({
      watchPlans:{},watchActivity:{},watchMeter:false
    });
    const watchPlans = asObj(rawMeta?.watchPlans);
    const watchActivity = asObj(rawMeta?.watchActivity);
    const watchMeter = rawMeta?.watchMeter || false;
    const patch = {};
    const now = new Date();
    let mergedFrom = "";
    if (type === "view") {
      const {ms,date,token} = action;
      if (!watchMeter || token !== watchMeter || !row?.active ||
          !Number.isInteger(ms) || ms < 1 || ms > 20000 ||
          ![now,WatchPlanner.day(now,-1)].some(d => WatchPlanner.dateKey(d) === date)) return {ok:false};
      const first = !Object.keys(watchActivity).length;
      const activity = WatchPlanner.recent(watchActivity,now);
      const values = activity[date] ||= {};
      const prev = Number.isInteger(values[key]) && values[key] > 0 ? values[key] : 0;
      values[key] = Math.min(maxDailyActivityMs, prev + ms);
      await chrome.storage.local.set({watchActivity:activity});
      if (first) await syncAfterWrite(false);
      return {ok:true};
    }
    if (type === "bind" || type === "unbind" || type === "remove") {
      const rawExtra = await chrome.storage.local.get({watchSources:{},watchStatuses:{},watchNotes:{}});
      const watchSources = asObj(rawExtra?.watchSources);
      const watchStatuses = asObj(rawExtra?.watchStatuses);
      const watchNotes = asObj(rawExtra?.watchNotes);
      if (type === "bind") {
        const item = AnimeCatalog.source(action.source);
        const pendingKey = "bgm:"+item.id;
        const pending = watchList.find(r => r?.key === pendingKey);
        if (!row && key === pendingKey && AnimeCatalog.trackedSubjects(watchList,watchSources).has(item.id))
          throw Error("这部作品已有播放记录，请在片单中查看对应资料。");
        if (action.from && !watchList.some(r => r?.key === action.from)) throw Error("原记录已移除，请刷新");
        if (!row && key !== pendingKey) throw Error("作品已移除，请刷新");
        if (row && WatchShelf.pending(row) && pendingKey !== key) throw Error("请先移除旧的待看条目");
        if ((watchSources[key]?.id || 0) !== action.before) throw Error("绑定已变化，请重新打开");
        const next = row ? {...row} : {key,title:item.title,total:0,active:false,latest:0,episodes:[],policy:""};
        if (pending && pending !== row) {
          if (!action.merge) throw Error("片单已有待看条目，请重新核对");
          mergedFrom = pendingKey;
          if (watchPlans[pendingKey] && !watchPlans[key]) watchPlans[key] = watchPlans[pendingKey];
          if (hasOwn(watchStatuses,pendingKey) && watchStatuses[pendingKey]) {
            if (!watchStatuses[key]) watchStatuses[key] = watchStatuses[pendingKey];
            delete watchStatuses[pendingKey];
            patch.watchStatuses = watchStatuses;
          }
          if (hasOwn(watchNotes,pendingKey) && watchNotes[pendingKey]) {
            const saved = watchNotes[key], pendingNote = watchNotes[pendingKey];
            watchNotes[key] = saved ? WatchShelf.cleanNote({
              score:saved.score || pendingNote.score,
              note:saved.note || pendingNote.note,
              reference:saved.reference || pendingNote.reference,
              updatedAt:Math.max(saved.updatedAt || 0,pendingNote.updatedAt || 0),
            }) : pendingNote;
            delete watchNotes[pendingKey];
            patch.watchNotes = watchNotes;
          }
          delete watchPlans[pendingKey];
          delete watchSources[pendingKey];
          patch.watchPlans = watchPlans;
        }
        if (hasOwn(watchStatuses,key) && watchStatuses[key]) next.active = false;
        if (action.fillTotal && !next.total && !key.startsWith("pack:") &&
            item.eps >= WatchShelf.stats(next).highest) {
          const rawUpdates = await chrome.storage.local.get({watchUpdates:{}});
          const watchUpdates = asObj(rawUpdates?.watchUpdates);
          if (watchUpdates[key]?.confirmed?.some(n => n > item.eps))
            throw Error("该季集数小于已核对的正片集号，请取消采用该季总集数");
          next.total = item.eps;
        }
        const list = watchList.filter(r => r !== pending || r === row).map(r => r === row ? next : r);
        if (!row) list.push(next);
        patch.watchList = WatchShelf.validate(list);
        watchSources[key] = item;
      } else {
        if (type === "unbind" && (!row || WatchShelf.pending(row) || watchSources[key]?.id !== action.before))
          throw Error("绑定已变化，请重新打开");
        delete watchSources[key];
        if (type === "remove") {
          patch.watchList = WatchShelf.update(watchList,action);
          const {watchMoments} = await chrome.storage.local.get({watchMoments:{}});
          if (isPlainObj(watchMoments) && hasOwn(watchMoments,key)) {
            delete watchMoments[key];
            patch.watchMoments = watchMoments;
          }
          delete watchPlans[key];
          if (hasOwn(watchStatuses,key)) {
            delete watchStatuses[key];
            patch.watchStatuses = watchStatuses;
          }
          if (hasOwn(watchNotes,key)) {
            delete watchNotes[key];
            patch.watchNotes = watchNotes;
          }
          patch.watchPlans = watchPlans;
          patch.watchActivity = WatchPlanner.recent(watchActivity,now,key);
        }
      }
      await WatchSync.binding(patch,watchSources,action);
      patch.watchSources = watchSources;
    } else if (type === "meter" || type === "clearTime") {
      // Rotate the token on clear so old player buffers cannot repopulate the chart.
      const enabled = type === "meter" ? action.enabled === true : !!watchMeter;
      patch.watchMeter = enabled ? crypto.randomUUID() : false;
      if (type === "clearTime") patch.watchActivity = {};
    } else if (type === "plan") {
      if (!row) throw Error("作品已移除，请重新选择");
      if (!ShelfTransfer.equal(action.before ?? null,watchPlans[key] ?? null))
        throw Error("排期已变化，请重新打开后核对");
      if (action.proposal != null) {
        // Refresh, acknowledgement or rebinding in another tab can invalidate an open dialog.
        const extra = await chrome.storage.local.get({watchSources:{},watchUpdates:{},watchStatuses:{}});
        const today = WatchPlanner.dateKey(now);
        const [item] = WatchUpdates.summary([row],extra.watchSources,extra.watchUpdates,today,extra.watchStatuses).items;
        if (!item.changes.some(change => ShelfTransfer.equal(action.proposal,
          WatchUpdates.proposal(item.source,item.state,watchPlans[key],change,today))))
          throw Error("放送资料或追番状态已变化，请关闭后重新核对。");
      }
      if (action.plan === null) delete watchPlans[key];
      else {
        const p = WatchPlanner.plan(action.plan,now.getTime(),watchPlans[key]);
        if (p.notify && !await canNotify()) throw Error("请允许通知，或取消勾选桌面提醒");
        watchPlans[key] = p;
      }
      patch.watchPlans = watchPlans;
      patch.watchNoticeFailed = false;
    } else throw Error("未知的追番操作");
    if (type === "remove") await writeWithKeywords(patch,key);
    else if (mergedFrom) await writeWithKeywords(patch,mergedFrom,key);
    else await chrome.storage.local.set(patch);
    await syncAfterWrite(Boolean(patch.watchSources));
    return {ok:true};
  });
}
