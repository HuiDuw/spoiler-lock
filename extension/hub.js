"use strict";
const $ = id => document.getElementById(id);
const el = (tag, value, cls) => {
  const node = document.createElement(tag);
  if (value != null) node.textContent = value;
  if (cls) node.className = cls;
  return node;
};
const hub = SpoilerHub;
const storage = chrome.storage.local;
const keys = ["hubCatalog","hubPacks","customPacks","hubChecked","watchList","watchSources","watchStatuses"];
let local, registry, saved, filter = "all", sortOrder = "default", busy = false;
let coverage = {};
let reloadSeq = 0;
const openDetails = new Set();
const focusId = () => location.hash.slice(1);
const normText = x => String(x || "").normalize("NFKC").toLowerCase().replace(/[\u200b-\u200f\ufeff《》\s]/gu,"");
function formatError(e) {
  const name = e?.name;
  if (name === "TypeError" || name === "TimeoutError" || name === "AbortError") {
    return "网络不可用或响应无效，请稍后重试。";
  }
  return e?.message || String(e || "未知错误");
}
const message = (value, level = false) => {
  const status = $("status");
  status.hidden = !value;
  status.textContent = value;
  status.classList.toggle("error", level === true || level === "error");
  status.classList.toggle("warn", level === "warn");
};

// Decorative geometric book covers. Only packaged shapes and palette values are used.
function cover(id) {
  const art = [
    ["#164f49","#85bda5","#fce6ad",'<circle cx="44" cy="24" r="10" fill="var(--b)"/><path d="M0 62 30 21 68 69V88H0" fill="var(--a)"/><path d="m0 70 17-21 16 20 20-30 20 36v14H0" fill="var(--c)"/>'],
    ["#553e67","#c4a6d0","#fff1c9",'<circle cx="34" cy="43" r="23" fill="none" stroke="var(--a)" stroke-width="1.5"/><path d="M34 7 40 36 64 43 40 50 34 79 28 50 4 43 28 36Z" fill="var(--b)"/>'],
    ["#35436a","#98b9dc","#ffe8ae",'<path d="M43 11a29 29 0 1 0 17 48A28 28 0 0 1 43 11" fill="var(--a)"/><circle cx="49" cy="34" r="7" fill="var(--b)"/>'],
    ["#743b2c","#e69e67","#ffe6b6",'<g fill="none" stroke="var(--a)" stroke-width="2"><circle cx="37" cy="42" r="31"/><circle cx="37" cy="42" r="23" stroke-dasharray="2 3"/><circle cx="37" cy="42" r="17"/></g><path d="M37 21v21l16 7" fill="none" stroke="var(--b)" stroke-width="3"/>'],
    ["#115065","#5fa7ab","#ffeece",'<circle cx="24" cy="26" r="10" fill="var(--b)"/><path d="M0 51Q14 38 34 51T68 51V88H0" fill="var(--a)"/><path d="M0 65Q14 52 34 65T68 65" stroke="var(--b)" stroke-width="2" fill="none"/>']
  ];
  const index = ["frieren_s1","madoka_magica","re_zero","steins_gate","tide_letters"].indexOf(id);
  const key = String(id || "");
  const [c,a,b,shape] = art[index < 0 ? key.length % art.length : index];
  const node = el("div",null,"cover");
  node.setAttribute("aria-hidden","true");
  node.innerHTML = '<svg viewBox="0 0 68 88" style="--a:'+a+';--b:'+b+';--c:'+c+'"><rect width="68" height="88" fill="'+c+'"/>'+shape+'<path d="M5 0v88" stroke="white" opacity=".25"/></svg>';
  return node;
}
function sourceFor(id, state) {
  const base = local.packs.find(p => p.id === id && p.builtin);
  const installed = state.hubPacks?.[id]?.entry;
  const active = !installed || (base && hub.compare(base.version,installed.version) >= 0) ? base : installed;
  return {base,installed,active,custom:Object.hasOwn(state.customPacks || {},id)};
}
function factCount(row) {
  const {p,custom,installed} = row;
  // Never apply an older snapshot's count to an updated catalog entry or a custom override.
  const pack = custom ? saved.customPacks?.[p.id] :
    installed?.sha256 === p.sha256 ? saved.hubPacks?.[p.id]?.pack : null;
  if (pack && Array.isArray(pack.facts)) {
    const total = pack.total_episodes;
    if (!Number.isInteger(total) || total <= 0) return null;
    const count = new Set(pack.facts.map(f => f?.revealed_at_ep).filter(n => Number.isInteger(n) && n > 0 && n <= total)).size;
    return {count,total};
  }
  const count = coverage[p.sha256];
  return !custom && Number.isInteger(count) && count >= 0 && count <= p.episodes ? {count,total:p.episodes} : null;
}
function rows() {
  const entries = new Map(registry.packs.map(p => [p.id,p]));
  for (const p of local.packs) if (p.builtin && !entries.has(p.id)) entries.set(p.id,p);
  for (const item of Object.values(saved.hubPacks || {})) {
    if (item?.entry?.id && !entries.has(item.entry.id)) entries.set(item.entry.id,item.entry);
  }
  return Array.from(entries.values(), p => {
    const source = sourceFor(p.id,saved);
    const update = !source.custom && source.active && hub.compare(p.version,source.active.version)>0;
    return {p,...source,update};
  }).sort((a, b) => {
    const focusDiff = Number(b.p.id === focusId()) - Number(a.p.id === focusId());
    if (focusDiff) return focusDiff;
    if (sortOrder === "episodes_desc") return (b.p.episodes - a.p.episodes) || a.p.title.localeCompare(b.p.title, "zh-CN");
    if (sortOrder === "episodes_asc") return (a.p.episodes - b.p.episodes) || a.p.title.localeCompare(b.p.title, "zh-CN");
    if (sortOrder === "title") return a.p.title.localeCompare(b.p.title, "zh-CN");
    return 0;
  });
}

