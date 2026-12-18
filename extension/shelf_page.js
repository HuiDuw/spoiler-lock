"use strict";
const $ = id => document.getElementById(id);
const {episode, stats, clock, link} = WatchShelf;
let rows = [], filter = "all", editing = null;
const policies = {protect:"保护优先", balanced:"平衡", off:"基础"};
const statusNames = {hold:"搁置", dropped:"弃番"};
const notify = text => { $("notice").textContent = text; };
function node(tag, text, cls) {
  const element = document.createElement(tag);
  if (text) element.textContent = text;
  if (cls) element.className = cls;
  return element;
}
function card(row) {
  const waiting = WatchShelf.pending(row), source = sources[row.key];
  const ep = episode(row), {completed, highest} = stats(row);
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
  if (waiting) {
    const remove = node("button","移除");
    remove.onclick = async () => {
      if (!confirm("移出《"+row.title+"》并清除排期？")) return;
      try { await commit({type:"remove",key:row.key}); } catch (err) { notify(err.message); }
    };
    actions.append(bind,schedule,remove);
  } else {
    const resume = node("a",ep.done ? "重看本集" : "继续观看");
    resume.href = link(ep,ep.done);
    resume.target = "_blank";
    resume.rel = "noreferrer";
    const manage = node("button","管理");
    manage.onclick = () => openEditor(row);
    actions.append(resume,manage,bind,schedule);
  }
  article.append(num,info,meter,actions);
  return article;
}
function render() {
  const first = rows.find(r => !WatchShelf.pending(r) && !statuses[r.key]) || rows.find(r => !WatchShelf.pending(r));
  $("empty").hidden = !!rows.length;
  $("manage").hidden = !first;
  $("export").disabled = !rows.length;
  if ($("exportMarkdown")) $("exportMarkdown").disabled = !rows.length;
  if (first) {
    const ep = episode(first);
    $("kicker").textContent = "最近观看　/　" + (first.active ? "本机记录" : "记录已暂停");
    $("headline").textContent = first.title;
    $("detail").textContent = `第 ${ep.number} 集　·　上次 ${clock(ep.at)}　·　最远 ${clock(ep.peak)}`;
    $("continue").href = link(ep,ep.done);
    $("continue").textContent = ep.done ? "▶　重看本集" : "▶　继续观看";
    $("manage").onclick = () => openEditor(first);
  } else {
    $("kicker").textContent = "本机追番";
    $("headline").textContent = rows.length ? "有 "+rows.length+" 部作品待看" : "从喜欢的第一部开始";
    $("detail").textContent = rows.length ? "在 B 站播放页加入追番后，点击下方「关联进度」以合并记录。" : "点击「搜番追番」加入待看，或从 B 站正片开始记录。";
    $("continue").href = "https://www.bilibili.com/anime/";
    $("continue").textContent = "去 B 站找番 ↗";
  }
  const search = $("search").value.trim().toLowerCase();
  const sortBy = $("sortBy")?.value || "recent";
  const visible = rows.filter(row => {
    const source = sources[row.key];
    const st = statuses[row.key] || "";
    const noteText = notes[row.key]?.note || "";
    if (![row.title,source?.title,source?.original,noteText].some(name => name?.toLowerCase().includes(search))) return false;
    if (filter === "all") return true;
    if (filter === "hold" || filter === "dropped") return st === filter;
    if (WatchShelf.pending(row)) return filter === "pending";
    if (filter === "paused") return !row.active && !st;
    if (filter === "done") return stats(row).finished;
    return filter === "watching" && row.active && !st && !stats(row).finished;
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
  return {title,total,policy,active,at:ep.at,peak:ep.peak,done:ep.done};
}
function selectEpisode() {
  const ep = episode(editing,Number($("ep").value));
  $("at").value = clock(ep.at);
  $("peak").value = clock(ep.peak);
  $("done").checked = ep.done;
  $("replay").href = link(ep,true);
  $("resume").href = link(ep);
  $("error").textContent = "";
}
function openEditor(row) {
  editing = row;
  $("title").value = row.title;
  $("total").value = row.total;
  $("total").disabled = row.key.startsWith("pack:");
  $("active").checked = row.active;
  $("policy").value = row.policy;
  $("workStatus").value = statuses[row.key] || "";
  $("workScore").value = String(notes[row.key]?.score || 0);
  $("workNote").value = notes[row.key]?.note || "";
  $("ep").replaceChildren(...[...row.episodes].sort((a,b) => a.number-b.number)
    .map(e => new Option("第 " + e.number + " 集" + (e.done ? " ✓" : ""),String(e.number))));
  $("ep").value = row.latest;
  selectEpisode();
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
  const number = Number($("ep").value);
  const before = fields(editing,episode(editing,number));
  $("save").disabled = true;
  try {
    const workStatus = $("workStatus").value;
    await commit({type:"edit",key:editing.key,number,before,title:$("title").value.trim(),
      total:$("total").valueAsNumber,policy:$("policy").value,
      active:workStatus ? false : $("active").checked,
      status:workStatus,
      score:Number($("workScore").value || 0),
      note:$("workNote").value.trim(),
      at:seconds("at"),peak:seconds("peak"),done:$("done").checked});
    $("editor").close();
    notify("修改已保存到本机。");
  } catch (err) { $("error").textContent = err.message; }
  finally { $("save").disabled = false; }
};
$("remove").onclick = async () => {
  if (!confirm("移出《" + editing.title + "》并删除本机所有分集记录、作品偏好、正片核对、自动刷新、排期和观看时长？")) return;
  try {
    await commit({type:"remove",key:editing.key});
    $("editor").close();
    notify("已移出追番并停止记录。");
  } catch (err) { $("error").textContent = err.message; }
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
let batchCandidates = [];
function renderBatchEntries(parsed, summaryPrefix = "") {
  batchCandidates = parsed;
  const container = $("batchMatches");
  container.replaceChildren();
  const existing = new Set(rows.map(r => r.key));
  let matchedCount = 0;
  for (let i = 0; i < parsed.length; i++) {
    const entry = parsed[i];
    const row = node("label", "", "batch-row");
    const chk = document.createElement("input");
    chk.type = "checkbox";
    chk.dataset.idx = String(i);
    const already = entry.matched && existing.has("bgm:" + entry.matched.id);
    chk.disabled = !entry.matched || already;
    chk.checked = !!(entry.matched && !already);
    if (chk.checked) matchedCount++;
    const labelText = entry.matched
      ? `《${entry.matched.title}》 (${entry.matched.eps || entry.totalHint || "?"}集)`
      : `未匹配：${entry.line}`;
    row.append(chk, document.createTextNode(labelText));
    const extras = [];
    if (entry.score) extras.push("★" + entry.score);
    if (entry.status) extras.push(statusNames[entry.status] || entry.status);
    if (already) extras.push("已在片单");
    else if (entry.matched) extras.push("Bangumi #" + entry.matched.id);
    if (extras.length) row.append(node("small", extras.join(" · ")));
    container.append(row);
  }
  $("batchStatus").textContent = parsed.length
    ? `${summaryPrefix}共 ${parsed.length} 条，可新增 ${matchedCount} 部`
    : "未解析到有效作品记录。";
  $("confirmBatch").disabled = matchedCount === 0;
}
async function previewBatchImport() {
  if (typeof catalogReady !== "undefined") await catalogReady;
  const text = $("batchInput").value;
  if (!text.trim()) {
    $("batchMatches").replaceChildren();
    $("batchStatus").textContent = "请先粘贴至少一行作品名。";
    $("confirmBatch").disabled = true;
    return;
  }
  const parsed = AnimeCatalog.parseBatchLines(text, typeof index !== "undefined" ? index : []);
  renderBatchEntries(parsed);
}
if ($("batchImport")) {
  $("batchImport").onclick = () => {
    batchCandidates = [];
    $("batchMatches").replaceChildren();
    $("batchStatus").textContent = "";
    $("confirmBatch").disabled = true;
    $("batchDialog").showModal();
  };
  $("closeBatch").onclick = $("cancelBatch").onclick = () => $("batchDialog").close();
  $("previewBatch").onclick = () => previewBatchImport().catch(() => {});
  if ($("importExternalFile") && $("externalFileInput")) {
    $("importExternalFile").onclick = () => $("externalFileInput").click();
    $("externalFileInput").onchange = async () => {
      const file = $("externalFileInput").files[0];
      if (!file) return;
      try {
        if (typeof catalogReady !== "undefined") await catalogReady;
        const text = await file.text();
        const idx = typeof index !== "undefined" ? index : [];
        const isXml = /\.xml$/i.test(file.name) || text.trimStart().startsWith("<");
        const parsed = isXml
          ? AnimeCatalog.parseMalXml(text, idx, 50)
          : AnimeCatalog.parseCsvWatchlist(text, idx, 50);
        const prefix = (isXml ? "MAL XML" : "CSV/TSV") + (parsed.truncated ? `（已截取前 50/${parsed.totalParsed} 条）` : " ") ;
        renderBatchEntries(parsed.entries, prefix);
      } catch (err) {
        $("batchStatus").textContent = err.message || "文件解析失败";
      } finally {
        $("externalFileInput").value = "";
      }
    };
  }
  $("batchMatches").onchange = () => {
    const checked = $("batchMatches").querySelectorAll("input:checked").length;
    $("confirmBatch").disabled = checked === 0;
  };
  $("confirmBatch").onclick = async () => {
    const picked = [...$("batchMatches").querySelectorAll("input:checked")]
      .map(el => batchCandidates[Number(el.dataset.idx)])
      .filter(c => c?.matched)
      .map(c => ({
        source: c.matched,
        totalHint: c.totalHint,
        status: c.status || "",
        score: c.score || 0,
        note: c.note || "",
      }));
    if (!picked.length) return;
    $("confirmBatch").disabled = true;
    try {
      const { added, skipped } = await commit({ type: "batchAdd", items: picked });
      $("batchDialog").close();
      notify(`批量加番完成：新增 ${added} 部待看` + (skipped ? `，跳过 ${skipped} 部。` : "。"));
    } catch (err) {
      $("batchStatus").textContent = err.message;
    } finally {
      $("confirmBatch").disabled = false;
    }
  };
}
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
  if (!confirm("备份含作品名、分集进度、追番状态、评分笔记、自定义屏蔽词、偏好、续看路径，以及已保存的排期、关联资料、正片核对和近 30 天观看时长（不含通知/自动刷新权限与时长开关），仅供个人使用。继续导出？")) return;
  const bundle = WatchShelf.backupBundle({rows,plans,sources,updates,activity,statuses,keywords,notes});
  const blob = new Blob([JSON.stringify(bundle)],{type:"application/json"});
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
      ? "将同步恢复新导入作品的排期、关联资料、正片核对与近 30 天时长；桌面提醒、自动刷新与自动记录默认关闭。"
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
