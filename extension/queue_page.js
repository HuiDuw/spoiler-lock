"use strict";

// Keep the selected episode local to this view. It is never a new playback record.
const chosenEpisodes = new Map();
let queueFeedback = null;
let queueActionSeq = 0;
function clearQueueFeedback() {
  queueActionSeq++;
  queueFeedback = null;
  $("queueMessage").replaceChildren();
}
function queueLine(row,stamp) {
  const line = node("div","","queueLine");
  const label = node("div",stamp,"queueStamp");
  const text = node("div","","queueText");
  text.append(node("h3",row.title));
  const actions = node("div","","queueActions");
  line.append(label,text,actions);
  return {line,label,text,actions};
}
function queueLink(label,href) {
  const a = node("a",label);
  a.href = href;
  a.target = "_blank";
  a.rel = "noreferrer";
  return a;
}
function addSeasonLink(actions,row) {
  const media = sources[row.key]?.media;
  if (/^ss:[1-9]\d{0,15}$/.test(row.key)) {
    actions.append(queueLink("去 B 站选集 ↗","https://www.bilibili.com/bangumi/play/ss"+row.key.slice(3)));
  } else if (Number.isInteger(media) && media > 0 && media < 1e9) {
    actions.append(queueLink("去 B 站核对 ↗","https://www.bilibili.com/bangumi/media/md"+media+"/"));
  }
}

async function toggleCompletion(row,ep,button) {
  if (button.disabled) return;
  button.disabled = true;
  const ticket = ++queueActionSeq;
  const message = $("queueMessage");
  try {
    await commit({type:"completion",key:row.key,number:ep.number,before:ep});
    if (ticket !== queueActionSeq || $("queueView").hidden || statuses?.[row.key] ||
        !rows.some(r => r.key === row.key && r.title === row.title)) return;
    queueFeedback = {key:row.key,title:row.title,number:ep.number};
    message.textContent = `《${row.title}》第 ${ep.number} 集${ep.done ? "已恢复为未看完" : "已标记看完"}。`;
    if (!ep.done) {
      const undo = actionButton("撤销",() => toggleCompletion(row,{...ep,done:true},undo));
      message.append(undo);
      undo.focus({preventScroll:true});
    }
  } catch (err) {
    if (ticket === queueActionSeq && !$("queueView").hidden) message.textContent = err.message;
    if (button.isConnected) button.disabled = false;
  }
}

function resumeLine({row,episode:recommended,episodes}) {
  const {line,label,text,actions} = queueLine(row);
  let ep = episodes.find(e => e.number === chosenEpisodes.get(row.key)) || recommended;
  const detail = node("small");
  const go = queueLink("继续观看 ↗",link(ep));
  go.className = "queuePlay";
  const done = actionButton("标记看完",() => toggleCompletion(row,ep,done));
  text.append(detail);
  function show() {
    label.textContent = `第 ${ep.number} 集`;
    detail.textContent = `上次 ${clock(ep.at)} · 最远 ${clock(ep.peak)}` + (row.active ? "" : " · 记录已暂停");
    go.href = link(ep);
    done.title = `将《${row.title}》第 ${ep.number} 集标记看完`;
  }
  if (episodes.length > 1) {
    const select = node("select");
    select.setAttribute("aria-label",row.title+" 的未看完分集");
    select.replaceChildren(...episodes.map(e => new Option(`第 ${e.number} 集 · ${clock(e.at)}`,e.number)));
    select.value = ep.number;
    select.onchange = () => {
      const next = episodes.find(e => e.number === Number(select.value));
      if (!next) return;
      ep = next;
      chosenEpisodes.set(row.key,ep.number);
      show();
    };
    actions.append(select);
  }
  actions.append(actionButton("回顾",() => openWatchAssistant(row.key)),
    actionButton("管理",() => openEditor(row,ep.number)),done,go);
  show();
  return line;
}
function catchupLine({item,numbers}) {
  const {row} = item;
  const {line,text,actions} = queueLine(row,`${numbers.length} 集`);
  text.append(node("small",`第 ${WatchUpdates.ranges(numbers)} 集`));
  actions.append(actionButton("核对正片",() => checkEpisodes(item)));
  addSeasonLink(actions,row);
  return line;
}
function agendaLine({row,plan,time,movedFrom,records},now = new Date()) {
  const {line,text,actions} = queueLine(row,plan ? time : "全天");
  const description = movedFrom ? `本次改期 · 原定 ${movedFrom} ${plan.time}` : WatchPlanner.isOnce(plan) ? "单次 · 手动排期" :
    plan ? `每${weekday(now)} · 手动排期` :
    "Bangumi 放送参考 · "+records.map(episodeText).join("、");
  text.append(node("small",description));
  actions.append(actionButton(plan ? "编辑排期" : "设置排期",() => openPlan(row)));
  if (plan) actions.append(actionButton("调整本次",() => openOccurrence(row,plan,movedFrom || dateKey(now))));
  addSeasonLink(actions,row);
  return line;
}
function drawQueue(board,now) {
  // 作品被移除、改名、暂停静音或对应分集消失时，清理旧的撤销反馈避免误操作。
  if (queueFeedback && (statuses?.[queueFeedback.key] || !rows.some(r =>
      r.key === queueFeedback.key && r.title === queueFeedback.title &&
      r.episodes.some(ep => ep.number === queueFeedback.number))))
    clearQueueFeedback();
  $("queueDate").textContent = `${md(now)}　${weekday(now)}`;
  $("resumeCount").textContent = board.resume.length+" 部";
  $("catchupCount").textContent = board.missing+" 集";
  $("agendaCount").textContent = board.agenda.length+" 部";
  const groups = {resume:resumeLine,catchup:catchupLine,agenda:entry => agendaLine(entry,now)};
  const route = location.hash.slice("#queue/".length);
  const mode = Object.hasOwn(groups,route) ? route : "";
  const hash = mode ? "#queue/"+mode : "#queue";
  for (const a of $("queueTabs").children) {
    if (a.hash === hash) a.setAttribute("aria-current","page");
    else a.removeAttribute("aria-current");
  }
  for (const [key,number] of chosenEpisodes) {
    if (!board.resume.some(entry => entry.row.key === key && entry.episodes.some(ep => ep.number === number)))
      chosenEpisodes.delete(key);
  }
  let count = 0;
  for (const [id,makeLine] of Object.entries(groups)) {
    const visible = (!mode || mode === id) && board[id].length > 0;
    $(id+"Group").hidden = !visible;
    $(id+"List").replaceChildren(...(visible ? board[id].map(makeLine) : []));
    if (visible) count++;
  }
  const empty = $("queueEmpty");
  empty.hidden = Boolean(count);
  if (!count) {
    const [message,target,label] = !rows.length
      ? ["片单还是空的。先添加一部喜欢的作品吧。","#library","去加番"]
      : mode === "agenda" ? ["今天没有排期。","#calendar","查看本周"]
      : mode === "catchup" ? ["暂无已核对的待补正片。","#updates","核对正片"]
      : [mode ? "目前没有可续看的分集。" : "今天没有需要跟进的作品。","#library","查看片单"];
    const a = node("a",label+" →");
    a.href = target;
    empty.replaceChildren(node("p",message),a);
  }
}
