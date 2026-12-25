"use strict";
const $ = id => document.getElementById(id);
const el = (tag, value, cls) => {
  const node = document.createElement(tag);
  if (value != null) node.textContent = value;
  if (cls) node.className = cls;
  return node;
};
const split = text => [...new Set(text.split(/[,，、\n]/).map(x => x.trim()).filter(Boolean))];
const clock = ms => {
  if (ms == null) return "集末";
  const pad = n => String(n).padStart(2, "0");
  return pad(Math.floor(ms / 3600000)) + ":" + pad(Math.floor(ms / 60000) % 60) +
    ":" + pad(Math.floor(ms / 1000) % 60) + "." + String(ms % 1000).padStart(3, "0");
};
const files = new Map(), approved = new Set(), cues = new Map(), terms = new Map();
let pack, current, mode, coverage, server, busy = false, dirty = false;
const ai = () => document.querySelector("input[name=mode]:checked").value === "openai";
const modeName = m => m === "openai" ? "AI 提取" : "本地规则";
function notice(message = "", good = false) {
  $("notice").hidden = !message;
  $("notice").classList.toggle("good", good);
  $("notice").textContent = message;
  if (message) $("notice").scrollIntoView({block:"nearest"});
}
async function api(path, data, opts = {}) {
  const init = {};
  if (opts.method) init.method = opts.method;
  if (opts.signal) init.signal = opts.signal;
  if (data !== undefined) {
    init.method = init.method || "POST";
    init.headers = {"Content-Type":"application/json"};
    init.body = JSON.stringify(data);
  }
  const res = await fetch("/api/studio/" + path, init);
  const raw = await res.text();
  let result = {};
  if (raw) {
    try { result = JSON.parse(raw); }
    catch { result = { detail: raw.slice(0, 200) }; }
  }
  if (!res.ok) {
    const err = Array.isArray(result.detail) ? result.detail[0] : null;
    const loc = err && Array.isArray(err.loc) ? err.loc.slice(2).join(" / ") : "";
    throw Error(err ? (loc ? loc + "　" : "") + err.msg : result.detail || `HTTP ${res.status}`);
  }
  return result;
}
async function run(button, label, task) {
  if (busy) return;
  busy = true;
  notice();
  const old = button.textContent;
  button.textContent = label;
  // 构建或异步操作期间同时锁定示例载入与草稿区，保留 #job 以便主动取消任务
  $("create").inert = $("review").inert = $("saved").inert = true;
  $("restart").disabled = $("demo").disabled = true;
  try { await task(); }
  catch (e) { if (e.name !== "AbortError") notice(e.message); }
  finally {
    $("create").inert = $("review").inert = $("saved").inert = false;
    $("restart").disabled = $("demo").disabled = false;
    button.textContent = old;
    busy = false;
  }
}
function privacy() {
  $("fallbackWrap").hidden = !ai();
  const host = server ? server.host + " · " + server.model : "服务器配置的模型";
  $("privacy").textContent = ai() ? "字幕将发送给 " + host + "，可能产生费用。密钥由服务端管理。"
    : "在本地服务按场景分组，保留字幕原文。无需 API 密钥。";
}
$("create").onchange = privacy;
privacy();
api("config").then(data => { server = data; privacy(); }).catch(() => {});
function listFiles() {
  $("fileCount").textContent = files.size + " 个文件";
  $("fileList").replaceChildren();
  for (const name of files.keys()) {
    const line = el("div", null, "row"), remove = el("button","×");
    remove.type = "button";
    remove.setAttribute("aria-label","移除 " + name);
    remove.onclick = () => { files.delete(name); listFiles(); };
    line.append(el("span",name),remove);
    $("fileList").append(line);
  }
}
async function addFiles(items) {
  if (!items.length) return;
  const batch = new Map();
  let totalChars = 0;
  for (const existing of files.values()) totalChars += existing.length;
  try {
    notice();
    for (const file of items) {
      if (files.has(file.name) || batch.has(file.name)) throw Error("已有同名文件，请重命名后再添加：" + file.name);
      if (!/\.(srt|ass|ssa|vtt|txt)$/i.test(file.name)) throw Error("文件格式不支持：" + file.name);
      if (file.size > 40000000 || files.size + batch.size >= 200) throw Error("单次最多导入 200 个文件、1000 万字符。");
      const text = new TextDecoder("utf-8",{fatal:true}).decode(await file.arrayBuffer());
      totalChars += text.length;
      if (totalChars > 10000000) throw Error("字幕总长度超过 1000 万字符，请分批导入。");
      batch.set(file.name, text);
    }
    for (const [name,text] of batch) files.set(name,text);
    listFiles();
  } catch (e) { notice(e instanceof TypeError ? "文件需要使用 UTF-8 编码。" : e.message); }
}
$("files").onchange = async e => { await addFiles([...e.target.files]); e.target.value = ""; };
$("drop").ondragover = e => { e.preventDefault(); $("drop").classList.add("over"); };
$("drop").ondragleave = () => $("drop").classList.remove("over");
$("drop").ondrop = e => { e.preventDefault(); $("drop").ondragleave(); addFiles([...e.dataTransfer.files]); };
let demoSource;
$("demo").onclick = () => {
  if (files.size && !confirm("用示例替换当前的文件和设置？")) return;
  files.clear();
  $("create").reset();
  $("title").value = "潮汐来信";
  $("slug").value = "tide_letters";
  $("hints").value = "小满，阿澈，岚舟";
  files.set("EP01.srt", "1\n00:00:02,040 --> 00:00:05,200\n小满：灯塔今天没有亮。\n\n2\n00:00:06,000 --> 00:00:09,500\n阿澈：去码头看看吧。\n\n3\n00:00:31,020 --> 00:00:35,000\n小满在石阶下发现了一封没有邮票的信。\n");
  files.set("EP02.srt", "1\n00:00:12,000 --> 00:00:16,800\n岚舟：这封信是从旧灯塔寄来的。\n\n2\n00:01:02,000 --> 00:01:05,000\n阿澈翻过信纸，背面是一幅海图。\n");
  demoSource = JSON.stringify(Object.fromEntries(files));
  notice(); privacy(); listFiles();
};
function options() {
  return {title:$("title").value.trim(), pack_id:$("slug").value, mode:ai() ? "openai" : "heuristic",
    character_hints:split($("hints").value), allow_fallback:ai() && $("fallback").checked};
}
const point = item => item.revealed_at_ep * 2147483649 + (item.revealed_at_ms ?? 2147483648);
function indexTerms() {
  terms.clear();
  function register(word, item) {
    const key = word.trim().toLowerCase();
    if (key) terms.set(key, Math.min(terms.get(key) ?? Infinity, point(item)));
  }
  for (const entity of pack.entities) {
    register(entity.name, entity);
    for (const a of entity.aliases) register(a.alias, a);
  }
  for (const t of pack.spoiler_lexicon) register(t.term,t);
}
function issues(f) {
  const errors = [], ms = f.revealed_at_ms;
  if (!f.summary.trim()) errors.push("请填写剧情摘要");
  if (ms != null && (!Number.isInteger(ms) || ms < (f.evidence.end_ms ?? Infinity) || ms > 2147483647))
    errors.push(f.evidence.end_ms == null ? "纯文本证据仅允许在集末解锁"
      : "解锁时间不能早于 " + clock(f.evidence.end_ms) + "，最多保留三位小数");
  const at = point(f), text = [f.summary,...f.tags].join("\n").toLowerCase();
  for (const [term,unlock] of terms) {
    if (unlock <= at || !text.includes(term)) continue;
    const esc = term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const pat = (/^[a-z0-9_]/.test(term) ? "(?<![a-z0-9_])" : "") + esc + (/[a-z0-9_]$/.test(term) ? "(?![a-z0-9_])" : "");
    if (!new RegExp(pat).test(text)) continue;
    errors.push("提前出现「" + term + "」");
  }
  for (const e of pack.entities) if (f.entity_ids.includes(e.id) && point(e) > at)
    errors.push(e.name + " 尚未登场");
  return errors;
}
const episodeFacts = () => pack.facts.filter(f => f.revealed_at_ep === current.revealed_at_ep);
function renderQueue() {
  const ep = current.revealed_at_ep, group = episodeFacts();
  $("episode").replaceChildren();
  for (const [n,stats] of Object.entries(coverage)) {
    const done = pack.facts.filter(f => f.revealed_at_ep === Number(n) && approved.has(f.id)).length;
    $("episode").add(new Option("第 " + n + " 集　" + done + "/" + stats.facts + " 已审", n));
  }
  $("episode").value = ep;
  $("facts").replaceChildren();
  $("timeline").replaceChildren();
  const max = Math.max(1,...group.map(f => f.revealed_at_ms || 0));
  for (const f of group) {
    const done = approved.has(f.id), selected = f === current;
    const mark = el("button");
    mark.style.left = (f.revealed_at_ms == null ? 100 : f.revealed_at_ms / max * 96) + "%";
    mark.title = clock(f.revealed_at_ms) + "　" + f.summary.slice(0,32);
    mark.setAttribute("aria-label",mark.title);
    mark.setAttribute("aria-current", selected);
    mark.onclick = () => select(f);
    $("timeline").append(mark);
    if (done && $("pending").checked) continue;
    const row = el("button");
    row.setAttribute("aria-current", selected);
    row.append(el("small", clock(f.revealed_at_ms) + (done ? "　✓ 已审" : "　待审")),el("span",f.summary));
    row.onclick = () => select(f);
    $("facts").append(row);
  }
  if (!$("facts").childElementCount) $("facts").append(el("p","本集已全部审核。"));
  const stats = coverage[ep];
  $("stats").textContent = Object.keys(coverage).length + " 集　·　" + pack.entities.length +
    " 个角色与实体　·　第 " + ep + " 集引用 " + stats.cited + " / " + stats.cues + " 条字幕";
}
function status() {
  const errors = issues(current);
  $("count").textContent = approved.size + " / " + pack.facts.length + " 已审";
  $("progress").max = pack.facts.length;
  $("progress").value = approved.size;
  $("export").disabled = approved.size !== pack.facts.length;
  $("status").textContent = approved.has(current.id) ? "✓ 审核通过" : "第 " + current.revealed_at_ep + " 集 · 待审核";
  $("approve").disabled = !!errors.length || approved.has(current.id);
  $("risk").classList.toggle("good", !errors.length);
  $("risk").textContent = errors.length ? errors.length + " 处风险　" + errors.join("，") :
    "时间与已知词条检查通过，请对照字幕核实剧情。";
}
function select(f) {
  current = f;
  $("summary").value = f.summary;
  $("tags").value = f.tags.join("，");
  $("seconds").value = f.revealed_at_ms == null ? "" : f.revealed_at_ms / 1000;
  $("end").checked = $("seconds").disabled = f.revealed_at_ms == null;
  $("end").disabled = f.evidence.end_ms == null;
  $("cast").replaceChildren();
  for (const e of pack.entities) {
    const label = el("label"), box = el("input");
    box.type = "checkbox";
    box.value = e.id;
    box.checked = f.entity_ids.includes(e.id);
    label.append(box,e.name);
    $("cast").append(label);
  }
  if (!pack.entities.length) $("cast").textContent = "未识别到角色";
  $("sourceName").textContent = f.evidence.source;
  $("lines").replaceChildren();
  const sourceCues = cues.get(f.evidence.source);
  for (const id of f.evidence.cue_ids) {
    const c = sourceCues?.get(id), line = el("section");
    if (!c) {
      line.append(el("div", "#" + id + "　缺失","clock"),el("p","未找到对应字幕行，请核对原文件。"));
      $("lines").append(line);
      continue;
    }
    const range = c.start_ms == null ? "纯文本" : clock(c.start_ms) + " – " + clock(c.end_ms);
    line.append(el("div", "#" + id + "　" + range,"clock"),el("p",c.text));
    $("lines").append(line);
  }
  renderQueue(); status();
  const active = $("facts").querySelector('[aria-current="true"]');
  if (active) $("facts").scrollTop = active.offsetTop - $("facts").firstChild.offsetTop;
  $("lines").scrollTop = 0;
}
let session;
function openReview(data) {
  session = data;
  data.pack.events ??= [];
  data.pack.schema_version = 2;
  const u = data.usage;
  $("usage").textContent = data.mode === "openai" && u ?
    "请求 " + u.calls + " 次 · 复用 " + u.cache_hits + " 段 · " + (u.tokens || "未报告") + " tokens" : "";
  setView("desk");
  $("probe").value = "";
  ({pack,mode,coverage} = data);
  approved.clear(); cues.clear(); indexTerms();
  for (const id of data.approved || []) approved.add(id);
  for (const cue of data.cues) {
    if (!cues.has(cue.source)) cues.set(cue.source,new Map());
    cues.get(cue.source).set(cue.number,cue);
  }
  $("name").textContent = pack.title;
  $("mode").textContent = "02 / 02　 ·　 事实审核　 /　" + modeName(mode);
  $("audit").hidden = !data.findings.length;
  $("auditTitle").textContent = "构建时自动脱敏 " + data.findings.length + " 处，展开核对";
  $("auditLines").replaceChildren(...data.findings.map(t => el("div",t)));
  $("setup").hidden = true;
  $("review").hidden = $("restart").hidden = $("pending").checked = false;
  dirty = !data.approved;
  select(pack.facts.find(f => f.id === data.active) || pack.facts[0]); window.scrollTo(0,0); notice(data.warnings.join(" "));
}
$("create").onsubmit = e => {
  e.preventDefault();
  if (!files.size) return notice("请先选择字幕，或载入双集示例。");
  run($("build"),"正在提取，请稍候…",async () => {
    if (activeJob) throw Error("请先继续或清除上次构建任务。");
    const request = {...options(),files:Object.fromEntries(files)};
    if (!ai()) {
      const built = await api("build", request);
      if (JSON.stringify(request.files) === demoSource) {
        // Curated annotations for the exact demo sources, never for uploaded edits.
        const source = built.pack.facts.find(f => f.revealed_at_ep === 2 && f.evidence.cue_ids.includes(1));
        built.pack.events.push({id:"letter_origin",kind:"plot",groups:[["信件","这封信"],["灯塔"]],
          entity_ids:[], revealed_at_ep:2, revealed_at_ms:source.evidence.end_ms, evidence:source.evidence});
        for (const [term,ep,ms] of [["没有邮票",1,35000],["旧灯塔",2,16800],["海图",2,65000]]) {
          built.pack.spoiler_lexicon.push({term,category:"plot",entity_id:null,revealed_at_ep:ep,revealed_at_ms:ms});
        }
      }
      return openReview(built);
    }
    const {id} = await api("jobs",request);
    await pollJob(id);
  });
};
$("episode").onchange = e => {
  const group = pack.facts.filter(f => f.revealed_at_ep === Number(e.target.value));
  select(group.find(f => !approved.has(f.id)) || group[0]);
};
$("pending").onchange = renderQueue;
function edit() {
  dirty = true; approved.delete(current.id);
  current.summary = $("summary").value;
  current.tags = split($("tags").value);
  current.entity_ids = [...$("cast").querySelectorAll(":checked")].map(box => box.value);
  current.revealed_at_ms = $("end").checked ? null : $("seconds").validity.valid &&
    $("seconds").value !== "" ? Math.round($("seconds").valueAsNumber * 1000) : -1;
  notice(); status();
}
for (const id of ["summary","tags","cast","seconds","end"]) {
  $(id).oninput = () => {
    if (id === "end") {
      $("seconds").disabled = $("end").checked;
      if (!$("seconds").value && current.evidence.end_ms != null) $("seconds").value = current.evidence.end_ms / 1000;
    }
    edit();
  };
  $(id).onchange = renderQueue;
}
$("approve").onclick = () => {
  if (issues(current).length) return;
  approved.add(current.id); dirty = true;
  const i = pack.facts.indexOf(current);
  const next = [...pack.facts.slice(i+1),...pack.facts.slice(0,i)].find(f => !approved.has(f.id));
  select(next || current);
  if (!next) notice("全部事实已审核，可以导出知识包。",true);
};
$("redo").onclick = () => {
  if (!confirm("使用" + modeName(mode) + "重新提取并替换本条摘要和标签？" +
      (mode === "openai" ? "引用的字幕会再次发送给模型。" : ""))) return;
  run($("redo"),"提取中…",async () => {
    const name = current.evidence.source;
    if (!files.has(name)) throw Error("缺少原始字幕文件：" + name);
    const result = await api("reextract",{...options(),mode,allow_fallback:false,files:{[name]:files.get(name)},fact:current});
    current.summary = result.summary;
    current.tags = result.tags;
    approved.delete(current.id); dirty = true;
    select(current);
    notice(result.findings.join(" ") || "已重新提取，请再次核对。", !result.findings.length);
  });
};
$("export").onclick = () => run($("export"),"正在核验…",async () => {
  const result = await api("export",{pack,approved:[...approved],files:Object.fromEntries(files)});
  const link = el("a");
  link.href = URL.createObjectURL(new Blob([JSON.stringify(result,null,2)],{type:"application/json"}));
  link.download = pack.pack_id + ".json";
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href),30000);
  dirty = false;
  notice("已生成 " + link.download + "，可在 SpoilerLock 扩展中导入。",true);
});
$("restart").onclick = () => {
  if (dirty && !confirm("返回导入页会丢失未保存的审核进度，继续吗？")) return;
  if (typeof resetSimulator === "function") resetSimulator();
  dirty = false; notice(); $("review").hidden = $("restart").hidden = true; $("setup").hidden = false;
};
window.addEventListener("beforeunload",e => { if (dirty || busy) { e.preventDefault(); e.returnValue = ""; } });
document.addEventListener("keydown", e => {
  // 中文 IME 组合输入或非事实审核标签页下不触发快捷键确认
  if (e.isComposing || e.keyCode === 229 || busy) return;
  if ((e.ctrlKey || e.metaKey) && e.key === "Enter" && !$("review").hidden && !$("desk").hidden && !$("approve").disabled) {
    e.preventDefault();
    $("approve").click();
  }
});

