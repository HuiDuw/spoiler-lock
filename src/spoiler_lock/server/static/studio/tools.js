"use strict";

// Retry only the failed build, without sending different files under an old job ID.
let activeJob;
async function pollJob(id) {
  activeJob = id;
  try { sessionStorage.setItem("studio-job", id); } catch {}
  $("job").hidden = false;
  $("retryJob").hidden = $("discardJob").hidden = true;
  $("jobStatus").textContent = "等待构建…";
  for (;;) {
    let job;
    try { job = await api("jobs/" + id); }
    catch (error) {
      $("jobStatus").textContent = "无法读取构建任务，请刷新重试或清除任务。";
      $("discardJob").hidden = false;
      throw error;
    }
    $("jobStatus").textContent = job.total ? "AI 提取　" + job.done + " / " + job.total + " 个片段" : "正在准备字幕…";
    if (job.state === "failed") {
      $("jobStatus").textContent = "上次构建失败，继续将复用原文件与已完成片段。";
      $("retryJob").hidden = $("discardJob").hidden = false;
      throw Error(job.error);
    }
    if (job.state === "done") {
      $("job").hidden = true;
      resetJob();
      const data = job.result.input;
      files.clear();
      for (const [name, text] of Object.entries(data.files)) files.set(name,text);
      $("title").value = data.title;
      $("slug").value = data.pack_id;
      $("hints").value = data.character_hints.join("，");
      $("create").elements.mode.value = data.mode;
      $("fallback").checked = data.allow_fallback;
      delete job.result.input;
      listFiles(); privacy(); openReview(job.result);
      fetch("/api/studio/jobs/" + id, {method:"DELETE"}).catch(() => {});
      return;
    }
    await new Promise(resolve => setTimeout(resolve, 500));
  }
}
$("retryJob").onclick = () => run($("retryJob"),"续跑中…", async () => {
  await api("jobs/" + activeJob + "/retry", {});
  await pollJob(activeJob);
});
$("discardJob").onclick = () => run($("discardJob"),"清除中…",async () => {
  const res = await fetch("/api/studio/jobs/" + activeJob,{method:"DELETE"});
  if (!res.ok && res.status !== 404) throw Error("清除失败");
  $("job").hidden = true;
  resetJob();
});
function resetJob() {
  activeJob = null;
  try { sessionStorage.removeItem("studio-job"); } catch {}
}
try {
  const previous = sessionStorage.getItem("studio-job");
  if (previous && /^[A-Za-z0-9_-]+$/.test(previous)) run($("build"),"恢复任务…",() => pollJob(previous));
} catch {}

function setView(name) {
  for (const tab of $("tabs").children) {
    const active = tab.dataset.view === name;
    $(tab.dataset.view).hidden = !active;
    tab.setAttribute("aria-pressed",active);
  }
  if (name === "catalog") records();
  if (name === "simulator") initSimulator();
  if (name === "report") report();
}
for (const tab of $("tabs").children) tab.onclick = () => setView(tab.dataset.view);

const payload = draft => ({pack:draft,files:Object.fromEntries(files),approved:[...approved]});
async function report() {
  $("metrics").replaceChildren();
  $("verdict").textContent = "正在复核原字幕…";
  $("delta").textContent = "";
  try {
    const m = await api("check",payload(pack));
    for (const [label,value] of [["已审事实",m.approved+" / "+m.facts],["带时间轴",m.timed+" / "+m.facts],
      ["引用字幕",m.cited+" / "+m.total],["剧情事件",m.events]]) {
      const item = el("div");
      item.append(el("small",label),el("h2",value));
      $("metrics").append(item);
    }
    $("verdict").textContent = "证据和结构校验通过。" + (m.approved < m.facts ? "仍有事实待审。" : "可导出知识包。");
  } catch(e) { $("verdict").textContent = e.message; }
  const saved = await draftStore("get",null,pack.pack_id).catch(() => null);
  if (!saved) { $("delta").textContent = "保存本地草稿后，可在这里对比修改。"; return; }
  const changes = [];
  for (const [key,label] of Object.entries({facts:"事实",entities:"人物",edges:"关系",events:"事件",
    spoiler_lexicon:"词条",foreshadowings:"伏笔"})) {
    const entries = list => new Map((list || []).map((r,i) => [r.id ?? i,JSON.stringify(r)]));
    const a = entries(saved.pack[key]), b = entries(pack[key]);
    const count = [...new Set([...a.keys(),...b.keys()])].filter(k => a.get(k) !== b.get(k)).length;
    if (count) changes.push(label+" "+count+" 条");
  }
  $("delta").textContent = changes.length ? "较上次保存有变动的条目　"+changes.join(" · ") : "与已保存的知识包一致。";
}

