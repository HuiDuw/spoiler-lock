"use strict";
(() => {
  const P = WatchPlanner;
  const atNoon = key => new Date(key+"T12:00");
  const clockTime = date => [date.getHours(),date.getMinutes()].map(v=>String(v).padStart(2,"0")).join(":");
  const stamp = date => dateKey(date)+" "+weekday(date)+" "+clockTime(date);
  const edit = (text,fn) => {
    const b = actionButton(text,fn);
    b.type = "button";
    return b;
  };
  // The week refreshes on the minute and after changes in other tabs. Keep keyboard
  // focus on the same action even if the order or number of rows has changed.
  function keyedLine(line,...key) {
    const id = JSON.stringify(key);
    for (const [i,b] of line.querySelectorAll("button").entries()) b.dataset.calendarFocus = id+"/"+i;
    return line;
  }
  function pauseLabel(row) {
    return statuses[row.key] === "hold" ? "已搁置" : statuses[row.key] === "dropped" ? "已弃番" :
      stats(row).finished ? "已看完" : "";
  }

  // A date link from a notification can target next week even when the reminder fires on Sunday.
  function weekView(now) {
    const parts = location.hash.split("/");
    const week = parts[1] === "week";
    const key = parts[week ? 2 : 1];
    const exact = parts[0] === "#calendar" && P.validDay(key);
    const anchor = exact ? atNoon(key) : now;
    return {start:day(anchor,-(anchor.getDay()+6)%7),selected:exact && !week ? key : ""};
  }
  function jump(key = "",week = false) {
    const hash = "#calendar"+(P.validDay(key) ? (week ? "/week/" : "/")+key : "");
    if ($("calendarView").hidden) { location.hash = hash; return; }
    history.replaceState(null,"",hash);
    notify("");
    drawWeek();
  }
  function dateButton(date,today,selected,events,changes) {
    const key = dateKey(date);
    const n = new Set(events.filter(e => dateKey(e.date) === key).map(e => e.row.key)).size;
    const adjusted = changes.some(change => change.key === key);
    const cell = edit("",() => {
      jump(key,selected === key);
      $("days").querySelector('[data-day="'+key+'"]')?.focus({preventScroll:true});
    });
    cell.dataset.day = key;
    if (today === key) cell.className = "today";
    cell.setAttribute("aria-pressed",String(selected === key));
    cell.setAttribute("aria-label",key+" "+weekday(date)+"，"+n+" 部"+(adjusted ? "，有调整" : ""));
    cell.append(node("span",today === key ? "今天" : weekday(date)),node("b",String(date.getDate())),
      node("small",n ? n+" 部" : adjusted ? "调整" : "—",n ? "scheduled" : ""));
    return cell;
  }
  function slotLine({date,at,row,plan,record,time,originalDay,changed},now) {
    const line = node("div",null,"slot");
    const when = node("div");
    when.append(node("small",weekday(date)+" · "+md(date)),node("b",record ? "全天" : time));
    const text = node("div");
    const status = at <= now ? "已到排期" : "预计更新";
    const description = record ? "Bangumi 放送参考 · "+episodeText(record)+" · 不提醒" :
      status+" · "+(!plan.notify ? "仅日历" : plan.lead ? "提前 "+plan.lead+" 分钟提醒" : "准时提醒");
    text.append(node("strong",row.title),node("small",description));
    if (changed) text.append(node("small","本次改期 · 原定 "+originalDay+" "+plan.time,"shifted"));
    const tools = node("div",null,"row slotTools");
    tools.append(edit(record ? "设置排期" : P.isOnce(plan) ? "编辑排期" : "编辑每周",() => openPlan(row,record?.day)));
    if (plan) tools.append(edit("调整本次",() => openOccurrence(row,plan,originalDay)));
    line.append(when,text,tools);
    return keyedLine(line,"slot",row.key,originalDay || record.day,record?.ep,record?.sort);
  }
  function changeText(key,shift) {
    return key + (shift ? " → "+shift.day+" "+shift.time : " · 本次停播");
  }
  function weeklyChanges(active,start,end) {
    const list = [];
    for (const row of active) {
      const plan = plans[row.key];
      if (!plan?.exceptions || stats(row).finished) continue;
      for (const [key,shift] of Object.entries(plan.exceptions)) {
        if (key >= start && key <= end && (!shift || shift.day !== key))
          list.push({row,plan,key,shift});
      }
    }
    return list.sort((a,b) => a.key.localeCompare(b.key));
  }
  function renderChange({row,plan,key,shift}) {
    const line = node("div",null,"row planLine");
    const text = node("div");
    text.append(node("strong",row.title),node("small",changeText(key,shift),"shifted"));
    line.append(text,edit("调整本次",() => openOccurrence(row,plan,key)));
    return keyedLine(line,"adjust",row.key,key);
  }
  function renderPlanList(upcoming) {
    const entries = rows.filter(row => plans[row.key]);
    const nextByKey = new Map(upcoming.map(e=>[e.row.key,e]));
    $("planList").hidden = !entries.length;
    $("planSummary").textContent = "管理全部排期 · "+entries.length+" 部";
    $("planRows").replaceChildren(...entries.map(row => {
      const plan = plans[row.key], next = nextByKey.get(row.key);
      const line = node("div",null,"row planLine"), text = node("div");
      const days = Array.isArray(plan.days) ? plan.days.map(d=>"日一二三四五六"[d]).join("、") : "";
      const pause = pauseLabel(row);
      const state = pause ? pause+"，排期暂停" : next ? "下次 "+stamp(next.date) : "暂无后续排期";
      const repeat = P.isOnce(plan) ? "单次 "+plan.start : "每周"+days;
      text.append(node("strong",row.title),node("small",repeat+" "+plan.time+" · "+state));
      const tools = node("div",null,"row slotTools");
      if (next) tools.append(edit("查看当天",() => jump(dateKey(next.date))));
      tools.append(edit(P.isOnce(plan) ? "编辑排期" : "编辑每周",() => openPlan(row)));
      line.append(text,tools);
      return keyedLine(line,"weekly",row.key,!!next);
    }));
  }
  function drawWeek() {
    const now = new Date();
    const focus = document.activeElement?.dataset.calendarFocus;
    const {start,selected} = weekView(now), end = day(start,6);
    const active = rows.filter(r => !statuses[r.key]);
    const events = P.calendar(active,plans,sources,start,7);
    const changes = weeklyChanges(active,dateKey(start),dateKey(end));
    const upcoming = P.upcoming(active,plans,now), next = upcoming[0];
    $("addPlan").disabled = !rows.length;
    $("exportIcs").disabled = !next;
    $("nextSlot").hidden = !next;
    if (next) {
      $("nextSlotTitle").textContent = next.row.title;
      $("nextSlotTime").textContent = (next.changed ? "改期 · " : "")+stamp(next.date);
      $("nextSlot").onclick = () => jump(dateKey(next.date));
    } else {
      $("nextSlotTitle").textContent = $("nextSlotTime").textContent = "";
      $("nextSlot").onclick = null;
    }
    const crossYear = start.getFullYear() !== end.getFullYear();
    $("dates").textContent = start.getFullYear()+" 年　"+md(start)+" – "+
      (crossYear ? end.getFullYear()+" 年 " : "")+md(end);
    const picker = $("jumpDate");
    if (document.activeElement !== picker) picker.value = selected || dateKey(start);
    $("prev").disabled = !P.validDay(dateKey(day(start,-7)));
    $("next").disabled = !P.validDay(dateKey(day(start,7)));
    const focusDay = document.activeElement?.dataset.day;
    $("days").replaceChildren(...Array.from({length:7},(_,i) =>
      dateButton(day(start,i),dateKey(now),selected,events,changes)));
    if (P.validDay(focusDay)) $("days").querySelector('[data-day="'+focusDay+'"]')?.focus({preventScroll:true});
    const visible = events.filter(e => !selected || selected === dateKey(e.date));
    const adjusted = changes.filter(e => !selected || selected === e.key);
    $("allDays").hidden = !selected;
    $("agendaTitle").textContent = (selected ? "当日" : "全周")+"排期 · "+visible.length+" 次";
    $("agenda").replaceChildren(...visible.map(event => slotLine(event,now)));
    if (!visible.length) {
      const empty = node("section",!rows.length ? "先挑一部感兴趣的作品加入待看，就能安排更新时间。" :
        selected ? "当天没有排期。" : "这周没有排期。可以设置每周排期，或切换到其他日期。");
      if (!rows.length) {
        const go = node("a","逛逛新番 →");
        go.href = "#season";
        empty.append(go);
      }
      $("agenda").append(empty);
    }
    $("weekChanges").hidden = !adjusted.length;
    $("changedSlots").replaceChildren(...adjusted.map(renderChange));
    renderPlanList(upcoming);
    if (focus) {
      const target = [...$("calendarView").querySelectorAll("[data-calendar-focus]")]
        .find(b => b.dataset.calendarFocus === focus);
      (target || $("agendaTitle")).focus({preventScroll:true});
    }
  }
  $("jumpDate").onchange = () => {
    if (P.validDay($("jumpDate").value)) jump($("jumpDate").value);
  };
  $("today").onclick = () => jump();
  $("allDays").onclick = () => jump(dateKey(weekView(new Date()).start),true);
  for (const [id,n] of [["prev",-7],["next",7]]) {
    $(id).onclick = () => jump(dateKey(day(weekView(new Date()).start,n)),true);
  }

  let noticeRaw, noticePolicy = P.noticePrefs(), noticeBefore;
  const quietLabel = p => p.start+" – "+(p.start > p.end ? "次日 " : "")+p.end;
  function expectedReminder(due) {
    if (!noticePolicy) return "提醒设置异常，请在日历中重新保存。";
    const at = P.notifyAt(due,noticePolicy);
    return (at > due ? "免打扰结束后提醒 · " : "预计提醒 · ")+stamp(new Date(at));
  }
  function loadNoticePrefs(raw) {
    noticeRaw = raw;
    try { noticePolicy = P.noticePrefs(raw); } catch { noticePolicy = null; }
    const flags = [];
    if (!noticePolicy) flags.push("提醒设置异常，桌面通知已暂停，请重新保存。");
    if (noticePolicy?.quiet) flags.push("免打扰 "+quietLabel(noticePolicy));
    if (noticePolicy?.hideTitles) flags.push("桌面通知隐藏作品名");
    $("noticePolicy").textContent = flags.join(" · ");
    $("noticePolicy").hidden = !flags.length;
    $("planNoticeHint").textContent = "仅开启提醒才会申请通知权限。"+
      (flags.join(" · ") || "通知含作品名，可在提醒设置中隐藏。");
    for (const id of ["calendarReminders","updateReminders"]) $(id).disabled = false;
    if ($("schedule").open) previewPlan();
    if ($("occurrence").open) previewOccurrence();
  }
  function readNoticePrefs() {
    const quiet = $("quietEnabled").checked;
    const old = noticePolicy || P.noticePrefs();
    return P.noticePrefs({hideTitles:$("hideNoticeTitles").checked,quiet,
      start:quiet ? $("quietStart").value : old.start,end:quiet ? $("quietEnd").value : old.end,since:0});
  }
  function previewNoticePrefs() {
    const quiet = $("quietEnabled").checked;
    $("quietTimes").hidden = !quiet;
    $("quietStart").disabled = $("quietEnd").disabled = !quiet;
    $("noticeError").textContent = "";
    const box = $("noticeSample");
    try {
      const p = readNoticePrefs();
      const sample = p.quiet ? p.start : "20:00";
      box.replaceChildren(node("strong",p.quiet ? "免打扰 "+quietLabel(p) : "按原时间提醒"),
        node("small","通知示例 · "+sample+(p.hideTitles ? "" : " 《示例作品》")+"，点击查看排期。"));
      if (p.quiet) box.append(node("small",sample+" 的提醒将延后到 "+(p.start > p.end ? "次日 " : "")+p.end+"。"));
    } catch (err) { box.textContent = err.message; }
  }
  function openNoticePrefs() {
    if (pending || noticeRaw === undefined) return;
    noticeBefore = noticeRaw;
    const p = noticePolicy || P.noticePrefs();
    $("quietEnabled").checked = p.quiet;
    $("hideNoticeTitles").checked = p.hideTitles;
    $("quietStart").value = p.start;
    $("quietEnd").value = p.end;
    previewNoticePrefs();
    $("noticeSettings").showModal();
  }
  $("calendarReminders").onclick = $("updateReminders").onclick = openNoticePrefs;
  $("cancelNoticePrefs").onclick = $("closeNoticePrefs").onclick = () => $("noticeSettings").close();
  $("noticeForm").oninput = previewNoticePrefs;
  $("noticeForm").onsubmit = event => {
    event.preventDefault();
    submit($("noticeSettings"),"noticeError",async()=>{
      await commit({type:"noticePrefs",prefs:readNoticePrefs(),before:noticeBefore});
      $("noticeSettings").close();
      notify("桌面提醒设置已保存到本机。各作品的提醒开关保持不变。");
    });
  };

  function preview(target,row,rule) {
    const now = new Date(), pause = pauseLabel(row);
    const [next] = P.upcoming([row],{[row.key]:rule},now);
    target.replaceChildren();
    if (pause) { target.textContent = pause+"，排期暂停。"; return; }
    if (!next) { target.textContent = "此排期目前没有后续更新。"; return; }
    target.append(node("strong","下次排期 · "+stamp(next.date)));
    if (rule.notify) target.append(node("small",next.due < now ?
      "本次提醒时间已过，保存后不会补发。" : expectedReminder(next.due)));
    return next;
  }
  function saved(text,key) {
    notify(text);
    if (key) {
      const tools = node("div",null,"row calendarTools");
      const close = edit("×",() => notify(""));
      close.setAttribute("aria-label","关闭排期提示");
      tools.append(edit("查看当天",() => jump(key)),close);
      $("notice").append(tools);
    }
  }
  // Keep a snapshot while editing. A different tab may change the same plan before the worker saves.
  let pending = null;
  async function submit(dialog,errorId,apply) {
    if (pending || !dialog.open) return;
    pending = dialog;
    dialog.inert = true;
    $(errorId).textContent = "";
    try {
      await apply();
    } catch (err) { $(errorId).textContent = err.message; }
    finally { dialog.inert = false; pending = null; }
  }
  for (const id of ["schedule","occurrence","noticeSettings"]) {
    $(id).addEventListener("cancel",event => { if (pending === $(id)) event.preventDefault(); });
  }
  let draft;
  function readPlan() {
    const once = $("onceMode").checked, start = $("planStart").value, end = once ? start : $("planEnd").value;
    if (once && !P.validDay(start)) throw Error("请选择本次更新日期。");
    const days = once ? [atNoon(start).getDay()] :
      [...$("weekdays").querySelectorAll('[aria-pressed="true"]')].map(b => Number(b.value));
    const opening = draft.opening;
    const eligible = !once && opening && (!start || start <= opening.day) && (!end || end >= opening.day) &&
      days.includes(atNoon(opening.day).getDay());
    $("firstSlotBox").hidden = !eligible;
    if (!days.length) throw Error("请至少选择一天。");
    const time = $("time").value;
    if (once && !P.slot(start,time)) throw Error("请填写本机时区内有效的更新时间。");
    const exceptions = {...draft.exceptions};
    if (eligible && $("firstSlot").checked) exceptions[opening.day] = opening;
    return P.plan({days,time,start,end,exceptions,notify:$("remind").checked,
      lead:Number($("lead").value)},Date.now(),draft.before);
  }
  function modeChanged() {
    const once = $("onceMode").checked;
    $("weekdayBox").hidden = $("endLabel").hidden = $("planEnd").disabled = once;
    $("planStart").required = once;
    $("startLabel").textContent = once ? "更新日期" : "开始日期（选填）";
    if (once) {
      $("firstSlotBox").hidden = true;
      if (!$("planStart").value) $("planStart").value = draft.singleDay;
    }
    if (draft.opening && $("firstSlot").checked && $("planStart").value === draft.opening.day &&
        $("time").value === (once ? draft.regularTime : draft.opening.time))
      $("time").value = once ? draft.opening.time : draft.regularTime;
  }
  function previewPlan() {
    $("leadBox").hidden = !$("remind").checked;
    $("planError").textContent = "";
    const target = $("planPreview");
    try { preview(target,draft.row,readPlan()); }
    catch (err) { target.textContent = err.message; }
  }
  function loadPlan(chosenDay) {
    const row = rows.find(r => r.key === $("work").value);
    if (!row) { $("schedule").close(); notify("作品已移除，请重新选择。"); return; }
    const before = plans[row.key] || null, now = new Date();
    const today = dateKey(now), selected = chosenDay || weekView(now).selected;
    const hint = !before && scheduleHint(sources[row.key],today);
    const suggestion = hint && dateKey(hint.date);
    // A date-only source can suggest a weekday, never a notification time.
    const date = chosenDay ? atNoon(chosenDay) : hint?.date || (selected ? atNoon(selected) : now);
    const initialDay = chosenDay || hint?.opening?.day || suggestion || selected;
    const once = before ? P.isOnce(before) : Boolean(chosenDay || hint?.once || hint?.next || hint?.startOnly);
    draft = {row,before,exceptions:{...before?.exceptions},singleDay:initialDay || today,
      opening:chosenDay ? null : hint?.opening,regularTime:hint?.time};
    $("planHint").hidden = !hint && !chosenDay;
    $("planHint").textContent = hint?.once ? "特别放送 · "+suggestion+" "+hint.time+"，只安排一次。" :
      hint?.opening ? "首播和每周时间不同。"+suggestion+" 起每"+weekday(hint.date)+" "+hint.time+"。" :
      hint?.startOnly ? "开播参考 "+suggestion+"，请核对更新日并填写时间。" :
      chosenDay || hint?.next ? "原始放送日 "+dateKey(date)+"，请核对平台时间后填写。" :
      "参考 "+suggestion+" 的原始周播时段，请核对平台时间。";
    const p = before || {days:[date.getDay()],time:chosenDay ? "" : hint ? hint.time : "20:00",notify:false,lead:0,
      start:once || initialDay >= today ? initialDay : ""};
    $("weekdays").replaceChildren();
    for (const d of [1,2,3,4,5,6,0]) {
      const button = edit("日一二三四五六"[d],() => {
        button.setAttribute("aria-pressed",String(button.getAttribute("aria-pressed") !== "true"));
        previewPlan();
      });
      button.value = d;
      button.setAttribute("aria-label","周"+button.textContent);
      button.setAttribute("aria-pressed",String(Array.isArray(p.days) && p.days.includes(d)));
      $("weekdays").append(button);
    }
    $("time").value = p.time || "";
    $("planStart").value = p.start || "";
    $("planEnd").value = once ? "" : p.end || "";
    $("onceMode").checked = once;
    $("weeklyMode").checked = !once;
    $("firstSlot").checked = Boolean(draft.opening);
    $("firstSlotBox").querySelector("span").textContent = draft.opening ?
      "首播单独设为 "+draft.opening.day+" "+draft.opening.time : "";
    modeChanged();
    $("remind").checked = p.notify === true;
    $("lead").value = p.lead || 0;
    $("deletePlan").hidden = !before;
    const changes = Object.entries(draft.exceptions).sort(([a],[b]) => a.localeCompare(b));
    $("planExceptions").hidden = !changes.length;
    $("planExceptions").open = false;
    $("planExceptions").querySelector("summary").textContent = "单次调整 · "+changes.length+" 次";
    $("planChanges").replaceChildren(...changes.map(([key,shift]) => {
      const line = node("div",null,"row planLine");
      const text = node("span",changeText(key,shift));
      const remove = edit("移除",() => {
        const has = Object.hasOwn(draft.exceptions,key);
        if (has) delete draft.exceptions[key];
        else draft.exceptions[key] = shift;
        text.classList.toggle("removed",has);
        remove.textContent = has ? "撤销移除" : "移除";
        previewPlan();
      });
      line.append(text,remove);
      return line;
    }));
    previewPlan();
  }
  function openPlan(row,chosenDay) {
    if (pending || !rows.some(r => r.key === row?.key)) return;
    $("work").replaceChildren(...rows.map(r => {
      const pause = pauseLabel(r);
      return new Option(r.title+(pause ? "（"+pause+"，排期暂停）" : ""),r.key);
    }));
    $("work").value = row.key;
    loadPlan(chosenDay);
    $("schedule").showModal();
  }
  $("work").onchange = () => loadPlan();
  $("planForm").oninput = event => {
    if (event.target.name === "repeat") modeChanged();
    if (event.target !== $("work")) previewPlan();
  };
  $("addPlan").onclick = () => openPlan(rows.find(r => !plans[r.key] && !pauseLabel(r)) ||
    rows.find(r => !pauseLabel(r)) || rows[0]);
  $("cancelPlan").onclick = () => $("schedule").close();
  function submitPlan(remove) {
    return submit($("schedule"),"planError",async () => {
      const {row,before} = draft, key = row.key;
      const plan = remove ? null : readPlan();
      let denied = false;
      if (plan?.notify) {
        const granted = await chrome.permissions.request({permissions:["notifications"]}).catch(() => false);
        if (!granted) { plan.notify = false; denied = true; }
      }
      await commit({type:"plan",key,before,plan});
      $("schedule").close();
      const [next] = plan ? P.upcoming([row],{[key]:plan},new Date(),statuses) : [];
      saved(denied ? "未取得通知权限，已保存排期，仅在日历显示。" :
        remove ? "已删除排期并停止提醒。" : "排期已保存到本机。",next && dateKey(next.date));
    });
  }
  $("planForm").onsubmit = event => { event.preventDefault(); submitPlan(false); };
  $("deletePlan").onclick = () => {
    if (confirm("删除这部作品的排期及全部单次调整，并停止提醒？")) submitPlan(true);
  };

  let occurrence;
  function readOccurrence(restore) {
    const {before,originalDay} = occurrence;
    const exceptions = {...before.exceptions};
    if (restore) delete exceptions[originalDay];
    else if ($("skipOnce").checked) exceptions[originalDay] = null;
    else {
      const day = $("moveDate").value, time = $("moveTime").value;
      const moved = P.slot(day,time);
      if (!moved) throw Error("请检查本机时区的日期和时间。");
      if (day === originalDay && time === before.time && !Object.hasOwn(exceptions,originalDay))
        throw Error("请选择新的日期或时间，也可以选择本次停播。");
      exceptions[originalDay] = {day,time};
    }
    return P.plan({...before,exceptions},Date.now(),before);
  }
  function previewOccurrence() {
    const skip = $("skipOnce").checked, box = $("occurrencePreview");
    const {before,originalDay,row} = occurrence;
    const shift = before.exceptions?.[originalDay];
    $("moveFields").hidden = skip;
    $("moveDate").disabled = $("moveTime").disabled = skip;
    $("saveOccurrence").textContent = skip ? "确认停播" : "保存改期";
    $("saveOccurrence").disabled = skip ? shift === null :
      Boolean(shift && shift.day === $("moveDate").value && shift.time === $("moveTime").value);
    $("occurrenceError").textContent = "";
    try {
      const rule = readOccurrence(false);
      const next = preview(box,row,rule);
      if (skip) box.prepend(node("small",shift === null ? "本次已停播，不会提醒。" : "这次将从日历和提醒中移除。"));
      else if (!pauseLabel(row)) {
        const change = rule.exceptions?.[originalDay];
        const event = P.slot(change?.day || originalDay,change?.time || rule.time);
        if (event && event.at !== next?.at) {
          const due = event.at-rule.lead*60000;
          const info = !rule.notify ? "仅日历" : due < Date.now() ? "提醒时间已过" : expectedReminder(due);
          box.prepend(node("small","本次 · "+stamp(event.date)+" · "+info));
        }
      }
    } catch (err) { box.textContent = err.message; }
  }
  function openOccurrence(row,before,originalDay,proposal) {
    if (pending || !before || !P.validDay(originalDay)) return;
    occurrence = {row,before,originalDay,proposal};
    const changed = Object.hasOwn(before.exceptions || {},originalDay);
    const shift = before.exceptions?.[originalDay];
    $("occurrenceWork").textContent = row.title;
    $("occurrenceOrigin").textContent = (proposal ? episodeText(proposal)+" · " : "")+
      "原定 "+originalDay+" "+weekday(atNoon(originalDay))+" "+before.time+
      (proposal ? "。Bangumi 仅提供放送日期，请核对本机日期和时间。" : "");
    $("moveDate").value = proposal?.day || shift?.day || originalDay;
    $("moveTime").value = shift?.time || before.time;
    $("moveOnce").checked = shift !== null;
    $("skipOnce").checked = shift === null;
    $("restoreOccurrence").hidden = !changed;
    previewOccurrence();
    $("occurrence").showModal();
  }
  function submitOccurrence(restore) {
    return submit($("occurrence"),"occurrenceError",async () => {
      const {row,before,originalDay,proposal} = occurrence;
      const plan = readOccurrence(restore);
      const shifted = plan.exceptions?.[originalDay];
      await commit({type:"plan",key:row.key,before,plan,proposal});
      $("occurrence").close();
      const message = shifted === null ? originalDay+" 已停播，本次不提醒。" :
        shifted ? "本次已改到 "+shifted.day+" "+shifted.time+"。" : "已恢复 "+originalDay+" 的原排期。";
      saved(message,shifted?.day || originalDay);
    });
  }
  $("closeOccurrence").onclick = () => $("occurrence").close();
  $("occurrenceForm").oninput = previewOccurrence;
  $("occurrenceForm").onsubmit = event => { event.preventDefault(); submitOccurrence(false); };
  $("restoreOccurrence").onclick = () => submitOccurrence(true);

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

  Object.assign(globalThis,{drawWeek,openPlan,openOccurrence,loadNoticePrefs});
})();
