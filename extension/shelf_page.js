"use strict";
const $ = id => document.getElementById(id);
const {episode, stats, clock, link} = WatchShelf;
let rows = [], filter = "all", editing = null;
let resumeByKey = new Map(), followingByKey = new Map();
const policies = {protect:"保护优先", balanced:"平衡", off:"基础"};
const statusNames = {hold:"搁置", dropped:"弃番"};
const notify = text => { $("notice").textContent = text; };
function offerPending(item) {
  notify("");
  const buttons = node("div",null,"row pendingTools");
  const plan = actionButton("设置排期",() => {
    const row = rows.find(r => r.key === pendingKey(item));
    if (!row) return notify("待看记录已变化，请在片单中核对。");
    openPlan(row);
  });
  const close = actionButton("×",() => notify(""));
  close.setAttribute("aria-label","关闭待看提示");
  buttons.append(actionButton("查看待看",showPending),plan,close);
  $("notice").append(node("span",`已把《${item.title}》加入待看。`),buttons);
}
function showPending() {
  $("search").value = "";
  const tab = document.querySelector('[data-filter="pending"]');
  tab.click();
  if ($("libraryView").hidden) window.addEventListener("hashchange",() => tab.focus(),{once:true});
  else tab.focus();
  location.hash = "#library";
}
function node(tag, text, cls) {
  const element = document.createElement(tag);
  if (text) element.textContent = text;
  if (cls) element.className = cls;
  return element;
}
function card(row) {
  const waiting = WatchShelf.pending(row), source = sources[row.key];
  const ep = resumeByKey.get(row.key) || episode(row), {completed, highest} = stats(row);
  const article = node("article");
  article.dataset.work = row.key;
  const num = node("div",waiting ? "待看" : "EP","num");
  num.append(node("b",waiting ? "＋" : String(ep.number).padStart(2,"0")));
  const info = node("div");
  const statusTag = statusNames[statuses[row.key]];
  const noteObj = notes[row.key];
  const heading = node("h2",row.title);
  if (noteObj?.score) heading.append(node("span","★ " + noteObj.score + "/10","score-badge"));
  info.append(heading,node("small",waiting ? (statusTag ? statusTag + " · " : "") + "尚未关联播放记录" : [
    statusTag || (row.active ? "记录中" : "已暂停"), policies[row.policy] || "跟随全局", "最远第 " + highest + " 集"
  ].join(" · ")));
  if (source) info.append(node("small","Bangumi · "+source.id+" · "+source.title,"bound"));
  if (noteObj?.reference) info.append(node("small",WatchShelf.referenceText(noteObj.reference),"reference"));
  if (row.priorDone) info.append(node("small","含手动补记 "+row.priorDone.length+" 集","bound"));
  if (noteObj?.note) info.append(node("div","“" + noteObj.note + "”","note-line"));
  const meter = node("div", "", "meter");
  if (row.total) {
    const bar = node("progress");
    bar.setAttribute("aria-label","看完集数");
    bar.max = row.total;
    bar.value = completed;
    meter.append(bar);
  }
  meter.append(node("small",waiting ? (row.total ? "全 "+row.total+" 集" : "集数待补全") :
    `已看完 ${completed} / ${row.total || "?"} 集 · 上次 ${clock(ep.at)}`));
  const actions = node("div","","row buttons");
  const schedule = node("a",plans[row.key] ? "改排期" : "排期");
  schedule.href = "#calendar";
  schedule.onclick = event => { event.preventDefault(); openPlan(row); };
  const bind = node("button",waiting ? "关联进度" : source ? "资料" : "补全");
  bind.onclick = () => openCatalog(row);
  const manage = node("button","管理");
  manage.onclick = () => openEditor(row,ep?.number);
  if (waiting) {
    addSeasonLink(actions,row);
    actions.append(bind,manage,schedule);
  } else {
    const following = followingByKey.get(row.key);
    const skipped = updates[row.key]?.skipped?.includes(ep.number);
    const resume = node("a",ep.done ? "重看本集" : skipped || statusTag ? "打开本集" : "继续观看");
    resume.href = link(ep,ep.done);
    resume.target = "_blank";
    resume.rel = "noreferrer";
    if (following) {
      const next = queueLink("接第 "+following.number+" 集 ↗",following.href);
      next.title = "来自上次播放页的选集链接，观看权限以 B 站为准";
      actions.append(next);
    } else if (ep.done && row.active && !statusTag && !skipped && ep.number < (row.total || WatchShelf.maxEpisode)) {
      addSeasonLink(actions,row);
    }
    actions.append(resume,manage,bind,schedule);
  }
  article.append(num,info,meter,actions);
  return article;
}
function showNextPlan(now = new Date()) {
  const next = WatchPlanner.nextPlan(rows,plans,now,statuses);
  const target = $("libraryNext");
  target.hidden = !next;
  $("libraryToday").hidden = !next && $("queueHint").hidden;
  if (!next) {
    target.href = "#calendar";
    target.title = $("nextName").textContent = $("nextClock").textContent = "";
    return;
  }
  target.href = next.href;
  target.title = "手动排期 · "+next.title+" · "+next.when+"，实际上线以平台为准";
  target.classList.toggle("changed",next.changed);
  $("nextLabel").textContent = next.changed ? "本次改期" : "下次排期";
  $("nextName").textContent = next.title;
  $("nextClock").textContent = next.when;
}
$("openLibraryTools").onclick = () => {
  $("libraryTools").focus({preventScroll:true});
  $("libraryTools").scrollIntoView({block:"center"});
};
function renderLibrary(board,now) {
  const {resume,following,catchup,missing,agenda,report} = board;
  resumeByKey = new Map(resume.map(({row,episode}) => [row.key,episode]));
  followingByKey = new Map(following.map(x => [x.row.key,x]));
  const pick = resume[0];
  const next = following[0], ready = resume.length+following.length;
  const fallback = !ready && !missing && WatchUpdates.lastPicker(report);
  const first = pick?.row || next?.row || catchup[0]?.item.row || fallback?.row || rows.find(r => !WatchShelf.pending(r) && !statuses[r.key]);
  const manageRow = first || (rows.length === 1 ? rows[0] : null);
  $("empty").hidden = !!rows.length;
  $("manage").hidden = !manageRow;
  $("manage").textContent = first ? "管理进度" : "管理作品";
  $("manage").onclick = () => openEditor(manageRow,pick?.episode.number);
  const priorGap = first && WatchShelf.playbackGap(first,stats(first).highest,updates[first.key]?.skipped);
  $("priorShortcut").hidden = priorGap?.reason !== "missing";
  $("priorShortcut").onclick = () => openPriorEditor(first);
  $("recapShortcut").hidden = !first;
  $("recapShortcut").textContent = first?.key.startsWith("pack:") && !priorGap ? "前情回顾" : "追番助手";
  $("recapShortcut").onclick = () => openWatchAssistant(first.key);
  $("export").disabled = !rows.length;
  if ($("exportMarkdown")) $("exportMarkdown").disabled = !rows.length;
  $("queueHint").hidden = !ready && !missing && !agenda.length;
  $("queueDigest").replaceChildren(...[
    ready && `续看 ${ready} 部`, missing && `待补 ${missing} 集`,
    agenda.length && `排期 ${agenda.length} 部`
  ].filter(Boolean).map(label => node("span",label)));
  showNextPlan(now);
  const go = $("continue");
  go.target = "_self";
  go.onclick = null;
  $("findAnime").hidden = !!first || !!rows.length && !report.pending;
  $("libraryView").querySelector(".filters").hidden = !rows.length;
  if (pick) {
    const ep = pick.episode, latest = episode(first);
    $("kicker").textContent = "继续观看　/　" + (first.active ? "本机记录" : "记录已暂停");
    $("headline").textContent = first.title;
    $("detail").textContent = `第 ${ep.number} 集　·　上次 ${clock(ep.at)}`;
    if (ep.peak > ep.at) $("detail").append("　·　最远 "+clock(ep.peak));
    const left = WatchUpdates.remaining(first,ep,updates[first.key]);
    if (left) $("detail").append("　·　还剩 "+clock(left));
    if (ep !== latest) $("detail").append(node("small",
      `最近播放第 ${latest.number} 集 · ${clock(latest.at)}（${latest.done ? "已看完" : "已跳过"}）`));
    go.href = link(ep);
    go.target = "_blank";
    go.textContent = "▶　继续观看";
  } else if (next) {
    $("kicker").textContent = "接着看　/　来自上次选集";
    $("headline").textContent = first.title;
    $("detail").textContent = `第 ${next.previous} 集已看完。下一集链接来自上次播放页，观看权限以 B 站为准。`;
    go.href = next.href;
    go.target = "_blank";
    go.textContent = "▶　接第 "+next.number+" 集";
  } else if (missing) {
    $("kicker").textContent = "已核对待补";
    $("headline").textContent = first.title;
    $("detail").textContent = `待补 ${catchup[0].numbers.length} 集，最早为第 ${catchup[0].numbers[0]} 集。请在 B 站核对集号。`;
    go.href = "#queue/catchup";
    go.textContent = "查看待补集数 →";
  } else if (fallback) {
    $("kicker").textContent = "上次看到这里";
    $("headline").textContent = first.title;
    $("detail").textContent = "第 "+first.latest+" 集已看完。暂无下一集直达链接，可在 B 站查看选集。";
    go.href = fallback.href;
    go.target = "_blank";
    go.textContent = fallback.label+" ↗";
  } else if (first) {
    $("kicker").textContent = stats(first).finished ? "已看完" : "暂无待补集数";
    $("headline").textContent = first.title;
    $("detail").textContent = `最近播放第 ${first.latest} 集 · ${clock(episode(first).at)}，可在下方片单重看。`;
    go.href = agenda.length ? "#queue/agenda" : "#updates";
    go.textContent = agenda.length ? "查看今日排期 →" : "查看追番更新 →";
  } else {
    $("kicker").textContent = "本机追番";
    $("headline").textContent = report.pending ? "有 "+report.pending+" 部作品待看" :
      rows.length ? "暂时没有在追的作品" : "从喜欢的第一部开始";
    $("detail").textContent = report.pending ? "打开 B 站正片，点护盾里的「关联待看并追番」。未匹配时，可先加入追番，再回到片单关联进度。" :
      rows.length ? "可以在作品的「管理」中恢复追番。" : "先从本地番表挑一部加入待看，或在 B 站正片的护盾中点击「加入追番」。";
    go.href = report.pending ? "#library" : "#season";
    go.textContent = report.pending ? "查看待看 →" : "逛逛新番 →";
    if (report.pending) go.onclick = event => { event.preventDefault(); showPending(); };
  }
  render();
}
const TAB_LABELS = {all:"全部", watching:"在看", done:"已看完", pending:"待看", paused:"暂停记录", hold:"搁置", dropped:"弃番"};
function resetFilters() {
  filter = "all";
  $("search").value = "";
  for (const button of $("tabs").children) {
    button.setAttribute("aria-pressed", String(button.dataset.filter === "all"));
  }
  render();
  $("search").focus();
}
function render() {
  const searchRaw = $("search").value.trim().normalize("NFKC").toLowerCase();
  const sortBy = $("sortBy")?.value || "recent";
  const statsByKey = new Map();
  const tabCounts = {all: rows.length, watching: 0, done: 0, pending: 0, paused: 0, hold: 0, dropped: 0};
  const visible = [];
  for (const row of rows) {
    const rowStats = stats(row);
    statsByKey.set(row.key, rowStats);
    const st = statuses[row.key] || "";
    const bucket = WatchShelf.statusOf(row, statuses, rowStats);
    if (bucket in tabCounts) tabCounts[bucket]++;
    const isPaused = !st && !WatchShelf.pending(row) && !row.active;
    if (isPaused) tabCounts.paused++;
    if (searchRaw) {
      const source = sources[row.key];
      const noteText = notes[row.key]?.note || "";
      const haystacks = [row.title, source?.title, source?.original, source?.id != null ? String(source.id) : "", noteText];
      if (!haystacks.some(name => typeof name === "string" && name.normalize("NFKC").toLowerCase().includes(searchRaw))) continue;
    }
    if (filter === "all" || (filter === "paused" ? isPaused : filter === bucket)) {
      visible.push(row);
    }
  }
  if (sortBy === "score") {
    visible.sort((a, b) => (notes[b.key]?.score || 0) - (notes[a.key]?.score || 0));
  } else if (sortBy === "progress") {
    const ratio = r => {
      const doneCount = statsByKey.get(r.key)?.completed || 0;
      return r.total ? doneCount / r.total : (doneCount ? 0.5 : 0);
    };
    visible.sort((a, b) => ratio(b) - ratio(a) || (statsByKey.get(b.key)?.completed || 0) - (statsByKey.get(a.key)?.completed || 0));
  }
  $("cards").replaceChildren(...visible.map(card));
  if (!visible.length && rows.length) {
    const emptyMsg = node("p", "没有符合条件的作品。");
    if (searchRaw || filter !== "all") {
      const clearBtn = node("button", "清除筛选");
      clearBtn.type = "button";
      clearBtn.style.marginLeft = "8px";
      clearBtn.onclick = resetFilters;
      emptyMsg.append(clearBtn);
    }
    $("cards").append(emptyMsg);
  }
  for (const button of $("tabs").children) {
    const key = button.dataset.filter;
    const label = TAB_LABELS[key];
    if (!label) continue;
    const count = tabCounts[key] || 0;
    button.textContent = key === "all" || count > 0 ? `${label} ${count}` : label;
  }
}

