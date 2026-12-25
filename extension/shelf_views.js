"use strict";

const {day,weekday,dateKey} = WatchPlanner;
const md = date => (date.getMonth()+1) + "/" + date.getDate();
let updates = {}, sources = {}, plans = {}, activity = {}, statuses = {}, keywords = {global:[],works:{}}, notes = {}, hubPacks = {}, customPacks = {}, localRegistryPacks = [], offset = 0, selected = null, period = 7, original;
let currentDay = dateKey(new Date());
let seasonPreferences = WatchSeasons.preferences();

function display() {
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
  if (view === "#updates") drawUpdates(report);
  else if (view === "#season") globalThis.drawSeason?.();
  else if (view === "#queue") drawQueue(board,now);
  else if (view === "#calendar") drawWeek();
  else if (view === "#stats") drawStats();
  else if (view === "#library") renderLibrary(board);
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
function drawWeek() {
  const now = new Date();
  const start = day(now,7*offset - (now.getDay()+6)%7);
  const activeRows = rows.filter(r => !statuses[r.key]);
  const events = WatchPlanner.calendar(activeRows,plans,sources,start,7);
  $("addPlan").disabled = !rows.length;
  if ($("exportIcs")) {
    const hasScheduled = activeRows.some(r => Array.isArray(plans[r.key]?.days) && plans[r.key].days.length > 0 && !stats(r).finished);
    $("exportIcs").disabled = !hasScheduled;
  }
  $("dates").textContent = start.getFullYear()+" 年　"+md(start)+" – "+md(day(start,6));
  $("days").replaceChildren();
  for (let i = 0; i < 7; i++) {
    const date = day(start,i), key = dateKey(date);
    const n = new Set(events.filter(e => dateKey(e.date) === key).map(e => e.row.key)).size;
    const cell = node("button");
    const today = key === dateKey(now);
    if (today) cell.className = "today";
    cell.setAttribute("aria-pressed",String(selected === key));
    cell.append(node("span",today ? "今天" : weekday(date)),node("b",String(date.getDate())),
      node("small",n ? n+" 部" : "—",n ? "scheduled" : ""));
    cell.onclick = () => { selected = selected === key ? null : key; drawWeek(); };
    $("days").append(cell);
  }
  const visible = events.filter(e => !selected || selected === dateKey(e.date));
  $("allDays").hidden = !selected;
  $("agendaTitle").textContent = (selected ? "当日" : "全周")+"排期 · "+visible.length+" 次";
  $("agenda").replaceChildren();
  for (const {date,at,row,plan,record} of visible) {
    const line = node("div","","slot");
    const stamp = node("div");
    stamp.append(node("small",weekday(date)+" · "+md(date)),node("b",record ? "全天" : plan.time));
    const text = node("div");
    const status = at <= now ? "已到排期" : "预计更新";
    const description = record ? "Bangumi 放送参考 · "+episodeText(record)+" · 不提醒" :
      status+" · "+(!plan.notify ? "仅日历" : plan.lead ? "提前 "+plan.lead+" 分钟提醒" : "准时提醒");
    text.append(node("strong",row.title),node("small",description));
    const edit = node("button",record ? "排期" : "编辑");
    edit.onclick = () => openPlan(row);
    line.append(stamp,text,edit);
    $("agenda").append(line);
  }
  if (!visible.length) $("agenda").append(node("section",!rows.length ? "先在播放页加入追番，再来安排更新时间。" :
    selected ? "这天没有排期，可以选择其他日期。" : "暂无排期。点击「设置排期」为在看的作品选择每周更新日。"));
}
for (const [id,n] of [["prev",-1],["today",0],["next",1],["allDays",null]]) {
  $(id).onclick = () => { if (n !== null) offset = n ? offset+n : 0; selected = null; drawWeek(); };
}

function loadPlan() {
  original = plans[$("work").value] || null;
  const date = selected ? new Date(selected+"T12:00") : new Date();
  const hint = AnimeCatalog.suggestion(sources[$("work").value],dateKey(new Date()));
  $("planHint").hidden = !!original || !hint;
  $("planHint").textContent = hint?.next ? "下一次原始放送 "+hint.next.day+"，已选星期。请自行确认每周时间。" :
    "已按原始放送周期预填本机时间，请核对平台时间。";
  const p = original || {days:[(hint?.date || date).getDay()],time:hint ? hint.time : "20:00",notify:false,lead:0};
  $("weekdays").replaceChildren();
  for (const d of [1,2,3,4,5,6,0]) {
    const button = node("button","日一二三四五六"[d]);
    button.type = "button";
    button.value = d;
    button.setAttribute("aria-pressed",String(p.days.includes(d)));
    button.onclick = () => button.setAttribute("aria-pressed",String(button.getAttribute("aria-pressed") !== "true"));
    $("weekdays").append(button);
  }
  $("time").value = p.time;
  $("remind").checked = p.notify;
  $("lead").value = p.lead;
  $("leadBox").hidden = !p.notify;
  $("deletePlan").hidden = !original;
  $("planError").textContent = "";
}
function openPlan(row) {
  const statusNote = r => statuses[r.key] === "hold"
    ? "（已搁置，排期暂停）"
    : statuses[r.key] === "dropped"
      ? "（已弃番，排期暂停）"
      : stats(r).finished
        ? "（已看完，排期暂停）"
        : "";
  $("work").replaceChildren(...rows.map(r => new Option(r.title + statusNote(r), r.key)));
  $("work").value = row.key;
  loadPlan();
  $("schedule").showModal();
}
$("work").onchange = loadPlan;
$("remind").onchange = () => { $("leadBox").hidden = !$("remind").checked; };
$("addPlan").onclick = () => {
  if (!rows.length) return;
  openPlan(rows.find(r => !plans[r.key] && !stats(r).finished && !statuses[r.key]) || rows.find(r => !statuses[r.key]) || rows[0]);
};
$("cancelPlan").onclick = () => $("schedule").close();
async function submitPlan(remove) {
  const key = $("work").value, before = original;
  const days = [...$("weekdays").querySelectorAll('[aria-pressed="true"]')].map(b => Number(b.value));
  const plan = remove ? null : {days,time:$("time").value,notify:$("remind").checked,lead:Number($("lead").value)};
  if (plan && !days.length) return $("planError").textContent = "请至少选择一天。";
  $("savePlan").disabled = $("deletePlan").disabled = $("work").disabled = true;
  try {
    let denied = false;
    if (plan?.notify) {
      const granted = await chrome.permissions.request({permissions:["notifications"]}).catch(() => false);
      if (!granted) { plan.notify = false; denied = true; }
    }
    await commit({type:"plan",key,before,plan});
    $("schedule").close();
    selected = null;
    display();
    notify(denied ? "未取得通知权限，已保存排期，仅在日历显示。" :
      remove ? "已删除排期并停止提醒。" : "排期已保存到本机。");
  } catch (err) { $("planError").textContent = err.message; }
  finally { $("savePlan").disabled = $("deletePlan").disabled = $("work").disabled = false; }
}
$("planForm").onsubmit = event => { event.preventDefault(); submitPlan(false); };
$("deletePlan").onclick = () => { if (confirm("删除这部作品的每周排期并停止提醒？")) submitPlan(true); };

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
if ($("exportIcs")) {
  $("exportIcs").onclick = () => {
    try {
      const ics = WatchPlanner.exportIcs(rows, plans, statuses, new Date());
      if (!/BEGIN:VEVENT/.test(ics)) {
        notify("当前没有可导出的有效追番排期。");
        return;
      }
      const blob = new Blob([ics], {type:"text/calendar;charset=utf-8"});
      const a = node("a");
      a.href = URL.createObjectURL(blob);
      a.download = "spoilerlock-calendar.ics";
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 10000);
      notify("已导出标准 .ics 追番日历，可导入苹果/Google/Outlook 日历。");
    } catch (err) {
      notify("导出追番日历失败：" + (err?.message || "未知错误"));
    }
  };
}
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

