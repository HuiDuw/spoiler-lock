"use strict";
const $ = id => document.getElementById(id);
const {episode, stats, clock, link} = WatchShelf;
let rows = [], filter = "all", editing = null;
let resumeByKey = new Map();
const policies = {protect:"保护优先", balanced:"平衡", off:"基础"};
const statusNames = {hold:"搁置", dropped:"弃番"};
const notify = text => { $("notice").textContent = text; };
function offerPending(title) {
  notify(`已把《${title}》加入待看。`);
  $("notice").append(actionButton("查看待看",showPending));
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
    actions.append(bind,manage,schedule);
  } else {
    const skipped = updates[row.key]?.skipped?.includes(ep.number);
    const resume = node("a",ep.done ? "重看本集" : skipped || statusTag ? "打开本集" : "继续观看");
    resume.href = link(ep,ep.done);
    resume.target = "_blank";
    resume.rel = "noreferrer";
    actions.append(resume,manage,bind,schedule);
  }
  article.append(num,info,meter,actions);
  return article;
}
function renderLibrary(board) {
  const {resume,catchup,missing,agenda,report} = board;
  resumeByKey = new Map(resume.map(({row,episode}) => [row.key,episode]));
  const pick = resume[0];
  const first = pick?.row || catchup[0]?.item.row || rows.find(r => !WatchShelf.pending(r) && !statuses[r.key]);
  const manageRow = first || (rows.length === 1 ? rows[0] : null);
  $("empty").hidden = !!rows.length;
  $("manage").hidden = !manageRow;
  $("manage").textContent = first ? "管理进度" : "管理作品";
  $("manage").onclick = () => openEditor(manageRow,pick?.episode.number);
  $("export").disabled = !rows.length;
  if ($("exportMarkdown")) $("exportMarkdown").disabled = !rows.length;
  $("queueHint").hidden = !resume.length && !missing && !agenda.length;
  $("queueDigest").replaceChildren(...[
    resume.length && `续看 ${resume.length} 部`, missing && `待补 ${missing} 集`,
    agenda.length && `排期 ${agenda.length} 部`
  ].filter(Boolean).map(label => node("span",label)));
  const go = $("continue");
  go.target = "_self";
  go.onclick = null;
  $("findAnime").hidden = !!first || !!rows.length && !report.pending;
  $("libraryView").querySelector(".filters").hidden = !rows.length;
  if (pick) {
    const ep = pick.episode, latest = episode(first);
    $("kicker").textContent = "继续观看　/　" + (first.active ? "本机记录" : "记录已暂停");
    $("headline").textContent = first.title;
    $("detail").textContent = `第 ${ep.number} 集　·　上次 ${clock(ep.at)}　·　最远 ${clock(ep.peak)}`;
    if (ep !== latest) $("detail").append(node("small",
      `最近播放第 ${latest.number} 集 · ${clock(latest.at)}（${latest.done ? "已看完" : "已跳过"}）`));
    go.href = link(ep);
    go.target = "_blank";
    go.textContent = "▶　继续观看";
  } else if (missing) {
    $("kicker").textContent = "已核对待补";
    $("headline").textContent = first.title;
    $("detail").textContent = `待补 ${catchup[0].numbers.length} 集，最早为第 ${catchup[0].numbers[0]} 集。请在 B 站核对集号。`;
    go.href = "#queue/catchup";
    go.textContent = "查看待补集数 →";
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
    $("detail").textContent = report.pending ? "在 B 站正片的护盾中点击「加入追番」，再回到待看卡片「关联进度」。" :
      rows.length ? "可以在作品的「管理」中恢复追番。" : "先从本地番表挑一部加入待看，或在 B 站正片的护盾中点击「加入追番」。";
    go.href = report.pending ? "#library" : "#season";
    go.textContent = report.pending ? "查看待看 →" : "逛逛新番 →";
    if (report.pending) go.onclick = event => { event.preventDefault(); showPending(); };
  }
  render();
}
function render() {
  const search = $("search").value.trim().toLowerCase();
  const sortBy = $("sortBy")?.value || "recent";
  const visible = rows.filter(row => {
    const source = sources[row.key];
    const st = statuses[row.key] || "";
    const noteText = notes[row.key]?.note || "";
    if (![row.title,source?.title,source?.original,noteText].some(name => name?.toLowerCase().includes(search))) return false;
    if (filter === "all") return true;
    if (filter === "paused") return !st && !WatchShelf.pending(row) && !row.active;
    return filter === WatchShelf.statusOf(row,statuses);
  });
  if (sortBy === "score") {
    visible.sort((a, b) => (notes[b.key]?.score || 0) - (notes[a.key]?.score || 0));
  } else if (sortBy === "progress") {
    const ratio = r => r.total ? stats(r).completed / r.total : (stats(r).completed ? 0.5 : 0);
    visible.sort((a, b) => ratio(b) - ratio(a) || stats(b).completed - stats(a).completed);
  }
  $("cards").replaceChildren(...visible.map(card));
  if (!visible.length && rows.length) $("cards").append(node("p","没有符合条件的作品。"));
  $("tabs").firstElementChild.textContent = "全部 " + rows.length;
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
}
function showRecordingState() {
  const paused = Boolean($("workStatus").value);
  $("statusHint").hidden = !paused;
  $("active").disabled = paused;
  if (paused) $("active").checked = false;
}
$("workStatus").onchange = showRecordingState;
function openEditor(row, number = row.latest) {
  const waiting = WatchShelf.pending(row);
  editing = {row,annotations:WatchShelf.annotations(row.key,statuses,notes)};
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
  return Number(match[1])*60 + Number(match[2]);
}
async function commit(payload) {
  const result = await chrome.runtime.sendMessage({type:"WATCH_LIST",payload});
  if (!result?.ok) throw Error(result?.error || "修改失败，请重试");
  return result;
}
$("editForm").onsubmit = async event => {
  event.preventDefault();
  const context = editing;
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
    await commit({type:"edit",key:row.key,number,before,title:$("title").value.trim(),
      total:$("total").valueAsNumber,status:workStatus,score:Number($("workScore").value || 0),
      note:$("workNote").value.trim(),clearReference:$("clearReference").checked,...playback});
    if (editing !== context) return;
    $("editor").close();
    notify("修改已保存到本机。");
  } catch (err) { if (editing === context) $("error").textContent = err.message; }
  finally { $("save").disabled = $("remove").disabled = false; }
};
$("remove").onclick = async () => {
  const context = editing;
  if (!confirm("移出《" + context.row.title + "》并删除本机分集记录、评分短评、作品屏蔽词、偏好、正片核对、自动刷新、排期和观看时长？")) return;
  $("save").disabled = $("remove").disabled = true;
  try {
    await commit({type:"remove",key:context.row.key});
    if (editing !== context) return;
    $("editor").close();
    notify("已移出追番并停止记录。");
  } catch (err) { if (editing === context) $("error").textContent = err.message; }
  finally { $("save").disabled = $("remove").disabled = false; }
};
$("close").onclick = () => $("editor").close();
$("ep").onchange = selectEpisode;
$("tabs").onclick = event => {
  if (!event.target.dataset.filter) return;
  filter = event.target.dataset.filter;
  for (const button of $("tabs").children) button.setAttribute("aria-pressed",String(button === event.target));
  render();
};
$("search").oninput = render;
if ($("sortBy")) $("sortBy").onchange = render;
if ($("exportMarkdown")) {
  $("exportMarkdown").onclick = () => {
    if (!rows.length) return;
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
  };
}
$("export").onclick = () => {
  if (!confirm("备份含作品名、分集进度、追番状态、评分笔记、导入参考、自定义屏蔽词、防护偏好、续看路径，以及已保存的排期、关联资料、正片核对和近 30 天观看时长。不含新番推荐偏好、通知与自动刷新权限或时长开关。仅供个人使用，继续导出？")) return;
  let text;
  try {
    text = JSON.stringify(WatchShelf.backupBundle({rows,plans,sources,updates,activity,statuses,keywords,notes}));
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
    if (!confirm(`读取到 ${bundle.rows.length} 部作品。将跳过已有作品，${extraHint}继续？`)) return;
    const {added} = await commit({type:"restore",text});
    notify(`已导入 ${added} 部作品，跳过 ${bundle.rows.length-added} 部。可在管理进度中开启自动记录。`);
  } catch (err) { notify("导入失败，请检查备份文件。" + (err instanceof SyntaxError ? "" : err.message)); }
  finally { $("file").value = ""; }
};