let probeRevision = 0, timer;
function initSimulator() {
  $("probeEp").replaceChildren(...Object.keys(coverage).map(ep => new Option("第 "+ep+" 集",ep)));
  $("examples").hidden = !pack.events.length;
  $("examples").replaceChildren(new Option("选择事件，跳到揭晓前 1 毫秒",""),
    ...pack.events.map(e => new Option("第 "+e.revealed_at_ep+" 集 · "+e.groups.map(g => g[0]).join(" + "),e.id)));
  $("probeEp").value = current.revealed_at_ep;
  $("probeSec").value = (current.revealed_at_ms ?? 0) / 1000;
  $("probeEnd").checked = current.revealed_at_ms == null;
  simulate();
}
$("examples").onchange = () => {
  const event = pack.events.find(e => e.id === $("examples").value);
  if (!event) return;
  $("probe").value = event.groups.map(g => g[0]).join(" ");
  $("probeEp").value = event.revealed_at_ep;
  $("probeEnd").checked = false;
  $("probeSec").value = Math.max(0, (event.revealed_at_ms ?? 1) - 1) / 1000;
  simulate();
};
function simulate() {
  const revision = ++probeRevision;
  clearTimeout(timer);
  const ep = Number($("probeEp").value), end = $("probeEnd").checked;
  const ms = Math.round($("probeSec").valueAsNumber * 1000);
  $("scrub").disabled = $("probeSec").disabled = end;
  let max = 1000;
  for (const f of [...pack.facts,...pack.events,...pack.spoiler_lexicon,...pack.entities])
    if (f.revealed_at_ep === ep) max = Math.max(max,f.revealed_at_ms || 0);
  $("scrub").max = max + 1000;
  $("scrub").value = ms;
  const text = $("probe").value.trim();
  $("outcome").className = "";
  if (!text) { $("outcome").textContent = "输入弹幕后拖动时间轴查看判定。"; return; }
  if (!end && (!Number.isFinite(ms) || !$("probeSec").validity.valid)) {
    $("outcome").textContent = "请输入有效秒数"; return;
  }
  $("outcome").textContent = "判定中…";
  timer = setTimeout(async () => {
    try {
      const d = await api("simulate",{pack,text,episode:ep,enable_semantic:$("probeSemantic").checked,position_ms:end ? null : ms});
      if (revision !== probeRevision) return;
      $("outcome").className = d.blocked ? "blocked" : "safe";
      $("outcome").textContent = (d.blocked ? "拦截" : "放行") + "　" + clock(end ? null : ms) + "　" + (d.stage === "L2_SEMANTIC" ? "语义识别 · " : "") + d.reason;
    } catch(e) { if (revision === probeRevision) $("outcome").textContent = e.message; }
  },180);
}
for (const id of ["probe","probeEp","probeSec","probeEnd","probeSemantic"]) $(id).oninput = simulate;
$("scrub").oninput = () => { $("probeSec").value = $("scrub").valueAsNumber / 1000; simulate(); };

function makeObfuscatedVariants(text) {
  const chars = Array.from(String(text || "").trim());
  const joinWith = sep => chars.length <= 1 ? chars.join("") : chars.map((ch, idx) => {
    if (idx >= chars.length - 1) return ch;
    const next = chars[idx + 1];
    const isCjkPair = /[\u3400-\u9fff]/.test(ch) && /[\u3400-\u9fff]/.test(next);
    const isAsciiPair = /[A-Za-z]/.test(ch) && /[A-Za-z0-9]/.test(next);
    return (isCjkPair || isAsciiPair) ? ch + sep : ch;
  }).join("");
  return [
    { name: "中点拆字(·)", text: joinWith("·") },
    { name: "斜杠拆字(/)", text: joinWith("/") },
    { name: "零宽字符(\\u200b)", text: joinWith("\u200b") },
    { name: "星号装饰(★)", text: joinWith("★") },
  ];
}