function render() {
  const data = rows();
  const matchedList = hub.matchWatchList(saved.watchList || [], registry.packs, saved.watchSources || {});
  const missingMatched = matchedList.filter(m => {
    if (saved.watchStatuses?.[m.rowKey] === "dropped") return false;
    const src = sourceFor(m.entry.id, saved);
    return !src.active && !src.custom;
  });
  const updatable = data.filter(r => r.update).map(r => r.p);
  const main = document.querySelector("main");
  if (main) main.setAttribute("aria-busy", String(busy));

  const watchBanner = $("watchMatches");
  if (watchBanner) {
    watchBanner.hidden = !missingMatched.length;
    if (missingMatched.length) {
      const names = missingMatched.slice(0, 4).map(m => `《${m.entry.title}》`).join("、") + (missingMatched.length > 4 ? " 等" : "");
      $("watchMatchText").textContent = `你的追番片单中有 ${missingMatched.length} 部作品可启用专属知识包：${names}（仅本地匹配，不上传片单）。`;
      $("installMatched").disabled = busy;
      $("installMatched").onclick = () => run(() => installBatch(missingMatched.map(m => m.entry), "安装"));
    }
  }
  const updateAllBtn = $("updateAll");
  if (updateAllBtn) {
    updateAllBtn.hidden = !updatable.length;
    updateAllBtn.disabled = busy;
    if (updatable.length) {
      updateAllBtn.textContent = `一键更新全部 (${updatable.length})`;
      updateAllBtn.onclick = () => run(() => installBatch(updatable, "更新"));
    }
  }

  const tests = {all:() => true, installed:r => r.active || r.custom, optional:r => !r.p.builtin, updates:r => r.update};
  for (const tab of document.querySelectorAll("nav button")) {
    const key = tab.dataset.filter;
    tab.setAttribute("aria-pressed",key===filter);
    tab.textContent = {all:"全部",installed:"已启用",optional:"可选扩展",updates:"可更新"}[key]+"  "+data.filter(tests[key]).length;
  }
  const time = saved.hubChecked ? new Date(saved.hubChecked).toLocaleString("zh-CN",{month:"numeric",day:"numeric",hour:"2-digit",minute:"2-digit"})+" 已检查" : "离线目录";
  $("revision").textContent = "r"+registry.revision+" · "+time;
  const q = normText($("query").value);
  // 在清空列表前同步快照当前展开的校验详情，避免 <details> 异步 toggle 事件尚未派发导致状态丢失。
  for (const d of $("list").querySelectorAll("details")) {
    const id = d.closest("article")?.dataset.id;
    if (!id) continue;
    if (d.open) openDetails.add(id);
    else openDetails.delete(id);
  }
  $("list").replaceChildren();
  for (const row of data.filter(tests[filter])) {
    const {p,base,installed,active,custom,update} = row;
    if (q && ![p.id,p.title,...(p.aliases || [])].some(x => normText(x).includes(q))) continue;
    const item = el("article",null,"entry");
    item.dataset.id = p.id;
    item.classList.toggle("recommended",p.id===focusId());
    const body = el("div",null,"body"), info = el("div",null,"info");
    const detail = el("details");
    detail.open = openDetails.has(p.id);
    const timing = p.timed === 0 ? "按集解锁" : p.timed === p.episodes ? "秒级解锁" : p.timed+" 集有时间轴";
    info.append(el("span",p.edition),el("span",p.episodes+" 集"),el("span",timing,p.timed ? "timed" : ""));
    const facts = factCount(row);
    if (facts) {
      const label = el("span",`${custom ? "手动包" : update ? "新版" : ""}剧情事实 ${facts.count}/${facts.total} 集`,"factCount");
      label.title = "每集至少一条剧情事实即计入。有助于了解问答和前情提要可用的资料量。";
      info.append(label);
    }
    detail.append(el("summary","v"+p.version+"　·　"+(p.bytes/1024).toFixed(1)+" KB　·　校验信息"),
      el("p",p.id+" · SpoilerPack "+p.schema+" · SHA-256 "+p.sha256));
    body.append(el("h2",p.title),info,detail);
    const actions = el("div",null,"actions");
    function button(text,action,cls,skipWrap = false) {
      const b = el("button",text,cls);
      b.disabled = busy;
      b.onclick = skipWrap ? action : () => run(action);
      actions.append(b);
    }
    if (custom) {
      actions.append(el("span","手动导入优先","badge"),el("small","可在扩展弹窗移除手动包"));
    } else if (update) {
      actions.append(el("small","当前 v"+active.version));
      button("更新到 v"+p.version,() => install(p),"primary");
    } else if (active) {
      actions.append(el("span",active===base ? "内置" : "已安装","badge"));
    } else {
      button("安装并启用",() => install(p),"primary");
      if (isSeed(p)) actions.append(el("small","可离线安装"));
    }
    if (installed) button(base ? "恢复内置" : "移除",() => confirmRemove(p,installed),"secondary",true);
    if (active || custom) {
      const link = el("a", "剧情档案 ↗", "dossier-link");
      // A recommendation can use fuzzy titles. Only the dossier may resolve viewing progress.
      link.href = `dossier.html?pack=${encodeURIComponent(p.id)}`;
      actions.append(link);
    }
    item.append(cover(p.id),body,actions);
    $("list").append(item);
  }
  $("empty").hidden = !!$("list").childElementCount;
  const emptyHints = {
    updates: "当前目录中没有待更新的知识包。",
    installed: "还没有已启用的知识包。",
    optional: "当前没有可选扩展包。",
  };
  $("empty").textContent = q ? "没有匹配项，试试其他名称或清空搜索。" : (emptyHints[filter] || "暂无知识包。");
}