// A snapshot per project. The old "current" key remains readable.
function draftStore(action, data, key = $("projects").value) {
  return new Promise((resolve,reject) => {
    const req = indexedDB.open("spoilerlock-studio",1);
    req.onupgradeneeded = () => req.result.createObjectStore("drafts");
    req.onerror = () => reject(req.error);
    req.onblocked = () => reject(Error("浏览器草稿库被其他标签页占用，请关闭多余标签页后重试。"));
    req.onsuccess = () => {
      const db = req.result;
      try {
        const tx = db.transaction("drafts", action === "get" || action === "getAllKeys" ? "readonly" : "readwrite");
        const store = tx.objectStore("drafts");
        const request = action === "put" ? store.put(data,key) : action === "getAllKeys" ? store.getAllKeys() : store[action](key);
        tx.oncomplete = () => { db.close(); resolve(request.result); };
        tx.onerror = () => { db.close(); reject(tx.error || request.error); };
        tx.onabort = () => { db.close(); reject(tx.error || request.error); };
      } catch (err) {
        db.close();
        reject(err);
      }
    };
  });
}
function showSaved(data) {
  $("saved").hidden = !data;
  if (data) $("savedTitle").textContent = data.pack.title + "　·　已审 " + data.approved.length +
    " / " + data.pack.facts.length + "　·　" + new Date(data.savedAt).toLocaleString();
}
let projectRevision = 0;
async function refreshProjects(preferred) {
  const rev = ++projectRevision;
  const ids = await draftStore("getAllKeys");
  if (rev !== projectRevision) return;
  $("projects").replaceChildren(...ids.map(id => new Option(id,id)));
  if (ids.includes(preferred)) $("projects").value = preferred;
  const data = ids.length ? await draftStore("get") : null;
  if (rev !== projectRevision) return;
  showSaved(data);
}
$("projects").onchange = async () => {
  const rev = ++projectRevision;
  try {
    const data = await draftStore("get");
    if (rev === projectRevision) showSaved(data);
  } catch (e) {
    if (rev === projectRevision) notice(e.message || "读取草稿失败。");
  }
};
refreshProjects().catch(() => {
  $("save").disabled = true;
  notice("浏览器无法访问本地草稿，仍可正常构建和导出。");
});
$("save").onclick = () => run($("save"),"保存中…",async () => {
  const previous = await draftStore("get",null,pack.pack_id);
  if (previous && previous.savedAt !== session.savedAt &&
      !confirm("已有同 ID 项目。覆盖「" + previous.pack.title + "」及其原字幕？")) return;
  const snapshot = {...session, files:Object.fromEntries(files), approved:[...approved], active:current.id,
    options:options(), savedAt:Date.now()};
  await draftStore("put",snapshot,pack.pack_id);
  session.savedAt = snapshot.savedAt;
  await refreshProjects(pack.pack_id); dirty = false;
  notice("已保存在此浏览器。下次打开 Studio 可继续审核，导出后可在导入页删除草稿。",true);
});
$("resume").onclick = () => run($("resume"),"正在恢复…",async () => {
  const data = await draftStore("get");
  if (!data) { showSaved(null); throw Error("草稿已被删除。"); }
  if (files.size && !confirm("用草稿恢复原字幕和构建设置？")) return;
  files.clear();
  for (const [name,text] of Object.entries(data.files)) files.set(name,text);
  $("title").value = data.pack.title;
  $("slug").value = data.pack.pack_id;
  $("hints").value = (data.options?.character_hints || []).join("，");
  $("create").elements.mode.value = data.mode;
  $("fallback").checked = false;
  privacy(); listFiles(); openReview(data);
});
$("forget").onclick = () => {
  if (!confirm("删除此浏览器保存的草稿及原字幕？")) return;
  run($("forget"),"删除中…",async () => { await draftStore("delete"); await refreshProjects(); });
};