let obfuscateRevision = 0;
$("probeObfuscate").onclick = async () => {
  const rev = ++obfuscateRevision;
  const raw = $("probe").value.trim();
  const out = $("obfuscateOutcome");
  out.hidden = false;
  out.className = "";
  if (!raw) {
    out.textContent = "请先在上方输入待测试弹幕内容。";
    return;
  }
  const ep = Number($("probeEp").value), end = $("probeEnd").checked;
  const ms = Math.round($("probeSec").valueAsNumber * 1000);
  if (!end && (!Number.isFinite(ms) || !$("probeSec").validity.valid)) {
    out.textContent = "请输入有效秒数。";
    return;
  }
  const variants = makeObfuscatedVariants(raw);
  out.textContent = "正在验证拆字与零宽混淆变体…";
  try {
    const results = await Promise.all(variants.map(async v => ({
      ...v,
      res: await api("simulate", {
        pack,
        text: v.text,
        episode: ep,
        enable_semantic: $("probeSemantic").checked,
        position_ms: end ? null : ms,
      }),
    })));
    if (rev !== obfuscateRevision) return;
    const blocked = results.filter(r => r.res.blocked).length;
    out.className = blocked === results.length ? "safe" : "blocked";
    const summary = blocked === results.length
      ? `抗混淆通过：${blocked}/${results.length} 拆字变体均被拦截`
      : `注意：仅 ${blocked}/${results.length} 变体被拦截`;
    const details = results.map(r => `${r.name}→${r.res.blocked ? "已拦截" : "放行"}`).join(" ｜ ");
    out.textContent = `${summary}（${details}）`;
  } catch (e) {
    if (rev === obfuscateRevision) out.textContent = e.message;
  }
};

const reveals = [["revealed_at_ep","揭晓集数","ep"],["revealed_at_ms","揭晓毫秒（留空为集末）","ms"]];
const schema = {
  entities: [["name","名称"],["role_type","类型",["character","organization","concept"]],...reveals,
    ["aliases","别名","aliases"],["profiles","阶段档案","profiles"]],
  edges: [["source","起点","entity"],["target","终点","entity"],["relation","关系"],["evidence","证据说明","optional"],
    ["valid_from_ep","生效集数","ep"],["valid_from_ms","生效毫秒","ms"],["valid_to_ep","截止集数","until"]],
  events: [["kind","事件类型",["identity","death","return","betrayal","alliance","plot"]],
    ["groups","共同触发词 · 每行一组，组内同义词用逗号隔开","groups"],
    ["entity_ids","参与角色","cast"],["evidence","引用字幕 · 选择已有事实的证据","citation"],
    ["revealed_at_ms","解锁毫秒（可推迟，留空为集末）","ms"]],
  spoiler_lexicon: [["term","词条"],["category","类别"],["entity_id","关联角色（可选）","optionalEntity"],...reveals],
  foreshadowings: [["title","标题"],["planted_desc","埋设描述"],["planted_ep","埋设集数","ep"],
    ["planted_ms","埋设毫秒","ms"],["resolved_desc","回收描述","optional"],
    ["resolved_ep","回收集数（未回收填总集数 + 1）","ep"],["resolved_ms","回收毫秒","ms"]]
};
function records(selected = 0) {
  const rows = pack[$("collection").value];
  $("records").replaceChildren(...rows.map((r,i) => new Option(
    (i+1) + "　" + (r.name || r.term || r.relation || r.title || r.groups?.map(g => g.join("/")).join(" + ") || r.id), i)));
  $("records").add(new Option("＋ 新增条目",rows.length));
  $("records").value = Math.min(selected,rows.length);
  editRecord();
}
$("newRow").onclick = () => records(pack[$("collection").value].length);
$("collection").onchange = () => records();
$("records").onchange = editRecord;

