"use strict";

// Only this extension page renders note text. No note travels to the video
// document, the question composer, the trial record, or the synced snapshot.
const PersonalMoments = (() => {
  const S = WatchShelf;
  const card = $("momentCard"), form = $("momentForm"), input = $("momentText");
  const feed = $("momentFeed"), more = $("moreMoments"), add = $("momentAdd");
  // Unsaved text never leaves this tab. Switching views can be accidental.
  // Drop a draft as soon as its position stops being visible, even off screen.
  const parked = new Map();
  let current = null, draft = null, expanded = false, feedSignature = "", busy = false;
  const stamp = entry => "第 "+entry.number+" 集 · "+clock(entry.at);
  const same = (a,b) => a.number === b.number && a.at === b.at;
  function message(text,error=false) {
    $("momentMessage").dataset.error = String(error);
    $("momentMessage").textContent = text;
  }
  function closeEditor() {
    draft = null;
    input.value = "";
    $("momentAnchor").textContent = "";
    form.hidden = true;
  }
  function clear(keepDrafts=false) {
    if (!keepDrafts) parked.clear();
    else if (draft && input.value.trim() && input.value !== draft.before)
      parked.set(draft.key,{draft,value:input.value,row:current.row,skipped:current.skipped});
    closeEditor();
    message("");
    current = null;
    expanded = false;
    feedSignature = "";
    feed.replaceChildren();
    $("momentSummary").textContent = "";
    const replay = $("momentReplay");
    replay.removeAttribute("href");
    replay.removeAttribute("title");
    replay.textContent = "";
    card.hidden = true;
  }
  function prune(changes) {
    if ((!parked.size && !draft) || !(changes.watchList || changes.watchStatuses || changes.watchUpdates)) return;
    try {
      const rows = changes.watchList && S.validate(changes.watchList.newValue);
      if (draft && ((rows && !rows.some(row=>row.key === draft.key)) ||
          changes.watchStatuses?.newValue?.[draft.key])) closeEditor();
      for (const [key,item] of parked) {
        if (rows) item.row = rows.find(row=>row.key === key);
        if (changes.watchUpdates) item.skipped = changes.watchUpdates.newValue?.[key]?.skipped;
        if (!item.row || changes.watchStatuses?.newValue?.[key] ||
            item.draft.path !== S.episode(item.row,item.draft.number)?.path ||
            !S.visibleAt(S.continuousPoint(item.row,item.skipped),item.draft))
          parked.delete(key);
      }
    } catch { clear(); }
  }
  function direct(row,ep) {
    return ep && !ep.path.startsWith("/bangumi/play/ss") &&
      !row.episodes.some(other=>other.number !== ep.number && other.path === ep.path);
  }
  function edit(entry) {
    if (!current || busy || !S.visibleAt(current.point,entry)) return;
    const {number,at} = entry;
    const ep = S.episode(current.row,number);
    const saved = current.visible.find(item=>same(item,entry));
    if (!ep || (!saved && at > ep.peak)) return;
    if (draft && !same(draft,entry) && input.value.trim() && input.value !== draft.before &&
        !confirm("要放弃当前未保存的便签吗？")) return;
    if (draft && same(draft,entry)) return input.focus();
    draft = {key:current.row.key,number,at,path:ep.path,before:saved?.text ?? null};
    message("");
    $("momentAnchor").textContent = (saved ? "编辑便签 · " : "记在 ")+stamp(entry);
    input.value = saved?.text || "";
    form.hidden = false;
    input.focus();
  }
  function drawFeed() {
    const {row,visible} = current;
    const page = expanded ? visible : visible.slice(0,3);
    const signature = JSON.stringify([expanded,visible.length,page.map(entry=>{
      const ep = S.episode(row,entry.number);
      return [entry,direct(row,ep) && ep.path];
    })]);
    if (signature === feedSignature) return;
    feedSignature = signature;
    feed.replaceChildren();
    for (const entry of page) {
      const line = node("div",null,"row"), body = node("div",null,"momentBody");
      const actions = node("div",null,"row");
      body.append(node("b",stamp(entry)),node("p",entry.text));
      const ep = S.episode(row,entry.number);
      if (direct(row,ep)) actions.append(queueLink("回到此处 ↗",link({...ep,at:entry.at})));
      const change = actionButton("编辑",()=>edit(entry));
      const remove = actionButton("删除",()=>{
        if (busy || !current || !confirm("删除"+stamp(entry)+"的便签？不会修改播放进度。")) return;
        persist({key:row.key,number:entry.number,at:entry.at,path:ep.path,before:entry.text},null);
      });
      change.setAttribute("aria-label","编辑 "+stamp(entry)+" 的便签");
      remove.setAttribute("aria-label","删除 "+stamp(entry)+" 的便签");
      actions.append(change,remove);
      line.append(body,actions);
      feed.append(line);
    }
    more.hidden = visible.length <= 3;
    more.textContent = expanded ? "只看最近三条" : "查看全部 "+visible.length+" 条便签";
    more.setAttribute("aria-expanded",String(expanded));
  }
  function render(row,state) {
    if (current?.row.key !== row.key) clear(true);
    const latest = S.episode(row);
    if (!latest || state.watchStatuses?.[row.key]) {
      parked.delete(row.key);
      return clear(true);
    }
    const skipped = state.watchUpdates?.[row.key]?.skipped;
    const point = S.continuousPoint(row,skipped);
    let notes;
    try { notes = S.cleanMoments(row,state.watchMoments?.[row.key]); }
    catch {
      clear();
      card.hidden = false;
      add.hidden = $("momentGap").hidden = $("momentReplay").hidden = more.hidden = true;
      message("本机便签格式异常，已暂停编辑。原记录未改动。",true);
      return;
    }
    const visible = notes.filter(entry=>S.visibleAt(point,entry));
    current = {row,point,visible,latest,skipped};
    const previous = parked.get(row.key);
    if (!draft && previous) {
      parked.delete(row.key);
      if (S.visibleAt(point,previous.draft) && previous.draft.path === S.episode(row,previous.draft.number)?.path) {
        draft = previous.draft;
        input.value = previous.value;
        $("momentAnchor").textContent = "未保存的草稿 · "+stamp(draft);
        form.hidden = false;
      }
    }
    if (draft && (!S.visibleAt(point,draft) || draft.path !== S.episode(row,draft.number)?.path)) {
      closeEditor();
      message("观看范围已变化，这条便签已隐藏。");
    }
    const allowed = S.visibleAt(point,latest);
    const locked = notes.length-visible.length;
    $("momentSummary").textContent = [
      allowed ? stamp(latest) : "前面还有未看完、缺少记录或跳过的集数。",
      visible.length ? "可见 "+visible.length+" 条" : allowed ? "只记你已看过的情节" : "",
      locked ? "已隐藏 "+locked+" 条" : ""
    ].filter(Boolean).join(" · ");
    add.hidden = !allowed;
    add.textContent = visible.some(entry=>same(entry,latest)) ? "编辑此处便签" : "＋ 写便签";
    $("momentGap").hidden = allowed;
    const safe = point && S.episode(row,point.episode);
    const replay = $("momentReplay");
    replay.hidden = !safe?.at || !direct(row,safe);
    if (replay.hidden) replay.removeAttribute("href");
    else {
      const start = Math.max(0,safe.at-30);
      replay.href = link({...safe,at:start});
      replay.textContent = safe.number !== latest.number ? "回看第 "+safe.number+" 集 ↗" :
        start ? "从上次位置前 30 秒回看 ↗" : "从本集开头回看 ↗";
      replay.title = "从第 "+safe.number+" 集 "+clock(start)+" 打开播放页，实际定位以播放器为准";
    }
    drawFeed();
    card.hidden = false;
  }
  async function persist(origin,text) {
    if (busy || !current) return;
    const selection = current.row.key;
    const oldDraft = draft;
    busy = true;
    input.readOnly = true;
    $("cancelMoment").disabled = true;
    $("saveMoment").disabled = true;
    try {
      await commit({...origin,type:"moment",text});
      if (parked.get(selection)?.draft === oldDraft && oldDraft && same(oldDraft,origin)) parked.delete(selection);
      if (current?.row.key !== selection) return;
      if (draft && draft === oldDraft && same(draft,origin)) {
        closeEditor();
        if (!add.hidden) add.focus({preventScroll:true});
      }
      message(text === null ? "已删除便签。" : "已保存到本机 · "+stamp(origin));
    } catch (err) {
      if (current?.row.key === selection) message(err.message || "保存失败，请稍后再试。",true);
    } finally {
      busy = false;
      input.readOnly = false;
      $("cancelMoment").disabled = false;
      $("saveMoment").disabled = false;
    }
  }
  add.onclick = () => { if (current) edit(current.latest); };
  $("momentGap").onclick = () => {
    if (!current) return;
    const {row} = current;
    const {skipped} = current;
    if (skipped !== undefined && !Array.isArray(skipped)) return message("请先检查本机的跳过记录。",true);
    const gap = S.playbackGap(row,row.latest,skipped);
    if (gap?.reason === "missing") openPriorEditor(row);
    else if (gap?.reason === "skipped" || skipped?.includes(row.latest)) location.hash = "#updates";
    else openEditor(row,gap?.number);
  };
  $("cancelMoment").onclick = () => { closeEditor(); message(""); add.focus(); };
  more.onclick = () => { expanded = !expanded; drawFeed(); };
  form.onsubmit = event => {
    event.preventDefault();
    if (!draft || busy) return;
    const text = input.value.replace(/[\p{Cc}\p{Cf}]+/gu," ").trim();
    if (!text || text.length > 120) return message("请写下 1 到 120 个字。",true);
    persist(draft,text);
  };
  input.addEventListener("keydown",event=>{
    if (!event.isComposing && event.keyCode !== 229 && event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      form.requestSubmit();
    }
  });
  function fromPlayer(target) {
    if (!current || current.row.key !== target?.key || !S.visibleAt(current.point,target) ||
        S.episode(current.row,target.number)?.path !== target.path) return false;
    edit(target);
    return !form.hidden;
  }
  return {clear,render,fromPlayer,prune};
})();
