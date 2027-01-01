"use strict";

const {day,weekday,dateKey} = WatchPlanner;
const md = date => (date.getMonth()+1) + "/" + date.getDate();
let updates = {}, sources = {}, plans = {}, activity = {}, statuses = {}, keywords = {global:[],works:{}}, notes = {}, hubPacks = {}, customPacks = {}, localRegistryPacks = [], period = 7;
let currentDay = dateKey(new Date());
let seasonPreferences = WatchSeasons.preferences();

// A playback tab can save progress while the user is navigating the shelf by
// keyboard. Restore the same action on the same work, never its old list index.
function preserveWorkFocus() {
  const active = document.activeElement;
  const line = active?.closest?.("#cards [data-work],.queueList [data-work]");
  if (!line || !active.matches("a,button,select")) return null;
  const list = line.parentElement, key = line.dataset.work;
  const label = active.tagName === "SELECT" ? active.getAttribute("aria-label") : active.textContent;
  return () => {
    if (active.isConnected || document.activeElement !== document.body) return;
    const updated = Array.from(list.children).find(child=>child.dataset.work === key);
    if (!updated) return;
    const replacement = Array.from(updated.querySelectorAll(active.tagName)).find(el=>
      active.tagName === "SELECT" ? el.getAttribute("aria-label") === label : el.textContent === label);
    if (!replacement || replacement.disabled) return;
    replacement.focus({preventScroll:true});
    const rect = replacement.getBoundingClientRect();
    if (rect.top < 0 || rect.bottom > innerHeight) replacement.scrollIntoView({block:"nearest"});
  };
}
function display() {
  if (!$("recovery").hidden) return;
  const route = location.hash.split("/")[0];
  const view = ["#calendar","#stats","#updates","#queue","#season","#sync","#assistant"].includes(route) ? route : "#library";
  for (const link of document.querySelectorAll(".views a")) {
    const active = link.hash === view;
    $(link.hash.slice(1)+"View").hidden = !active;
    if (active) link.setAttribute("aria-current","page");
    else link.removeAttribute("aria-current");
  }
  const now = new Date();
  const board = view === "#library" || view === "#queue"
    ? WatchUpdates.dashboard(rows,sources,updates,plans,statuses,now) : null;
  const report = board?.report || WatchUpdates.summary(rows,sources,updates,dateKey(now),statuses);
  $("updateDot").hidden = !report.changes && !report.added;
  const restore = preserveWorkFocus();
  if (view === "#updates") drawUpdates(report);
  else if (view === "#season") globalThis.drawSeason?.();
  else if (view === "#queue") drawQueue(board,now);
  else if (view === "#calendar") drawWeek();
  else if (view === "#stats") drawStats();
  else if (view === "#library") renderLibrary(board,now);
  restore?.();
}
window.addEventListener("hashchange",() => {
  if (location.hash.split("/")[0] !== "#queue") clearQueueFeedback();
  notify("");
  display();
});
function episodeText(record) {
  if (record.ep && record.sort && record.ep !== record.sort) return "季内第 "+record.ep+" 集 / 累计第 "+record.sort+" 集";
  return "第 "+(record.ep || record.sort)+" 集";
}
function duration(ms) {
  if (typeof ms !== "number" || !Number.isFinite(ms) || ms <= 0) return "0 分钟";
  const minutes = Math.floor(ms/60000);
  if (ms < 1000) return "不足 1 秒";
  if (!minutes) return Math.floor(ms/1000)+" 秒";
  return (minutes >= 60 ? Math.floor(minutes/60)+" 小时 " : "") + minutes%60+" 分钟";
}
function drawStats() {
  const {daily,total,active,ranking} = WatchPlanner.summary(rows,activity,new Date(),period);
  const all = rows.map(stats);
  $("metrics").replaceChildren();
  for (const [label,value] of [["近 "+period+" 天观看",duration(total)],["观看天数",active+" 天"],
      ["累计看完",all.reduce((n,row) => n+row.completed,0)+" 集"],
      ["看完作品",rows.filter((r,i) => WatchShelf.statusOf(r,statuses,all[i]) === "done").length+" 部"]]) {
    const cell = node("div");
    cell.append(node("small",label),node("b",value));
    $("metrics").append(cell);
  }
  $("range").textContent = md(daily[0].date)+" – "+md(daily.at(-1).date);
  $("plot").replaceChildren();
  $("axis").replaceChildren();
  const max = Math.max(1,...daily.map(d => d.ms));
  for (const {date,ms} of daily) {
    const bar = node("div");
    bar.style.height = Math.max(2,100*ms/max)+"%";
    bar.title = md(date)+" "+weekday(date)+" · "+duration(ms);
    bar.setAttribute("role","img");
    bar.setAttribute("aria-label",bar.title);
    if (ms) bar.className = "filled";
    $("plot").append(bar);
    if (period === 7) {
      bar.append(node("small",ms ? String(Math.floor(ms/60000) || "<1") : "–"));
      $("axis").append(node("small",weekday(date)));
    }
  }
  if (period === 30) for (const i of [0,7,14,21,29]) if (daily[i]) $("axis").append(node("small",md(daily[i].date)));
  $("rank").replaceChildren();
  if (!ranking.length) $("rank").append(node("p","这段时间还没有观看时长记录。","fine"));
  for (const [row,ms] of ranking) {
    const line = node("div","","row");
    line.append(node("strong",row.title),node("span",duration(ms)));
    $("rank").append(line);
  }
  if ($("hubCoverage")) {
    if (!rows.length || typeof SpoilerHub === "undefined" || !localRegistryPacks.length) {
      $("hubCoverage").hidden = true;
    } else {
      const activeRows = rows.filter(r => statuses[r.key] !== "dropped");
      const matched = SpoilerHub.matchWatchList(activeRows, localRegistryPacks, sources);
      const enabledCount = matched.filter(m =>
        m.entry.builtin || Object.hasOwn(hubPacks, m.entry.id) || Object.hasOwn(customPacks, m.entry.id)
      ).length;
      const pendingCount = matched.length - enabledCount;
      $("hubCoverage").hidden = false;
      $("hubCoverageText").textContent = matched.length
        ? `当前追番中有 ${matched.length} 部作品支持专属知识包（已启用 ${enabledCount} 部${pendingCount ? `，还有 ${pendingCount} 部可在知识包中心一键安装` : "，已全数启用"}）。`
        : "当前片单暂未匹配到专属知识包，播放页仍默认由离线 INT8 通用防剧透引擎保护。";
    }
  }
  $("clearTime").disabled = !Object.keys(activity).length;
}
function changePeriod(n) {
  period = n;
  $("seven").setAttribute("aria-pressed",String(n === 7));
  $("thirty").setAttribute("aria-pressed",String(n === 30));
  drawStats();
}
$("seven").onclick = () => changePeriod(7);
$("thirty").onclick = () => changePeriod(30);
$("meter").onchange = async () => {
  const enabled = $("meter").checked;
  try { await commit({type:"meter",enabled}); notify(enabled ? "已开始记录前台播放时长。" : "已暂停时长统计。"); }
  catch (err) { $("meter").checked = !enabled; notify(err.message); }
};
$("clearTime").onclick = async () => {
  if (!confirm("清空所有作品的观看时长？追番进度和排期会保留。")) return;
  try { await commit({type:"clearTime"}); notify("已清空观看时长。"); }
  catch (err) { notify(err.message); }
};
if ($("exportCard")) {
  let cardExporting = false;
  $("exportCard").onclick = () => {
    if (cardExporting) return;
    cardExporting = true;
    $("exportCard").disabled = true;
    const finish = () => {
      cardExporting = false;
      $("exportCard").disabled = false;
    };
    const triggerDownload = (href, onAfter) => {
      try {
        const a = node("a");
        a.href = href;
        a.download = "spoilerlock-watch-card.png";
        document.body.appendChild(a);
        a.click();
        a.remove();
        if (onAfter) onAfter();
        notify("已生成近 " + period + " 天高清追番战报卡（1080×1350 PNG）。");
      } catch (err) {
        if (onAfter) onAfter();
        notify("导出战报卡失败：" + (err?.message || "未知错误"));
      } finally {
        finish();
      }
    };
    try {
      const summary = WatchCard.buildSummary({rows, activity, notes, statuses, period, now: new Date()});
      const canvas = document.createElement("canvas");
      WatchCard.renderCanvas(canvas, summary);
      if (typeof canvas.toBlob === "function") {
        canvas.toBlob(blob => {
          if (!blob) {
            try {
              triggerDownload(canvas.toDataURL("image/png"));
            } catch (err) {
              notify("导出战报卡失败：" + (err?.message || "未知错误"));
              finish();
            }
            return;
          }
          const url = URL.createObjectURL(blob);
          triggerDownload(url, () => setTimeout(() => URL.revokeObjectURL(url), 10000));
        }, "image/png");
      } else {
        triggerDownload(canvas.toDataURL("image/png"));
      }
    } catch (err) {
      notify("生成战报卡失败：" + (err?.message || "未知错误"));
      finish();
    }
  };
}

