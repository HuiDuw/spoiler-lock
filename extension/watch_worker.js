// Serialize list edits, reminder delivery and viewing ticks against the same local data.
const watchLock = task => navigator.locks.request("spoilerlock-watchlist",task);
const watchAlarm = "watch-calendar";
const noticePrefix = "watch-update-";
const canNotify = () => chrome.permissions.contains({permissions:["notifications"]});

async function reconcileWatch(revoked = false) {
  const {watchList,watchPlans,watchActivity,watchNoticeFailed,watchStatuses} = await chrome.storage.local.get({
    watchList:[],watchPlans:{},watchActivity:{},watchNoticeFailed:false,watchStatuses:{}
  });
  const now = Date.now(), today = new Date(now);
  const kept = WatchPlanner.recent(watchActivity,today);
  const patch = {};
  if (Object.keys(kept).length !== Object.keys(watchActivity).length) patch.watchActivity = kept;
  const enabled = Object.values(watchPlans).filter(p => p.notify);
  if (enabled.length && (revoked || !await canNotify())) {
    for (const p of enabled) p.notify = false;
    patch.watchPlans = watchPlans;
  }
  const activeRows = watchList.filter(r => !watchStatuses[r.key]);
  const {due,next} = WatchPlanner.reminders(activeRows,watchPlans,now);
  // Repair the one-shot alarm on worker start. Also expire old activity without opening the UI.
  const when = Object.keys(kept).length || Number.isFinite(next)
    ? Math.min(next,WatchPlanner.day(today,1).getTime()) : Infinity;
  const alarm = await chrome.alarms.get(watchAlarm);
  if (!Number.isFinite(when)) {
    if (alarm) await chrome.alarms.clear(watchAlarm);
  } else if (alarm?.scheduledTime !== when) await chrome.alarms.create(watchAlarm,{when});
  if (due.length) {
    const first = due[0];
    const message = due.slice(0,3).map(e => e.plan.time + " 《" + e.row.title + "》").join(" · ");
    try {
      await chrome.notifications.create(noticePrefix + first.due, {
        type:"basic",iconUrl:chrome.runtime.getURL("mark.png"),
        title:"追番日历 · " + due.length + " 部作品预计更新",
        message:message + (due.length > 3 ? " 等" : "") + "，点击查看排期。"
      });
      if (watchNoticeFailed) patch.watchNoticeFailed = false;
    } catch {
      patch.watchNoticeFailed = true;
    }
    // Consume failed attempts too, so a blocked system notification never becomes a retry storm.
    for (const e of due) e.plan.sent = e.at;
    patch.watchPlans = watchPlans;
  }
  if (Object.keys(patch).length) await chrome.storage.local.set(patch);
}