function fields(row, ep) {
  const {title,total,policy,active} = row;
  return {title,total,policy,active,at:ep?.at,peak:ep?.peak,done:ep?.done};
}
function selectEpisode() {
  const ep = episode(editing.row,Number($("ep").value));
  $("at").value = clock(ep.at);
  $("peak").value = clock(ep.peak);
  $("done").checked = ep.done;
  $("replay").href = link(ep,true);
  $("resume").href = link(ep);
  $("error").textContent = "";
  if (editing.prior.available.length) previewPrior();
}
function showRecordingState() {
  const paused = Boolean($("workStatus").value);
  $("statusHint").hidden = !paused;
  $("active").disabled = paused;
  if (paused) $("active").checked = false;
}
$("workStatus").onchange = showRecordingState;
function priorDraft() {
  const prior = editing.prior;
  const selected = WatchUpdates.parseRanges($("priorEpisodes").value,prior.limit);
  const allowed = new Set(prior.available);
  const invalid = selected.find(n=>!allowed.has(n));
  if (invalid) throw Error("第 "+invalid+" 集已有播放记录或已跳过，请核对可补记范围。");
  const saved = new Set(prior.selected), next = new Set(selected);
  const added = selected.filter(n=>!saved.has(n)), removed = prior.selected.filter(n=>!next.has(n));
  return {added,removed,selected};
}
function previewPrior() {
  const feedback = $("priorPreview");
  try {
    const {added,removed,selected} = priorDraft();
    const {row,prior,skipped} = editing;
    const number = Number($("ep").value);
    const episodes = row.episodes.map(e=>e.number === number ? {...e,done:$("done").checked} : e);
    const gap = WatchShelf.playbackGap({...row,episodes,priorDone:selected},prior.limit+1,skipped);
    const through = gap ? gap.number-1 : prior.limit;
    feedback.dataset.error = "false";
    feedback.textContent = "补记 "+selected.length+" 集"+(added.length || removed.length ?
      "（新增 "+added.length+"，撤销 "+removed.length+"）" : "")+
      (through ? " · 已连续看完至第 "+through+" 集" : " · 第 1 集尚未看完");
  } catch (error) {
    feedback.dataset.error = "true";
    feedback.textContent = error.message;
  }
}
$("priorEpisodes").oninput = previewPrior;
$("done").onchange = previewPrior;
$("priorAll").onclick = () => {
  $("priorEpisodes").value = WatchUpdates.ranges(editing.prior.available);
  previewPrior();
};
$("priorReset").onclick = () => { $("priorEpisodes").value = ""; previewPrior(); };
function openPriorEditor(row) {
  if (!row || WatchShelf.pending(row)) return notify("未找到对应播放记录，请在片单中核对。");
  openEditor(row);
  if (!$("priorBox").hidden) {
    $("priorBox").open = true;
    $("priorEpisodes").focus();
    $("priorBox").scrollIntoView({block:"center"});
  }
}
function openPriorRoute() {
  const match = /^#library\/prior\/([^/]+)$/.exec(location.hash);
  if (!match) return;
  history.replaceState(null,"","#library");
  const row = rows.find(r=>encodeURIComponent(r.key) === match[1]);
  openPriorEditor(row);
}
function openEditor(row, number = row.latest) {
  const waiting = WatchShelf.pending(row);
  const skipped = updates[row.key]?.skipped || [];
  const prior = WatchShelf.priorChoices(row,skipped);
  editing = {row,annotations:WatchShelf.annotations(row.key,statuses,notes),skipped,prior};
  $("priorBox").open = false;
  $("priorBox").hidden = !prior.available.length;
  $("priorAvailable").textContent = "可补记第 "+WatchUpdates.ranges(prior.available)+" 集。已有播放记录和已跳过的集不会被改动。";
  $("priorEpisodes").value = WatchUpdates.ranges(prior.selected);
  $("editHeading").textContent = waiting ? "管理待看作品" : "管理进度";
  $("error").textContent = "";
  $("episodeFields").hidden = $("playerFields").hidden = waiting;
  $("at").disabled = $("peak").disabled = waiting;
  $("title").value = row.title;
  $("total").value = row.total;
  $("total").disabled = row.key.startsWith("pack:");
  $("active").checked = row.active;
  $("policy").value = row.policy;
  $("workStatus").value = statuses[row.key] || "";
  showRecordingState();
  $("workScore").value = String(notes[row.key]?.score || 0);
  $("workNote").value = notes[row.key]?.note || "";
  const reference = editing.annotations.reference;
  $("referenceBox").hidden = !reference;
  $("clearReference").checked = false;
  $("referenceLabel").textContent = reference ? `清除「${WatchShelf.referenceText(reference)}」` : "";
  $("ep").replaceChildren(...[...row.episodes].sort((a,b) => a.number-b.number)
    .map(e => new Option("第 " + e.number + " 集" + (e.done ? " ✓" : ""),String(e.number))));
  $("ep").value = number;
  if (!waiting) selectEpisode();
  $("editor").showModal();
}
function seconds(id) {
  const match = /^(\d{1,5})[:：]([0-5]\d)$/.exec($(id).value.trim());
  if (!match) throw Error("请用分:秒填写位置，例如 12:05");
  const total = Number(match[1])*60 + Number(match[2]);
  if (total > 604800) throw Error("时间位置超出有效范围（最大 10080:00）");
  return total;
}
async function commit(payload) {
  const result = await chrome.runtime.sendMessage({type:"WATCH_LIST",payload});
  if (!result?.ok) throw Error(result?.error || "修改失败，请重试");
  return result;
}
$("editForm").onsubmit = async event => {
  event.preventDefault();
  const context = editing;
  if (!context) return;
  const {row,annotations} = context;
  const number = Number($("ep").value);
  const before = {...fields(row,episode(row,number)),...annotations};
  $("save").disabled = $("remove").disabled = true;
  try {
    const workStatus = $("workStatus").value;
    const playback = WatchShelf.pending(row) ? {} : {
      policy:$("policy").value,active:!workStatus && $("active").checked,
      at:seconds("at"),peak:seconds("peak"),done:$("done").checked
    };
    if (context.prior.available.length) {
      const {added,removed,selected} = priorDraft();
      if (added.length || removed.length) {
        const detail = [added.length && "补记看完第 "+WatchUpdates.ranges(added)+" 集",
          removed.length && "取消补记第 "+WatchUpdates.ranges(removed)+" 集"].filter(Boolean).join("，");
        if (!confirm("《"+row.title+"》"+detail+"？\n这会改变剧情解锁、待补和看完统计。请核对作品、季数和集号。")) return;
        playback.priorDone = selected;
        playback.priorBefore = context.prior.signature;
      }
    }
    await commit({type:"edit",key:row.key,number,before,title:$("title").value.trim(),
      total:$("total").valueAsNumber,status:workStatus,score:Number($("workScore").value || 0),
      note:$("workNote").value.trim(),clearReference:$("clearReference").checked,...playback});
    if (editing !== context) return;
    $("editor").close();
    notify("修改已保存到本机。");
  } catch (err) {
    if (editing === context) {
      $("error").textContent = err.message;
      if ($("priorPreview").dataset.error === "true" && !$("priorBox").hidden) $("priorBox").open = true;
      $("error").scrollIntoView({block:"nearest"});
    }
  }
  finally { if (editing === context) $("save").disabled = $("remove").disabled = false; }
};
$("remove").onclick = async () => {
  const context = editing;
  if (!context) return;
  if (!confirm("移出《" + context.row.title + "》并删除本机分集记录、前情便签、评分短评、作品屏蔽词、偏好、正片核对、自动刷新、排期和观看时长？")) return;
  $("save").disabled = $("remove").disabled = true;
  try {
    await commit({type:"remove",key:context.row.key});
    if (editing !== context) return;
    $("editor").close();
    notify("已移出追番并停止记录。");
  } catch (err) { if (editing === context) $("error").textContent = err.message; }
  finally { if (editing === context) $("save").disabled = $("remove").disabled = false; }
};
$("close").onclick = () => $("editor").close();
$("ep").onchange = selectEpisode;
$("tabs").onclick = event => {
  const button = event.target.closest("button[data-filter]");
  if (!button || !$("tabs").contains(button)) return;
  filter = button.dataset.filter;
  for (const item of $("tabs").children) item.setAttribute("aria-pressed",String(item === button));
  render();
};
$("search").oninput = render;
if ($("sortBy")) $("sortBy").onchange = render;
if ($("exportMarkdown")) {
  $("exportMarkdown").onclick = () => {
    if (!rows.length) return;
    try {
      const md = AnimeCatalog.exportWatchlistMarkdown(rows, statuses, notes, new Date());
      const blob = new Blob([md], { type: "text/markdown;charset=utf-8" });
      const a = node("a");
      a.href = URL.createObjectURL(blob);
      a.download = `spoilerlock-notes-${WatchPlanner.dateKey(new Date())}.md`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 10000);
      notify("已导出本机追番手账 Markdown 文件。");
    } catch (err) {
      notify("导出追番手账失败：" + (err?.message || "未知错误"));
    }
  };
}
$("export").onclick = async () => {
  if (!confirm("备份含作品名、分集进度、全部前情便签（包括未解锁内容）、追番状态、评分笔记、导入参考、自定义屏蔽词、防护偏好、续看路径，以及已保存的排期、关联资料、正片核对和近 30 天观看时长。仅供个人使用，继续导出？")) return;
  let text;
  try {
    // Read one snapshot after confirmation. Never mix one tab's cached rows
    // with another tab's newly saved personal notes.
    const saved = await chrome.storage.local.get(WatchRecovery.names);
    if (!WatchShelf.validate(saved.watchList).length) throw Error("片单已变化，请刷新后重试。");
    text = JSON.stringify(WatchShelf.backupBundle({rows:saved.watchList,plans:saved.watchPlans,
      sources:saved.watchSources,updates:saved.watchUpdates,activity:saved.watchActivity,
      statuses:saved.watchStatuses,keywords:saved.customKeywords,notes:saved.watchNotes,moments:saved.watchMoments}));
    WatchShelf.parseBundle(text);
  } catch (err) {
    notify("无法生成可还原的备份，请检查片单数据。" + err.message);
    return;
  }
  const blob = new Blob([text],{type:"application/json"});
  const a = node("a");
  a.href = URL.createObjectURL(blob);
  a.download = "spoilerlock-watchlist.private.json";
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href),10000);
};
$("import").onclick = () => $("file").click();
$("file").onchange = async () => {
  const file = $("file").files[0];
  if (!file) return;
  try {
    if (file.size > WatchShelf.maxBundleBytes + 1024) throw Error("文件过大");
    const text = await file.text();
    const bundle = WatchShelf.parseBundle(text);
    const hasExtras = Object.keys(bundle.plans).length || Object.keys(bundle.sources).length ||
      Object.keys(bundle.updates).length || Object.keys(bundle.activity).length ||
      Object.keys(bundle.statuses || {}).length || Object.keys(bundle.notes || {}).length ||
      (bundle.keywords?.global?.length || Object.keys(bundle.keywords?.works || {}).length);
    const extraHint = hasExtras
      ? "新作品会恢复排期、关联资料、正片核对、观看时长、状态、笔记和导入参考。全局屏蔽词会合并去重。桌面提醒、自动刷新与自动记录默认关闭。"
      : "新导入的作品默认暂停记录。";
    const manual = bundle.rows.reduce((sum,row)=>sum+(row.priorDone?.length || 0),0);
    const n = Object.values(bundle.moments || {}).reduce((sum,list)=>sum+list.length,0);
    const priorHint = (manual ? "含 "+manual+" 集手动补记，会参与剧情解锁。" : "")+
      (n ? "含 "+n+" 条个人前情便签，可能涉及剧情。" : "");
    if (!confirm(`读取到 ${bundle.rows.length} 部作品。将跳过已有作品，${extraHint}${priorHint}继续？`)) return;
    const {added} = await commit({type:"restore",text});
    notify(`已导入 ${added} 部作品，跳过 ${bundle.rows.length-added} 部。可在管理进度中开启自动记录。`);
  } catch (err) { notify("导入失败，请检查备份文件。" + (err instanceof SyntaxError ? "" : err.message)); }
  finally { $("file").value = ""; }
};