const initial = {watchList:[],watchUpdates:{},watchSources:{},watchPlans:{},watchActivity:{},watchStatuses:{},customKeywords:{global:[],works:{}},watchNotes:{},hubPacks:{},customPacks:{},watchMeter:false,watchNoticeFailed:false,seasonPreferences:null};
function load(data) {
  try {
    if ("watchList" in data) rows = WatchShelf.validate(data.watchList);
    if ("watchUpdates" in data) updates = data.watchUpdates;
    if ("watchSources" in data) sources = data.watchSources;
    if ("watchPlans" in data) plans = data.watchPlans;
    if ("watchActivity" in data) activity = data.watchActivity;
    if ("watchStatuses" in data) statuses = data.watchStatuses;
    if ("customKeywords" in data) keywords = data.customKeywords || {global:[],works:{}};
    if ("watchNotes" in data) notes = data.watchNotes || {};
    if ("seasonPreferences" in data) seasonPreferences = WatchSeasons.preferences(data.seasonPreferences);
    if ("hubPacks" in data) hubPacks = data.hubPacks || {};
    if ("customPacks" in data) customPacks = data.customPacks || {};
    if ("watchMeter" in data) $("meter").checked = !!data.watchMeter;
    if ("watchNoticeFailed" in data) $("delivery").hidden = !data.watchNoticeFailed;
    if ("watchList" in data) globalThis.refreshAttach?.();
    display();
  } catch { notify("无法读取追番记录，请检查本地数据。"); }
}
fetch(chrome.runtime.getURL("assets/registry.json"))
  .then(r => r.json())
  .then(reg => {
    localRegistryPacks = reg.packs || [];
    if (!$("statsView").hidden) drawStats();
  })
  .catch(() => {});
chrome.storage.onChanged.addListener((changes,area) => {
  if (area !== "local") return;
  const data = {};
  for (const key in initial) if (changes[key]) data[key] = changes[key].newValue ?? initial[key];
  if (Object.keys(data).length) load(data);
});
chrome.storage.local.get(initial).then(load);
function refreshDate() {
  const today = dateKey(new Date());
  if (today !== currentDay) { currentDay = today; selected = null; display(); }
  else if (!$("calendarView").hidden) drawWeek();
}
window.addEventListener("focus",refreshDate);
document.addEventListener("visibilitychange", () => { if (!document.hidden) refreshDate(); });
setInterval(() => { if (!document.hidden) refreshDate(); }, 60000);