function openCalendar(id) {
  if (id.startsWith(noticePrefix)) chrome.tabs.create({url:chrome.runtime.getURL("shelf.html#calendar")});
  if (id.startsWith("watch-changes-")) chrome.tabs.create({url:chrome.runtime.getURL("shelf.html#updates")});
}
function bindNotices() {
  const clicks = chrome.notifications?.onClicked;
  if (clicks && !clicks.hasListener(openCalendar)) clicks.addListener(openCalendar);
}
function repairWatch(revoked = false) {
  return watchLock(() => reconcileWatch(revoked)).catch(err => console.warn("追番日历同步失败",err));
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
  const fromCenter = sender.url?.split("#")[0] === chrome.runtime.getURL("shelf.html");
  const player = sender.tab && sender.url?.startsWith("https://www.bilibili.com/");
  if (["join","track","view"].includes(action.type) ? !player : !fromCenter) return {ok:false};
  if (fromCenter && ["refresh","auto","alerts","checkIn","acknowledge"].includes(action.type))
    return WatchSync.action(action);
  return watchLock(async () => {
    const {type,key} = action;
    const {watchList} = await chrome.storage.local.get({watchList:[]});
    if (type === "batchAdd") {
      if (!fromCenter) return {ok:false};
      const items = Array.isArray(action.items) ? action.items : [];
      const {watchSources,watchNotes,watchStatuses} = await chrome.storage.local.get({watchSources:{},watchNotes:{},watchStatuses:{}});
      const existing = new Set(watchList.map(r => r.key));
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
          if (existing.has(pendingKey) || watchList.length + additions.length >= 100) {
            skipped++;
            continue;
          }
          existing.add(pendingKey);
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
          const score = Number.isInteger(raw?.score) && raw.score >= 1 && raw.score <= 10 ? raw.score : 0;
          const note = typeof raw?.note === "string"
            ? raw.note.normalize("NFKC").replace(/[\p{Cc}\p{Cf}]/gu, " ").trim().slice(0, 200)
            : "";
          if (score > 0 || note) {
            nextNotes[pendingKey] = { score, note, updatedAt: nowMs };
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
        await reconcileWatch();
        await WatchSync.schedule();
      }
      return {ok: true, added, skipped};
    }
    if (["join","track","edit","restore"].includes(type)) {
      if (type === "restore") {
        const {watchPlans,watchSources,watchUpdates,watchActivity,watchStatuses,watchNotes} = await chrome.storage.local.get({
          watchPlans:{},watchSources:{},watchUpdates:{},watchActivity:{},watchStatuses:{},watchNotes:{}
        });
        const now = Date.now();
        const bundle = WatchShelf.parseBundle(action.text,now);
        const existing = new Set(watchList.map(r => r.key));
        const addedRows = bundle.rows.filter(r => !existing.has(r.key));
        const nextList = WatchShelf.validate([...watchList,...addedRows]);
        const addedKeys = new Set(addedRows.map(r => r.key));
        const patch = {watchList:nextList};
        const nextPlans = {...watchPlans};
        const nextSources = {...watchSources};
        const nextUpdates = {...watchUpdates};
        const nextStatuses = {...watchStatuses};
        const nextNotes = {...watchNotes};
        const nextActivity = WatchPlanner.recent(watchActivity,new Date(now));
        let addedPlans = 0, addedSources = 0, addedUpdates = 0, addedActivityDays = 0, addedStatuses = 0, addedKeywords = 0, addedNotes = 0;

        for (const k of addedKeys) {
          if (Object.hasOwn(bundle.plans,k)) {
            nextPlans[k] = bundle.plans[k];
            addedPlans++;
          }
          if (Object.hasOwn(bundle.sources,k)) {
            nextSources[k] = bundle.sources[k];
            addedSources++;
          }
          if (Object.hasOwn(bundle.updates,k)) {
            nextUpdates[k] = bundle.updates[k];
            addedUpdates++;
          }
          if (Object.hasOwn(bundle.statuses || {},k)) {
            nextStatuses[k] = bundle.statuses[k];
            addedStatuses++;
          }
          if (bundle.notes && Object.hasOwn(bundle.notes,k)) {
            nextNotes[k] = bundle.notes[k];
            addedNotes++;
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

        const hasKeywordBundle = !!(
          bundle.keywords?.global?.length ||
          (bundle.keywords?.works && [...addedKeys].some(k => Object.hasOwn(bundle.keywords.works, k)))
        );
        if (hasKeywordBundle) {
          await navigator.locks.request("spoilerlock-keywords", async () => {
            const {customKeywords} = await chrome.storage.local.get({customKeywords:{global:[],works:{}}});
            const nextKeywords = {
              global: [...(customKeywords?.global || [])],
              works: {...(customKeywords?.works || {})},
            };
            for (const k of addedKeys) {
              if (bundle.keywords?.works && Object.hasOwn(bundle.keywords.works,k) && !Object.hasOwn(nextKeywords.works,k)) {
                nextKeywords.works[k] = [...bundle.keywords.works[k]];
                addedKeywords += bundle.keywords.works[k].length;
              }
            }
            const seenGlobal = new Set(nextKeywords.global.map(w => w.toLowerCase()));
            for (const w of bundle.keywords?.global || []) {
              const low = w.toLowerCase();
              if (!seenGlobal.has(low) && nextKeywords.global.length < 80) {
                seenGlobal.add(low);
                nextKeywords.global.push(w);
                addedKeywords++;
              }
            }
            if (addedKeywords) {
              await chrome.storage.local.set({customKeywords: nextKeywords});
            }
          });
        }

        if (addedRows.length) {
          await chrome.storage.local.set(patch);
          await reconcileWatch();
          await WatchSync.schedule();
        }
        return {
          ok:true,
          added:addedRows.length,
          details:{plans:addedPlans,sources:addedSources,updates:addedUpdates,activityDays:addedActivityDays,statuses:addedStatuses,keywords:addedKeywords,notes:addedNotes}
        };
      }
      const next = WatchShelf.update(watchList,action);
      if (type === "edit" && (action.score !== undefined || action.note !== undefined)) {
        const {watchNotes} = await chrome.storage.local.get({watchNotes:{}});
        const cleaned = WatchShelf.cleanNote({score: action.score ?? 0, note: action.note ?? "", updatedAt: Date.now()});
        const nextNotes = {...watchNotes};
        if (cleaned) nextNotes[key] = cleaned;
        else delete nextNotes[key];
        await chrome.storage.local.set({watchNotes:nextNotes});
      }
      let statusChanged = false;
      const statusVal = action.status;
      if (type === "edit" && statusVal !== undefined) {
        if (statusVal !== "" && !WatchShelf.validStatuses.has(statusVal)) throw Error("无效的追番状态");
        const {watchStatuses} = await chrome.storage.local.get({watchStatuses:{}});
        const prevStatus = watchStatuses[key] || "";
        if (statusVal !== prevStatus) {
          const nextStatuses = {...watchStatuses};
          if (statusVal) nextStatuses[key] = statusVal;
          else delete nextStatuses[key];
          await chrome.storage.local.set({watchStatuses:nextStatuses});
          statusChanged = true;
          if (statusVal && next !== watchList) {
            const editedRow = next.find(r => r.key === key);
            if (editedRow) editedRow.active = false;
          } else if (statusVal) {
            const targetRow = watchList.find(r => r.key === key);
            if (targetRow?.active) {
              const paused = watchList.map(r => r.key === key ? {...r, active:false} : r);
              await chrome.storage.local.set({watchList:paused});
            }
          }
        }
      }
      if (next !== watchList) {
        if (type === "edit" && action.total) {
          const {watchUpdates} = await chrome.storage.local.get({watchUpdates:{}});
          const total = next.find(r => r.key === key).total;
          if (total && watchUpdates[key]?.confirmed?.some(n => n > total))
            throw Error("总集数不能小于已核对的正片集号，请先在更新页调整");
        }
        await chrome.storage.local.set({watchList:next});
        if (type === "edit" || action.ended) {
          await reconcileWatch();
          await WatchSync.schedule();
        }
      } else if (statusChanged) {
        await reconcileWatch();
        await WatchSync.schedule();
      }
      return {ok:true,added:next.length-watchList.length};
    }
    const row = watchList.find(r => r.key === key);
    const {watchPlans,watchActivity,watchMeter} = await chrome.storage.local.get({
      watchPlans:{},watchActivity:{},watchMeter:false
    });
    const patch = {};
    const now = new Date();
    if (type === "view") {
      const {ms,date,token} = action;
      if (!watchMeter || token !== watchMeter || !row?.active ||
          !Number.isInteger(ms) || ms < 1 || ms > 20000 ||
          ![now,WatchPlanner.day(now,-1)].some(d => WatchPlanner.dateKey(d) === date)) return {ok:false};
      const first = !Object.keys(watchActivity).length;
      const activity = WatchPlanner.recent(watchActivity,now);
      const values = activity[date] ||= {};
      values[key] = (values[key] || 0) + ms;
      await chrome.storage.local.set({watchActivity:activity});
      if (first) await reconcileWatch();
      return {ok:true};
    }
    if (type === "bind" || type === "unbind" || type === "remove") {
      const {watchSources,watchStatuses,watchNotes} = await chrome.storage.local.get({watchSources:{},watchStatuses:{},watchNotes:{}});
      if (type === "bind") {
        const item = AnimeCatalog.source(action.source);
        const pendingKey = "bgm:"+item.id;
        const pending = watchList.find(r => r.key === pendingKey);
        if (action.from && !watchList.some(r => r.key === action.from)) throw Error("原记录已移除，请刷新");
        if (!row && key !== pendingKey) throw Error("作品已移除，请刷新");
        if (row && WatchShelf.pending(row) && pendingKey !== key) throw Error("请先移除旧的待看条目");
        if ((watchSources[key]?.id || 0) !== action.before) throw Error("绑定已变化，请重新打开");
        const next = row ? {...row} : {key,title:item.title,total:0,active:false,latest:0,episodes:[],policy:""};
        if (pending && pending !== row) {
          if (!action.merge) throw Error("片单已有待看条目，请重新核对");
          if (watchPlans[pendingKey] && !watchPlans[key]) watchPlans[key] = watchPlans[pendingKey];
          if (watchStatuses[pendingKey]) {
            if (!watchStatuses[key]) watchStatuses[key] = watchStatuses[pendingKey];
            delete watchStatuses[pendingKey];
            patch.watchStatuses = watchStatuses;
          }
          if (watchNotes[pendingKey]) {
            if (!watchNotes[key]) watchNotes[key] = watchNotes[pendingKey];
            delete watchNotes[pendingKey];
            patch.watchNotes = watchNotes;
          }
          delete watchPlans[pendingKey];
          delete watchSources[pendingKey];
          patch.watchPlans = watchPlans;
        }
        if (action.fillTotal && !next.total && !key.startsWith("pack:") &&
            item.eps >= WatchShelf.stats(next).highest) {
          const {watchUpdates} = await chrome.storage.local.get({watchUpdates:{}});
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
          delete watchPlans[key];
          if (Object.hasOwn(watchStatuses,key)) {
            delete watchStatuses[key];
            patch.watchStatuses = watchStatuses;
          }
          if (Object.hasOwn(watchNotes,key)) {
            delete watchNotes[key];
            patch.watchNotes = watchNotes;
          }
          await navigator.locks.request("spoilerlock-keywords", async () => {
            const {customKeywords} = await chrome.storage.local.get({customKeywords:{global:[],works:{}}});
            if (customKeywords?.works && Object.hasOwn(customKeywords.works,key)) {
              const nextWorks = {...customKeywords.works};
              delete nextWorks[key];
              await chrome.storage.local.set({customKeywords: {global: customKeywords.global || [], works: nextWorks}});
            }
          });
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
      if (JSON.stringify(action.before ?? null) !== JSON.stringify(watchPlans[key] ?? null))
        throw Error("排期已变化，请重新打开后核对");
      if (action.plan === null) delete watchPlans[key];
      else {
        const p = WatchPlanner.plan(action.plan,now.getTime(),watchPlans[key]);
        if (p.notify && !await canNotify()) throw Error("请允许通知，或取消勾选桌面提醒");
        watchPlans[key] = p;
      }
      patch.watchPlans = watchPlans;
      patch.watchNoticeFailed = false;
    } else throw Error("未知的追番操作");
    await chrome.storage.local.set(patch);
    await reconcileWatch();
    if (patch.watchSources) await WatchSync.schedule();
    return {ok:true};
  });
}