const MAX_KEYWORDS = 80;
const MAX_KEYWORD_LEN = 40;
function normalizeKeyword(raw) {
  if (typeof raw !== "string") return "";
  return raw.normalize("NFKC").replace(/[\p{Cc}\p{Cf}]/gu, "").replace(/\s+/gu, " ").trim();
}
function cleanKeywordList(list) {
  if (!Array.isArray(list)) return [];
  const out = [];
  const seen = new Set();
  for (const raw of list) {
    const clean = normalizeKeyword(raw);
    if (!clean || clean.length > MAX_KEYWORD_LEN) continue;
    const key = clean.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(clean);
    if (out.length >= MAX_KEYWORDS) break;
  }
  return out;
}
function cleanWorkKeywordsMap(rawWorks) {
  const out = {};
  if (!rawWorks || typeof rawWorks !== "object") return out;
  for (const [k, list] of Object.entries(rawWorks)) {
    const cleaned = cleanKeywordList(list);
    if (cleaned.length) out[k] = cleaned;
  }
  return out;
}

let kwMutating = false;
function setKwControlsDisabled(disabled) {
  if ($("kwAddGlobal")) $("kwAddGlobal").disabled = disabled;
  document.querySelectorAll(".kw-preset-btn").forEach(btn => { btn.disabled = disabled; });
}
async function mutateCustomKeywords(updater, statusMsg) {
  if (kwMutating) return false;
  kwMutating = true;
  setKwControlsDisabled(true);
  try {
    let resolvedMsg = statusMsg;
    await navigator.locks.request("spoilerlock-keywords", async () => {
      const stored = await chrome.storage.local.get({ customKeywords: { global: [], works: {} } });
      const current = {
        global: cleanKeywordList(stored.customKeywords?.global),
        works: cleanWorkKeywordsMap(stored.customKeywords?.works),
      };
      const result = updater(current);
      const next = result && typeof result === "object" && "next" in result ? result.next : result;
      if (result && typeof result === "object" && typeof result.message === "string") {
        resolvedMsg = result.message;
      }
      await chrome.storage.local.set({ customKeywords: next });
      keywords = next;
    });
    renderKeywordsModal();
    if ($("kwDialogStatus") && resolvedMsg) $("kwDialogStatus").textContent = resolvedMsg;
    return true;
  } catch (err) {
    if ($("kwDialogStatus")) {
      $("kwDialogStatus").textContent = "保存屏蔽词失败：" + (err?.message || "请重试");
    }
    return false;
  } finally {
    kwMutating = false;
    setKwControlsDisabled(false);
  }
}