function cleanKeywordList(list) {
  if (!Array.isArray(list)) return [];
  const out = [];
  const seen = new Set();
  for (const raw of list) {
    if (typeof raw !== "string") continue;
    const clean = raw.normalize("NFKC").replace(/[\p{Cc}\p{Cf}]/gu, "").replace(/\s+/gu, " ").trim();
    if (!clean || clean.length > 40) continue;
    const key = clean.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(clean);
    if (out.length >= 80) break;
  }
  return out;
}

async function mutateCustomKeywords(updater, statusMsg) {
  await navigator.locks.request("spoilerlock-keywords", async () => {
    const stored = await chrome.storage.local.get({ customKeywords: { global: [], works: {} } });
    const current = {
      global: cleanKeywordList(stored.customKeywords?.global),
      works: { ...(stored.customKeywords?.works || {}) },
    };
    const next = updater(current);
    await chrome.storage.local.set({ customKeywords: next });
    keywords = next;
  });
  renderKeywordsModal();
  if ($("kwDialogStatus") && statusMsg) $("kwDialogStatus").textContent = statusMsg;
}

function renderKeywordsModal() {
  if (!$("kwGlobalList") || !$("kwWorkGroups")) return;
  const makeTag = (word, onRemove) => {
    const chip = node("span", word, "kw-chip");
    const del = node("button", "×");
    del.type = "button";
    del.setAttribute("aria-label", "删除屏蔽词 " + word);
    del.onclick = () => onRemove();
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
  const workEntries = Object.entries(keywords?.works || {}).filter(([, arr]) => Array.isArray(arr) && arr.length);
  $("kwWorkGroups").replaceChildren(...workEntries.map(([workKey, arr]) => {
    const box = node("div", "", "kw-group");
    const rowTitle = rows.find(r => r.key === workKey)?.title || workKey.replace(/^pack:/, "知识包 ");
    box.append(node("h3", `作品专属：${rowTitle}`));
    const tags = node("div", "", "kw-tags");
    tags.replaceChildren(...cleanKeywordList(arr).map(word => makeTag(word, () => mutateCustomKeywords(cur => {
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
  $("kwAddGlobal").onclick = async () => {
    const raw = ($("kwBatchInput").value || "").trim();
    if (!raw) return;
    const parts = raw.split(/[,，、\r\n]+/).map(s => s.trim()).filter(Boolean);
    if (!parts.length) return;
    $("kwBatchInput").value = "";
    await mutateCustomKeywords(cur => ({
      ...cur,
      global: cleanKeywordList([...cur.global, ...parts]),
    }), `已添加并同步至播放页屏蔽规则。`);
  };
  document.querySelectorAll(".kw-preset-btn").forEach(btn => {
    btn.addEventListener("click", async () => {
      const preset = KEYWORD_PRESETS[btn.dataset.preset];
      if (!preset) return;
      let added = 0;
      await mutateCustomKeywords(cur => {
        const beforeCount = cur.global.length;
        const merged = cleanKeywordList([...cur.global, ...preset.words]);
        added = Math.max(0, merged.length - beforeCount);
        return { ...cur, global: merged };
      });
      if ($("kwDialogStatus")) {
        $("kwDialogStatus").textContent = added > 0
          ? `已导入「${preset.label}」预设（新增 ${added} 条，已同步至播放页）。`
          : `「${preset.label}」预设词条已全部在列。`;
      }
    });
  });
  if ($("kwExportBtn")) {
    $("kwExportBtn").onclick = () => {
      const cleanGlobals = cleanKeywordList(keywords?.global);
      const cleanWorks = Object.fromEntries(
        Object.entries(keywords?.works || {})
          .map(([k, list]) => [k, cleanKeywordList(list)])
          .filter(([, list]) => list.length > 0)
      );
      const payload = { format: "spoilerlock-keywords-v1", global: cleanGlobals, works: cleanWorks };
      const url = URL.createObjectURL(new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" }));
      const a = document.createElement("a");
      a.href = url;
      a.download = "spoilerlock-keywords.json";
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      if ($("kwDialogStatus")) {
        const workCount = Object.values(cleanWorks).reduce((s, arr) => s + arr.length, 0);
        $("kwDialogStatus").textContent = `已导出 ${cleanGlobals.length} 条全局词与 ${workCount} 条作品词。`;
      }
    };
  }
}