const initial = {watchList:[],watchUpdates:{},watchSources:{},watchPlans:{},watchActivity:{},watchStatuses:{},customKeywords:{global:[],works:{}},watchNotes:{},hubPacks:{},customPacks:{},watchMeter:false,watchNoticeFailed:false,watchNoticePrefs:null,seasonPreferences:null};
const shelfMap = v=>v && typeof v === "object" && !Array.isArray(v) ? v : {};
function load(data) {
  try {
    // An unchanged note, plan or source won't be sent again by onChanged
    // after recovery. Keep the latest snapshot even while the list is locked.
    if ("watchUpdates" in data) updates = shelfMap(data.watchUpdates);
    if ("watchSources" in data) sources = shelfMap(data.watchSources);
    if ("watchPlans" in data) plans = shelfMap(data.watchPlans);
    if ("watchActivity" in data) activity = shelfMap(data.watchActivity);
    if ("watchStatuses" in data) statuses = shelfMap(data.watchStatuses);
    if ("customKeywords" in data) keywords = data.customKeywords || {global:[],works:{}};
    if ("watchNotes" in data) notes = shelfMap(data.watchNotes);
    if ("seasonPreferences" in data) seasonPreferences = WatchSeasons.preferences(data.seasonPreferences);
    if ("hubPacks" in data) hubPacks = shelfMap(data.hubPacks);
    if ("customPacks" in data) customPacks = shelfMap(data.customPacks);
    if ("watchMeter" in data) $("meter").checked = !!data.watchMeter;
    if ("watchNoticeFailed" in data) $("delivery").hidden = !data.watchNoticeFailed;
    if ("watchNoticePrefs" in data) loadNoticePrefs(data.watchNoticePrefs);
    if ("watchList" in data) {
      try {
        rows = WatchShelf.validate(data.watchList);
        ShelfRecovery.close();
      } catch {
        rows = [];
        ShelfRecovery.show(data.watchList);
        return;
      }
    }
    if (!$("recovery").hidden) return;
    if ("watchList" in data) globalThis.refreshAttach?.();
    const changed = Object.keys(data);
    if (changed.some(key=>["watchList","watchUpdates","watchSources","watchPlans","watchStatuses"].includes(key))) {
      display();
    } else if (changed.includes("watchNotes") && !$("libraryView").hidden) {
      display();
    } else if ((changed.includes("seasonPreferences") || changed.includes("watchNotes")) && !$("seasonView").hidden) {
      globalThis.drawSeason?.();
    } else if (!$("statsView").hidden && changed.some(key=>["watchActivity","watchNotes","hubPacks","customPacks"].includes(key))) {
      drawStats();
    }
  } catch { notify("无法读取追番记录，请检查本地数据。"); }
}
fetch(chrome.runtime.getURL("assets/registry.json"))
  .then(r => r.json())
  .then(reg => {
    localRegistryPacks = reg.packs || [];
    if (!$("statsView").hidden) drawStats();
  })
  .catch(() => {});
let initialChanges = {};
chrome.storage.onChanged.addListener((changes,area) => {
  if (area !== "local") return;
  const data = {};
  for (const key in initial) if (changes[key])
    data[key] = changes[key].newValue === undefined ? initial[key] : changes[key].newValue;
  if (initialChanges) Object.assign(initialChanges,data);
  else if (Object.keys(data).length) load(data);
});
chrome.storage.local.get(initial).then(data => {
  const current = {...data,...initialChanges};
  initialChanges = null;
  load(current);
  if ($("recovery").hidden) openPriorRoute();
}).catch(()=>{ initialChanges = null; ShelfRecovery.show(); });
function refreshDate() {
  if (!$("recovery").hidden) return;
  const today = dateKey(new Date());
  if (today !== currentDay) { currentDay = today; display(); }
  else if (!$("calendarView").hidden) drawWeek();
  else if (!$("libraryView").hidden) showNextPlan();
}
window.addEventListener("focus",refreshDate);
document.addEventListener("visibilitychange", () => { if (!document.hidden) refreshDate(); });
setInterval(() => { if (!document.hidden) refreshDate(); }, 60000);