function renderKeywordsModal() {
  if (!$("kwGlobalList") || !$("kwWorkGroups")) return;
  const makeTag = (word, onRemove) => {
    const chip = node("span", word, "kw-chip");
    const del = node("button", "×");
    del.type = "button";
    del.setAttribute("aria-label", "删除屏蔽词 " + word);
    del.onclick = () => {
      if (kwMutating) return;
      del.disabled = true;
      onRemove().finally(() => { del.disabled = false; });
    };
    chip.append(del);
    return chip;
  };
  const globals = cleanKeywordList(keywords?.global);
  $("kwGlobalList").replaceChildren(
    ...(globals.length
      ? globals.map(word => makeTag(word, () => mutateCustomKeywords(cur => ({
          ...cur,
          global: cur.global.filter(w => w.toLowerCase() !== word.toLowerCase()),
        }), `已移除全局屏蔽词「${word}」。`)))
      : [node("small", "暂无全局屏蔽词。")])
  );
  const workEntries = Object.entries(cleanWorkKeywordsMap(keywords?.works));
  $("kwWorkGroups").replaceChildren(...workEntries.map(([workKey, arr]) => {
    const box = node("div", "", "kw-group");
    const rowTitle = rows.find(r => r.key === workKey)?.title || workKey.replace(/^pack:/, "知识包 ");
    box.append(node("h3", `作品专属：${rowTitle}`));
    const tags = node("div", "", "kw-tags");
    tags.replaceChildren(...arr.map(word => makeTag(word, () => mutateCustomKeywords(cur => {
      const rest = (cur.works[workKey] || []).filter(w => w.toLowerCase() !== word.toLowerCase());
      if (rest.length) cur.works[workKey] = rest;
      else delete cur.works[workKey];
      return cur;
    }, `已移除「${rowTitle}」屏蔽词「${word}」。`))));
    box.append(tags);
    return box;
  }));
}