let collect;
function editRecord() {
  const type = $("collection").value, index = Number($("records").value), existing = pack[type][index];
  const row = structuredClone(existing || {
    id:"studio_"+crypto.randomUUID(), category:"plot", revealed_at_ep:current.revealed_at_ep,
    revealed_at_ms:current.revealed_at_ms, evidence:type === "events" ? current.evidence : "",
    valid_from_ep:current.revealed_at_ep, planted_ep:current.revealed_at_ep, resolved_ep:pack.total_episodes+1
  });
  const root = $("recordFields");
  root.replaceChildren();
  $("recordMessage").textContent = "";
  $("removeRow").disabled = !existing;
  const readers = [];
  for (const [key,title,kind] of schema[type]) {
    const label = el("label", title), value = row[key];
    root.append(label);
    if (kind === "aliases" || kind === "profiles") {
      const list = el("div"), add = el("button","＋ 添加");
      add.type = "button";
      root.append(list,add);
      const prop = kind === "aliases" ? "alias" : "summary";
      function part(item) {
        const line = el("div",null,"part"), text = el("input"), ep = el("input"), ms = el("input"), drop = el("button","移除");
        text.required = ep.required = true;
        text.value = item[prop] || ""; text.placeholder = title;
        ep.type = ms.type = "number"; ep.min = 1; ms.min = 0;
        ep.value = item.revealed_at_ep; ms.value = item.revealed_at_ms ?? "";
        ep.title = "集数"; ms.placeholder = "集末"; ms.title = "毫秒";
        drop.type = "button"; drop.onclick = () => line.remove();
        line.append(text,ep,ms,drop); list.append(line);
        line.read = () => ({[prop]:text.value.trim(),revealed_at_ep:+ep.value,revealed_at_ms:ms.value === "" ? null : +ms.value});
      }
      (value || []).forEach(part);
      add.onclick = () => part(row);
      readers.push(() => row[key] = [...list.children].map(line => line.read()));
      continue;
    }
    const choice = Array.isArray(kind) || ["entity","optionalEntity","cast","citation"].includes(kind);
    const input = el(choice ? "select" : kind === "groups" ? "textarea" : "input");
    input.name = key; label.append(input);
    input.required = !["optional","optionalEntity","ms","until","cast"].includes(kind);
    if (kind === "citation") {
      const items = pack.facts.map(f => ({ep:f.revealed_at_ep,ev:f.evidence}));
      if (existing && value) items.unshift({ep:row.revealed_at_ep,ev:value});
      items.forEach(({ep,ev},i) => input.add(new Option("EP"+ep+" · "+ev.source+" #"+ev.cue_ids.join(",")+" · "+clock(ev.end_ms),i)));
      input.selectedIndex = existing ? 0 : pack.facts.indexOf(current);
      input.onchange = () => root.querySelector("[name=revealed_at_ms]").value = items[input.value].ev.end_ms ?? "";
      readers.push(() => { row.evidence = items[input.value].ev; row.revealed_at_ep = items[input.value].ep; });
      continue;
    }
    if (choice) {
      if (Array.isArray(kind)) kind.forEach(k => input.add(new Option(k,k)));
      else {
        if (kind === "optionalEntity") input.add(new Option("无",""));
        input.multiple = kind === "cast";
        pack.entities.forEach(e => input.add(new Option(e.name,e.id,false,input.multiple && value?.includes(e.id))));
      }
      if (!input.multiple && value != null) input.value = value;
    } else if (kind === "groups") {
      input.rows = 4; input.placeholder = "信件，来信\n灯塔";
      input.value = (value || []).map(g => g.join("，")).join("\n");
    } else {
      if (["ms","ep","until"].includes(kind)) { input.type = "number"; input.min = kind === "ms" ? 0 : 1; }
      input.value = value ?? "";
    }
    readers.push(() => {
      if (kind === "groups") row[key] = input.value.trim().split("\n").map(split);
      else if (kind === "cast") row[key] = [...input.selectedOptions].map(o => o.value);
      else if (input.type === "number") row[key] = input.value === "" ? null : +input.value;
      else row[key] = kind === "optionalEntity" ? input.value || null : input.value.trim();
    });
  }
  if (type === "spoiler_lexicon") {
    const label = el("label"), outside = el("input");
    outside.type = "checkbox";
    outside.name = "outsideEdition";
    outside.checked = row.category === "outside_edition";
    label.append(outside, " 本版未揭晓（一直拦截，不绑定角色或时间）");
    root.querySelector("[name=term]").parentElement.after(label);
    const fields = ["category","entity_id","revealed_at_ep","revealed_at_ms"]
      .map(key => root.querySelector(`[name=${key}]`));
    const normal = outside.checked ? ["plot", "", current.revealed_at_ep, current.revealed_at_ms ?? ""]
      : fields.map(field => field.value);
    const locked = ["outside_edition", "", pack.total_episodes + 1, ""];
    function sync(remember) {
      fields.forEach((field,i) => {
        if (remember && outside.checked) normal[i] = field.value;
        field.value = outside.checked ? locked[i] : normal[i];
        field.disabled = outside.checked;
        field.parentElement.hidden = outside.checked;
      });
    }
    outside.onchange = () => sync(true);
    sync(false);
  }
  collect = () => {
    readers.forEach(fn => fn());
    const fields = schema[type].map(([key]) => key);
    if (type !== "spoiler_lexicon") fields.push("id");
    if (type === "events") fields.push("revealed_at_ep");
    return Object.fromEntries(fields.map(key => [key,row[key]]));
  };
}
async function applyRecord(remove) {
  const type = $("collection").value, index = Number($("records").value);
  const draft = structuredClone(pack);
  if (remove) draft[type].splice(index,1);
  else draft[type][index] = collect();
  $("review").inert = $("restart").disabled = true;
  try {
    await api("check",payload(draft));
    pack = session.pack = draft;
    approved.clear(); dirty = true;
    indexTerms(); select(pack.facts.find(f => f.id === current.id));
    records(remove ? 0 : index);
    $("recordMessage").textContent = "已应用，相关规则可能影响全部事实，请重新审核。";
  } catch(e) { $("recordMessage").textContent = e.message; }
  finally { $("review").inert = $("restart").disabled = false; }
}
$("recordForm").onsubmit = e => { e.preventDefault(); applyRecord(false); };
$("removeRow").onclick = () => { if (confirm("删除该条目并重新审核？")) applyRecord(true); };