async function reload() {
  const seq = ++reloadSeq;
  const next = await storage.get(keys);
  // 丢弃过期并发读取，避免旧快照覆盖新状态。
  if (seq !== reloadSeq) return;
  saved = next;
  registry = hub.latest(local,saved.hubCatalog);
  render();
}
async function run(action) {
  if (busy) return;
  busy = $("refresh").disabled = true;
  render();
  try { await action(); }
  catch(e) {
    message(formatError(e) + " 本地知识包保持不变。", true);
  } finally {
    busy = $("refresh").disabled = false;
    try {
      await reload();
    } catch (reloadErr) {
      render();
      if ($("status").hidden) message("刷新目录状态失败：" + formatError(reloadErr), true);
    }
    if (!$("status").hidden) $("status").scrollIntoView({block:"nearest"});
  }
}
function locked(action) {
  return navigator.locks.request("spoilerlock-hub", async () => {
    const state = await storage.get(keys);
    return action(state,hub.latest(local,state.hubCatalog));
  });
}
async function checkUpdates() {
  message("正在向 GitHub 核对目录…");
  const remote = await hub.refresh();
  await locked(async (state,current) => {
    hub.advance(current,remote);
    for (const p of remote.packs) {
      const installed = sourceFor(p.id,state).active;
      if (installed) hub.upgrade(installed,p);
    }
    await storage.set({hubCatalog:remote,hubChecked:Date.now()});
  });
  await reload();
  const n = rows().filter(r => r.update).length;
  message(n ? "发现 "+n+" 个可更新的知识包，请选择要更新的作品。" : "已核对 GitHub 目录，当前没有待更新的知识包。");
}
function isSeed(p) {
  return p.id===hub.seed && local.packs.some(item => item.id===p.id && item.sha256===p.sha256);
}
async function applyPack(p) {
  let data;
  if (isSeed(p)) {
    const seedResp = await fetch("assets/hub_seed.json");
    if (!seedResp.ok) throw Error("离线种子包读取失败");
    data = await seedResp.arrayBuffer();
  } else {
    data = await hub.fetchPack(p);
  }
  const pack = await hub.verify(p,data,validatePack);
  await locked(async (state,current) => {
    const latest = current.packs.find(x => x.id===p.id);
    if (!latest || latest.sha256!==p.sha256 || latest.version!==p.version) throw Error("目录已变化，请重试。");
    const {active,custom} = sourceFor(p.id,state);
    if (custom) throw Error("已有同 ID 手动包。");
    if (active) hub.upgrade(active,p);
    await storage.set({hubPacks:{...state.hubPacks,[p.id]:{entry:p,pack}}});
  });
}
async function install(p) {
  message("正在获取并校验《"+p.title+"》…");
  await applyPack(p);
  message("《"+p.title+"》v"+p.version+" 已校验并启用。刷新已打开的播放页可重新过滤弹幕。");
}
async function installBatch(entries, actionLabel = "安装") {
  const unique = Array.from(new Map(entries.filter(p => p?.id).map(p => [p.id, p])).values());
  if (!unique.length) return;
  let ok = 0;
  const failed = [];
  for (const p of unique) {
    message(`正在${actionLabel}《${p.title}》（${ok + failed.length + 1}/${unique.length}）…`);
    try {
      await applyPack(p);
      ok++;
    } catch (err) {
      failed.push(`《${p.title}》(${formatError(err)})`);
    }
  }
  const failSuffix = failed.length > 2 ? " 等" : "";
  const summary = `已${actionLabel}并校验 ${ok} 部知识包` +
    (failed.length ? `；失败 ${failed.length} 部：${failed.slice(0, 2).join("、")}${failSuffix}` : "。刷新已打开的播放页可重新过滤弹幕。");
  const level = failed.length === 0 ? false : ok === 0 ? "error" : "warn";
  message(summary, level);
}
function confirmRemove(p, previous) {
  if (busy) return;
  if (!confirm("移除《"+p.title+"》的 Hub 副本？内置包和手动包将保留。")) return;
  run(() => remove(p, previous));
}
async function remove(p,previous) {
  await locked(async state => {
    const entries = {...(state.hubPacks || {})};
    if (entries[p.id]?.entry?.sha256 !== previous.sha256) throw Error("安装状态已变化，请重试。");
    delete entries[p.id];
    await storage.set({hubPacks:entries});
  });
  message("已移除 Hub 副本。");
}

async function init() {
  const [regResp,counts] = await Promise.all([
    fetch("assets/registry.json"),
    fetch("assets/pack_coverage.json").then(resp => resp.json()).catch(() => null)
  ]);
  coverage = counts || {};
  if (!regResp.ok) throw Error("目录加载失败 (HTTP " + regResp.status + ")");
  local = hub.catalog(await regResp.json());
  await reload();
  $("refresh").onclick = () => run(checkUpdates);
  $("query").oninput = render;
  if ($("sortOrder")) $("sortOrder").onchange = () => { sortOrder = $("sortOrder").value; render(); };
  for (const tab of document.querySelectorAll("nav button")) tab.onclick = () => { filter=tab.dataset.filter; render(); };
  window.addEventListener("hashchange", render);
  chrome.storage.onChanged.addListener((changes,area) => {
    if (area==="local" && keys.some(k => changes[k]) && !busy) reload().catch(() => {});
  });
}
init().catch(e => {
  $("refresh").disabled = true;
  message("无法加载本地目录。" + formatError(e), true);
});
