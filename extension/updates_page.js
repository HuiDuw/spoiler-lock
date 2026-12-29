"use strict";

const refreshing = new Set();
let checking = null;
let releaseTicket = 0;
function checkEpisodes({row,state,source}) {
  releaseTicket++;
  checking = {row,id:source?.id || 0,before:JSON.stringify([state.confirmed || [],state.skipped || []])};
  $("confirmed").value = WatchUpdates.ranges(state.confirmed || []);
  $("skipped").value = WatchUpdates.ranges(state.skipped || []);
  $("checkName").textContent = row.title;
  $("playedList").textContent = "本机已记录 "+WatchUpdates.ranges(row.episodes.map(e => e.number))+" 集，无需重复填写。"+
    (row.priorDone ? "另已手动补记第 "+WatchUpdates.ranges(row.priorDone)+" 集看完。" : "");
  $("checkError").textContent = "";
  $("saveCheck").disabled = false;
  $("releaseImport").hidden = !row.key.startsWith("ss:");
  $("fileHint").textContent = "仅接受本季 "+row.key+" 的 spoilerlock-releases-v1 JSON，导入后需保存。";
  if (!$("checkDialog").open) $("checkDialog").showModal();
}
$("cancelCheck").onclick = $("backCheck").onclick = () => $("checkDialog").close();
$("checkDialog").onclose = () => { checking = null; releaseTicket++; };
$("chooseRelease").onclick = () => $("releaseFile").click();
$("releaseFile").onchange = async () => {
  const file = $("releaseFile").files?.[0], context = checking;
  const ticket = ++releaseTicket;
  $("releaseFile").value = "";
  if (!file || !context) return;
  try {
    if (file.size > 2000000) throw Error("请选择 2 MB 以内的发布文件");
    const releases = WatchUpdates.releases(JSON.parse(await file.text()),context.row,Date.now());
    if (context !== checking || ticket !== releaseTicket) return;
    const existing = WatchUpdates.parseRanges($("confirmed").value,context.row.total || 9999);
    $("confirmed").value = WatchUpdates.ranges([...existing,...releases]);
    $("fileHint").textContent = "文件含 "+releases.length+" 集已发布正片，已合并到输入框。";
    $("checkError").textContent = "";
  } catch (err) {
    if (context === checking && ticket === releaseTicket)
      $("checkError").textContent = err instanceof SyntaxError ? "发布文件格式错误" : err.message;
  }
};
$("checkForm").onsubmit = async event => {
  event.preventDefault();
  const context = checking;
  if (!context || $("saveCheck").disabled) return;
  const {row,id,before} = context;
  $("saveCheck").disabled = true;
  try {
    await commit({type:"checkIn",key:row.key,id,before,confirmed:$("confirmed").value,skipped:$("skipped").value});
    if (checking === context) {
      $("checkDialog").close();
      notify("正片记录已保存，播放进度保持不变。");
    }
  } catch (err) {
    if (checking === context) $("checkError").textContent = err.message;
  } finally { $("saveCheck").disabled = false; }
};
async function changeSync(item,type) {
  const {row,source,state} = item;
  // 在权限弹窗前先加锁，防止双击或并发点击重复发起请求。
  if (refreshing.has(row.key)) return;
  const enabled = (type === "auto" || type === "alerts") && !state[type];
  refreshing.add(row.key);
  display();
  try {
    if (type === "alerts" && enabled && !await chrome.permissions.request({permissions:["notifications"]}))
      return notify("未获得通知权限，仍可在更新页查看变动。");
    if ((type === "refresh" || (type === "auto" && enabled)) &&
        !await chrome.permissions.request({origins:[AnimeCatalog.origin+"/*"]}))
      return notify("未获得 Bangumi 访问权限，已保留本地资料。");
    await commit({type,key:row.key,id:source?.id || 0,enabled,last:state.last});
    notify(type === "alerts" ? (enabled ? "自动刷新发现排期变动时将显示桌面通知。" : "已关闭变动通知。") :
      type === "auto" ? (enabled ? "已开启，首次检查将在约一分钟后开始。" : "已关闭定期刷新。") :
      type === "acknowledge" ? "变动已读，未看完的集数仍会保留。" : "已刷新《"+row.title+"》的放送资料。");
  } catch (err) { notify(err.message); }
  finally { refreshing.delete(row.key); display(); }
}
function actionButton(text,fn,disabled = false) {
  const button = node("button",text);
  button.onclick = fn;
  button.disabled = disabled;
  return button;
}
function updateCard(item) {
  const {row,state,source,added,unseen,changes,batches,due,gap} = item;
  const paused = Boolean(item.paused || statuses?.[row.key]);
  const box = node("section","","updateCard");
  if (paused) box.dataset.paused = "true";
  const head = node("div","","row");
  const waiting = WatchShelf.pending(row);
  const pauseLabel = statuses?.[row.key] === "dropped" ? "已弃番 · 已静音" : "已搁置 · 已静音";
  const badge = node("span",paused ? pauseLabel : waiting ? "待看" : unseen.length ? "未看完 "+unseen.length+" 集" : "暂无待补集数","queueCount");
  head.append(node("h2",row.title),badge);
  box.append(head);
  if (added.length) box.append(node("p","核对新增 · 第 "+WatchUpdates.ranges(added)+" 集","news"));
  if (unseen.length) box.append(node("p","未看完 · 第 "+WatchUpdates.ranges(unseen)+" 集"));
  if (source) {
    const when = state.last ? new Date(state.last).toLocaleString("zh-CN",{hour12:false}) : source.checked;
    const stale = when && (Date.now()-(state.last || Date.parse(source.checked))) > 48*3600000;
    box.append(node("small",["Bangumi #"+source.id,when ? "上次核对 "+when : "尚未在线核对",
      state.auto && (paused ? "已暂停追番，暂不自动刷新" : stats(row).finished ? "已看完，暂停刷新" : "每 6 小时刷新"),stale && "资料可能过期"].filter(Boolean).join(" · ")));
    if (state.noticeFailed) box.append(node("p","变动通知发送失败，请核对系统通知设置。","syncError"));
    if (state.error) box.append(node("p",state.error,"syncError"));
    if (due.length) box.append(node("p","今天预计放送 · "+due.map(episodeText).join("、"),"news"));
    if (changes.length) {
      const details = node("details");
      details.open = changes.length <= 3;
      details.append(node("summary","排期变动 "+changes.length+" 条"));
      const plan = plans[row.key], today = dateKey(new Date());
      for (const change of changes) {
        const line = node("div",null,"row scheduleChange");
        line.append(node("span",change.kind+" · "+episodeText(change)+" · "+
          [change.from,change.day].filter(Boolean).join(" → ")));
        const proposal = WatchUpdates.proposal(source,state,plan,change,today);
        if (proposal) line.append(actionButton("核对改期",() =>
          openOccurrence(row,plan,proposal.from,proposal),refreshing.has(row.key)));
        else if (plan) {
          const a = node("a","查看日历");
          a.href = "#calendar/"+(change.day || change.from);
          line.append(a);
        }
        details.append(line);
      }
      box.append(details);
    }
    for (const [date,count] of batches.slice(0,3)) box.append(node("p",date+" 预计连更 "+count+" 集"));
    if (gap) box.append(node("p","近期周播间隔超过一周，可能停更或资料不全，请核对。","syncError"));
    if (plans[row.key] && (changes.length || gap))
      box.append(node("small","放送资料不会自动修改手动排期。标为已读只会清除变动提示。"));
  }
  const actions = node("div","","row updateActions");
  const busy = refreshing.has(row.key);
  if (source) {
    actions.append(actionButton(busy ? "处理中…" : "立即刷新",() => changeSync(item,"refresh"),busy));
    const auto = actionButton(state.auto ? "关闭自动刷新" : "开启自动刷新",() => changeSync(item,"auto"),busy);
    auto.setAttribute("aria-pressed",String(!!state.auto));
    actions.append(auto);
    if (state.auto) {
      const alerts = actionButton(state.alerts ? "关闭变动通知" : "开启变动通知",() => changeSync(item,"alerts"),busy);
      alerts.setAttribute("aria-pressed",String(!!state.alerts));
      actions.append(alerts);
    }
    if (Number.isInteger(source.media) && source.media > 0 && source.media < 1e9) {
      const link = node("a","去 B 站核对 ↗");
      link.href = "https://www.bilibili.com/bangumi/media/md"+source.media+"/";
      link.target = "_blank";
      link.rel = "noreferrer";
      actions.append(link);
    }
  } else actions.append(actionButton("关联资料",() => openCatalog(row)));
  if (!waiting) actions.append(actionButton("核对正片",() => checkEpisodes(item)));
  if (added.length || changes.length) actions.append(actionButton("标为已读",() => changeSync(item,"acknowledge"),busy));
  box.append(actions);
  return box;
}
$("onlyChanges").onclick = () => {
  $("onlyChanges").setAttribute("aria-pressed",String($("onlyChanges").getAttribute("aria-pressed") !== "true"));
  display();
};
function drawUpdates(report) {
  $("updateCounts").replaceChildren();
  for (const [label,n] of [["核对新增",report.added],["未看完",report.unseen],["排期变动",report.changes],["待看作品",report.pending]]) {
    const tile = node("div");
    tile.append(node("small",label),node("b",String(n)));
    $("updateCounts").append(tile);
  }
  const rank = i => i.paused ? -1 : (i.added.length+i.changes.length ? 4 : 0) + (i.due.length ? 2 : 0) + (i.unseen.length ? 1 : 0);
  const filter = $("onlyChanges").getAttribute("aria-pressed") === "true";
  const items = report.items.filter(i => !filter || (!i.paused && rank(i)>=4)).sort((a,b) => rank(b)-rank(a));
  $("updateCards").replaceChildren(...items.map(updateCard));
  if (!items.length) {
    const mutedChanges = filter && report.items.some(i => i.paused && (i.added.length || i.changes.length));
    $("updateCards").append(node("section",report.items.length
      ? (mutedChanges ? "目前没有未读变动（已搁置或弃番作品已静音）。" : "目前没有未读变动。")
      : "先在「我的追番」搜索作品，或从 B 站播放页加入追番。"));
  }
}