const KEYWORD_PRESETS = {
  knife: {
    label: "预警/发刀词",
    words: ["前面有多甜", "准备纸巾", "刀子预警", "便当预警", "提前上香", "全员发刀"],
  },
  meta: {
    label: "原作/多周目黑话",
    words: ["二周目", "多周目", "原作党", "漫画党", "小说党", "懂的都懂"],
  },
  ending: {
    label: "结局/身份剧透",
    words: ["真实身份", "幕后黑手", "真凶是", "大结局", "全员团灭", "最后死了"],
  },
};

if ($("manageKeywords") && $("keywordsDialog")) {
  $("manageKeywords").onclick = () => {
    if ($("kwDialogStatus")) $("kwDialogStatus").textContent = "";
    renderKeywordsModal();
    $("keywordsDialog").showModal();
  };
  $("closeKwDialog").onclick = () => $("keywordsDialog").close();
  const submitGlobalKeywords = async () => {
    const raw = ($("kwBatchInput").value || "").trim();
    if (!raw) {
      if ($("kwDialogStatus")) $("kwDialogStatus").textContent = "请输入至少一个屏蔽词。";
      return;
    }
    const parts = raw.split(/[,，、\r\n]+/).map(s => s.trim()).filter(Boolean);
    if (!parts.length) return;
    let added = 0;
    const ok = await mutateCustomKeywords(cur => {
      const seen = new Set(cur.global.map(w => w.toLowerCase()));
      const nextGlobal = [...cur.global];
      let dupes = 0, tooLong = 0, capped = 0;
      for (const part of parts) {
        const clean = normalizeKeyword(part);
        if (!clean) continue;
        if (clean.length > MAX_KEYWORD_LEN) { tooLong++; continue; }
        const lower = clean.toLowerCase();
        if (seen.has(lower)) { dupes++; continue; }
        if (nextGlobal.length >= MAX_KEYWORDS) { capped++; continue; }
        seen.add(lower);
        nextGlobal.push(clean);
        added++;
      }
      const notesList = [];
      if (dupes) notesList.push(`跳过 ${dupes} 条重复`);
      if (tooLong) notesList.push(`忽略 ${tooLong} 条超 ${MAX_KEYWORD_LEN} 字`);
      if (capped) notesList.push(`超出上限 ${MAX_KEYWORDS} 条未加入 ${capped} 条`);
      const suffix = notesList.length ? `（${notesList.join("，")}）` : "";
      const message = added > 0
        ? `已新增 ${added} 条并同步至播放页屏蔽规则${suffix}。`
        : `未新增屏蔽词${suffix || "（词条无效）"}。`;
      return { next: { ...cur, global: nextGlobal }, message };
    });
    if (ok && added > 0) $("kwBatchInput").value = "";
  };
  $("kwAddGlobal").onclick = submitGlobalKeywords;
  $("kwBatchInput")?.addEventListener("keydown", event => {
    if (event.isComposing || event.keyCode === 229) return;
    if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
      event.preventDefault();
      submitGlobalKeywords();
    }
  });
  document.querySelectorAll(".kw-preset-btn").forEach(btn => {
    btn.addEventListener("click", async () => {
      const preset = KEYWORD_PRESETS[btn.dataset.preset];
      if (!preset) return;
      await mutateCustomKeywords(cur => {
        const beforeCount = cur.global.length;
        const merged = cleanKeywordList([...cur.global, ...preset.words]);
        const added = Math.max(0, merged.length - beforeCount);
        const message = added > 0
          ? `已导入「${preset.label}」预设（新增 ${added} 条，已同步至播放页）。`
          : cur.global.length >= MAX_KEYWORDS
            ? `全局屏蔽词已达 ${MAX_KEYWORDS} 条上限，未能导入「${preset.label}」。`
            : `「${preset.label}」预设词条已全部在列。`;
        return { next: { ...cur, global: merged }, message };
      });
    });
  });
  if ($("kwExportBtn")) {
    $("kwExportBtn").onclick = () => {
      try {
        const cleanGlobals = cleanKeywordList(keywords?.global);
        const cleanWorks = cleanWorkKeywordsMap(keywords?.works);
        const payload = { format: "spoilerlock-keywords-v1", global: cleanGlobals, works: cleanWorks };
        const url = URL.createObjectURL(new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" }));
        const a = document.createElement("a");
        a.href = url;
        a.download = "spoilerlock-keywords.json";
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 10000);
        if ($("kwDialogStatus")) {
          const workCount = Object.values(cleanWorks).reduce((s, arr) => s + arr.length, 0);
          $("kwDialogStatus").textContent = `已导出 ${cleanGlobals.length} 条全局词与 ${workCount} 条作品词。`;
        }
      } catch (err) {
        if ($("kwDialogStatus")) $("kwDialogStatus").textContent = "导出失败：" + (err?.message || "请重试");
      }
    };
  }
}
