"use strict";
globalThis.drawSeason = (() => {
  const seasons = WatchSeasons;
  const days = ["周日","周一","周二","周三","周四","周五","周六"];
  let catalog, season = null, selectedDay = null, limit = seasons.pageSize, busy = false;
  const heading = $("seasonLabel"), grid = $("seasonList"), choose = $("seasonSelect");
  const panel = $("seasonPrefs"), feedback = $("seasonFeedback");
  const markQuery = $("prefQuery"), markList = $("prefVotes"), marksPerPage = 20;
  const supplemented = new Set();
  let markPage = 0;
  let clearBefore = null, lastVote = null, pendingFocus = null;
  const rating = {like:"感兴趣",avoid:"不感兴趣"};
  const validSeasonOf = item => {
    const id = seasons.sourceQuarter(item?.start);
    return id !== null && catalog?.seasons.has(id) ? id : null;
  };
  const button = (label,click) => {
    const el = node("button",label);
    el.type = "button";
    el.onclick = click;
    return el;
  };
  function select(id) {
    season = id;
    selectedDay = null;
    limit = seasons.pageSize;
    pendingFocus = null;
    dismissFeedback();
    draw();
  }
  function dismissFeedback(restoreFocus = false) {
    const hadFocus = restoreFocus && feedback.contains(document.activeElement);
    lastVote = null;
    feedback.replaceChildren();
    feedback.hidden = true;
    if (hadFocus) ($("seasonQuery") || $("openSeasonPrefs"))?.focus({preventScroll:true});
  }
  function applyPendingFocus(allowFallback = false) {
    if (!pendingFocus) return false;
    const {subject, vote: kind} = pendingFocus;
    const card = grid.querySelector(`[data-subject="${subject}"]`);
    if (card) {
      const target = (kind && card.querySelector(`[data-vote="${kind}"]`)) || card.querySelector("button");
      if (target) {
        pendingFocus = null;
        target.focus({preventScroll:true});
        return true;
      }
    }
    if (allowFallback) {
      pendingFocus = null;
      $("openSeasonPrefs")?.focus({preventScroll:true});
      return true;
    }
    return false;
  }
  function message(text, undo) {
    dismissFeedback();
    feedback.hidden = false;
    feedback.append(node("span",text));
    // 仅当本机当前状态仍与本次操作一致时才提供撤销按钮，避免并发标签页覆盖后出现过期撤销。
    if (undo && (seasonPreferences.votes[undo.id] || null) === undo.value) {
      lastVote = undo;
      const revert = button("撤销",async () => {
        const fromFeedback = feedback.contains(document.activeElement);
        revert.disabled = true;
        if (fromFeedback) pendingFocus = {subject:String(undo.id),vote:undo.before || undo.value || null,expected:undo.before || null};
        await vote(undo.id,undo.value,undo.before,true);
        if (pendingFocus) applyPendingFocus(false);
      });
      revert.id = "undoSeasonVote";
      feedback.append(revert);
    }
    const close = button("×",() => dismissFeedback(true));
    close.setAttribute("aria-label","关闭偏好提示");
    feedback.append(close);
  }
  function cancelClear() {
    clearBefore = null;
    $("clearSeasonPrefs").textContent = "清空偏好";
    $("cancelClearPrefs").hidden = true;
    $("prefStatus").textContent = "";
  }
  async function savePreference(change, text, undo = null) {
    cancelClear();
    try {
      await commit({type:"seasonPreference",...change});
      if (panel.open) $("prefStatus").textContent = text;
      else message(text,undo);
    } catch (error) {
      pendingFocus = null;
      if (panel.open) $("prefStatus").textContent = error.message;
      else message(error.message);
    }
  }
  function vote(id,before,value,undoing = false) {
    const title = catalog.items.get(id)?.title || `#${id}`;
    const text = undoing ? "已撤销上次标记" : value ? `已标为${rating[value]}` : "已移除标记";
    return savePreference({field:"votes",id,before,value},`《${title}》${text}。`,
      undoing ? null : {id,before,value});
  }
  function locate(item) {
    const target = validSeasonOf(item);
    if (target === null) return;
    panel.close();
    $("seasonQuery").value = String(item.id);
    $("seasonHide").checked = false;
    select(target);
    grid.querySelector(`[data-subject="${item.id}"] button`)?.focus();
  }
  function chip(field,id,label) {
    const el = button(label,() => {
      const before = seasonPreferences[field].includes(id);
      savePreference({field,id,before,value:!before},`${before ? "已取消" : "已选择"}${label}`);
    });
    el.dataset.option = String(id);
    if (field === "genres") el.append(node("span","0"));
    return el;
  }
  $("prefDays").append(...[1,2,3,4,5,6,0].map(id => chip("days",id,days[id])));
  $("prefGenres").append(...seasons.genres.map(id => chip("genres",id,id)));
  function renderPreferences() {
    const n = seasons.count(seasonPreferences);
    $("openSeasonPrefs").disabled = false;
    $("openSeasonPrefs").textContent = "推荐偏好" + (n ? ` · ${n}` : "");
    if (lastVote && (seasonPreferences.votes[lastVote.id] || null) !== lastVote.value) dismissFeedback();
    if (!panel.open) return;
    if (clearBefore && JSON.stringify(clearBefore) !== JSON.stringify(seasonPreferences)) {
      cancelClear();
      $("prefStatus").textContent = "偏好已更新，请重新核对。";
    }
    for (const [id,field] of [["prefDays","days"],["prefGenres","genres"]]) {
      const keys = seasonPreferences[field].map(String);
      for (const el of $(id).children) el.setAttribute("aria-pressed",String(keys.includes(el.dataset.option)));
    }
    renderMarks();
    $("clearSeasonPrefs").disabled = !n;
  }
  function renderMarks() {
    const active = document.activeElement;
    const focusIndex = markList.contains(active) ? [...markList.querySelectorAll("button")].indexOf(active) : -1;
    const marked = Object.entries(seasonPreferences.votes);
    if (!marked.length) markQuery.value = "";
    markQuery.hidden = !markQuery.value && marked.length <= marksPerPage && active !== markQuery;
    const q = AnimeCatalog.norm(markQuery.value);
    const found = q ? marked.filter(([key]) => key === q ||
      catalog.names.get(Number(key))?.some(n => n.includes(q))) : marked;
    markPage = Math.max(0,Math.min(markPage,Math.ceil(found.length/marksPerPage)-1));
    const start = markPage * marksPerPage;
    const entries = found.slice(start,start+marksPerPage).map(([key,value]) => {
      const id = Number(key), item = catalog.items.get(id), title = item?.title || `Bangumi #${id}`;
      const line = node("div",null,"row");
      const canLocate = validSeasonOf(item) !== null;
      const name = canLocate ? button(title,() => locate(item)) : node("span",title);
      if (canLocate) {
        name.className = "locateSeason";
        name.setAttribute("aria-label",`在番表中查看《${title}》`);
      }
      const remove = button("移除",() => vote(id,value,null));
      remove.setAttribute("aria-label",`移除《${title}》的标记`);
      line.dataset.subject = key;
      line.append(name,node("small",rating[value]),remove);
      return line;
    });
    $("prefTitles").textContent = `作品标记 · ${q ? found.length+" / " : ""}${marked.length}`;
    markList.replaceChildren(...entries);
    if (!entries.length) markList.append(node("small",marked.length ? "没有符合条件的作品标记。" :
      "在作品卡片点「感兴趣」或「不感兴趣」，即可在这里查看和移除。"));
    $("prefPages").hidden = found.length <= marksPerPage;
    $("prefRange").textContent = found.length ? `${start+1}–${start+entries.length} / ${found.length}` : "";
    $("prefPrevious").disabled = !start;
    $("prefNext").disabled = start+entries.length >= found.length;
    if (focusIndex !== -1) {
      const subject = active.parentElement.dataset.subject;
      const row = markList.querySelector(`[data-subject="${subject}"]`);
      const same = row?.querySelector(active.classList.contains("locateSeason") ? ".locateSeason" : "button:last-child");
      const buttons = markList.querySelectorAll("button");
      (same || buttons[Math.min(focusIndex,buttons.length-1)] ||
        (markQuery.hidden ? $("closeSeasonPrefs") : markQuery)).focus();
    }
  }
  function showMarks(page) {
    cancelClear();
    markPage = page;
    renderMarks();
    markList.scrollTop = 0;
  }
  markQuery.oninput = () => showMarks(0);
  for (const [id,delta] of [["prefPrevious",-1],["prefNext",1]]) {
    $(id).onclick = () => {
      showMarks(markPage+delta);
      markList.querySelector("button")?.focus();
    };
  }
  $("openSeasonPrefs").onclick = () => {
    dismissFeedback();
    cancelClear();
    markPage = 0;
    markQuery.value = "";
    markList.scrollTop = 0;
    panel.showModal();
    renderPreferences();
  };
  $("closeSeasonPrefs").onclick = () => panel.close();
  $("cancelClearPrefs").onclick = cancelClear;
  $("clearSeasonPrefs").onclick = () => {
    if (clearBefore) return savePreference({field:"clear",before:clearBefore},"已清空本机推荐偏好。");
    clearBefore = seasonPreferences;
    $("prefStatus").textContent = "清除星期、题材和全部作品标记？片单不变。";
    $("clearSeasonPrefs").textContent = "确认清空";
    $("cancelClearPrefs").hidden = false;
  };
  function renderDay(id,label,n) {
    const el = button(label,() => {
      selectedDay = selectedDay === id ? null : id;
      limit = seasons.pageSize;
      draw();
      $("seasonDays").querySelector('[aria-pressed="true"]')?.focus({preventScroll:true});
    });
    el.append(node("b",String(n)));
    el.setAttribute("aria-pressed",String(id === selectedDay));
    el.setAttribute("aria-label",`${label}，${n} 部`);
    return el;
  }
  function renderCard({item,startDay,once,opening,weekday,time,saved,reasons,genres,vote:current}) {
    const el = node("article",null,"seasonCard");
    const dateText = startDay
      ? (startDay.slice(0,4) === item.start.slice(0,4) ? startDay.slice(5).replace("-"," / ") : startDay) + " 开播"
      : "开播日待定";
    const meta = node("div",null,"row");
    meta.append(node("strong",dateText),node("span",once ? "单次 "+time :
      time && weekday >= 0 && weekday <= 6 ? "每"+days[weekday]+" "+time : "周播时间待定"));
    el.append(meta,node("h2",item.title));
    if (item.original && item.original !== item.title) el.append(node("small",item.original));
    if (opening) el.append(node("small","首播 "+opening.time+" · "+opening.weeklyStart+" 起周播","seasonOpening"));
    if (genres.length) {
      const labels = node("small",genres.join(" · "),"seasonGenres");
      labels.title = "题材来源 · " + (supplemented.has(item.id) ? "作品资料补录" : "Wikidata");
      el.append(labels);
    }
    for (const text of reasons) el.append(node("p",text,"seasonWhy"));
    const foot = node("div",null,"row seasonActions");
    const more = button("资料 #"+item.id,async () => {
      const existing = rows.find(row => row.key === pendingKey(item) || sources[row.key]?.id === item.id);
      if (existing) return openCatalog(existing);
      await openCatalog();
      if (document.getElementById("catalog").open) {
        $("query").value = String(item.id);
        localSearch();
        chooseSubject(item);
        statusText("已选择《"+item.title+"》，可手动联网核对。");
      }
    });
    more.setAttribute("aria-label",`查看《${item.title}》资料 #${item.id}`);
    const add = button(saved ? "已在片单" : "＋ 待看",async () => {
      if (busy || saved) return;
      busy = true;
      // Native disabled can blur the button before storage.onChanged redraws
      // the grid. Keep the focus anchor until the result or another user action.
      add.setAttribute("aria-disabled","true");
      add.textContent = "加入中…";
      try {
        const result = await commit({type:"batchAdd",items:[{source:item}]});
        if (result.added) offerPending(item);
        else notify("片单已满或这部作品已加入，请核对片单。");
      } catch (err) { notify(err.message); }
      finally {
        busy = false;
        add.removeAttribute("aria-disabled");
        add.textContent = "＋ 待看";
      }
    });
    add.disabled = saved;
    add.setAttribute("aria-label", (saved ? "已在片单 " : "加入待看 ")+item.title);
    add.className = "cta";
    el.dataset.subject = String(item.id);
    foot.append(more,add);
    el.append(foot);
    const choices = node("div",null,"seasonVotes");
    for (const [value,label] of Object.entries(rating)) {
      const selected = value === current;
      const mark = button(label,() => vote(item.id,current,selected ? null : value));
      mark.dataset.vote = value;
      mark.setAttribute("aria-pressed",String(selected));
      mark.setAttribute("aria-label",`${label} · ${item.title}`);
      choices.append(mark);
    }
    el.append(choices);
    return el;
  }
  function draw() {
    if ($("seasonView").hidden || !ready) return;
    if (!catalog) {
      catalog = seasons.prepare(index,topics);
      choose.replaceChildren(...catalog.ids.map(id => new Option(seasons.name(id),String(id))));
      choose.disabled = !catalog.ids.length;
    }
    if (!catalog.ids.length) {
      $("seasonCount").textContent = "本地索引读取失败，可到片单使用搜番追番。";
      return;
    }
    const current = seasons.quarter(new Date());
    if (season === null || !catalog.seasons.has(season)) {
      season = catalog.ids.find(id => id <= current) ?? catalog.ids.at(-1);
    }
    const pos = catalog.ids.indexOf(season);
    const activeNav = document.activeElement;
    heading.textContent = seasons.name(season);
    choose.value = String(season);
    $("prevSeason").disabled = pos === catalog.ids.length-1;
    $("nextSeason").disabled = pos === 0;
    $("currentSeason").disabled = !catalog.seasons.has(current) || current === season;
    if (["prevSeason","nextSeason","currentSeason"].includes(activeNav?.id) && activeNav.disabled) {
      choose.focus({preventScroll:true});
    }
    const sort = $("seasonSort").value;
    const {results,counts,available,owned,interests,unknown,dismissed,tagged,genreCounts} =
      seasons.browse(catalog,{rows,sources,statuses,notes,plans,preferences:seasonPreferences},
      {season,day:selectedDay,sort,query:$("seasonQuery").value.trim(),hide:$("seasonHide").checked});
    const entries = catalog.seasons.get(season) || [], total = entries.length;
    const extra = entries.filter(row => supplemented.has(row.item.id)).length;
    $("seasonIntro").textContent = `收录 ${total} 部 · 已追 ${owned} 部`+
      (!catalog.seasons.has(current) ? " · 本季未收录，显示所选季度" : "");
    const coverage = `本季 ${total} 部中有 ${tagged} 部收录题材。` +
      (tagged ? `Wikidata ${tagged-extra} 部，作品资料补录 ${extra} 部。` : "") +
      (tagged < total ? "缺少标签的作品仍会按其他线索推荐。" : "");
    $("seasonCoverage").textContent = coverage;
    $("prefCoverage").textContent = "数字为本季各题材的作品数，可跨季选择。" + coverage;
    for (const chip of $("prefGenres").children) {
      const genre = chip.dataset.option;
      chip.lastElementChild.textContent = genreCounts[genre];
      chip.setAttribute("aria-label",`${genre}，本季 ${genreCounts[genre]} 部`);
    }
    renderPreferences();
    const dayButtons = $("seasonDays");
    const dayIndex = [...dayButtons.children].indexOf(document.activeElement);
    dayButtons.replaceChildren(renderDay(null,"全部",available),
      ...[1,2,3,4,5,6,0].map(i => renderDay(i,days[i],counts[i])),renderDay(-1,"待定",unknown));
    if (dayIndex >= 0) dayButtons.children[dayIndex]?.focus({preventScroll:true});
    $("seasonCount").textContent = `${results.length} 部` + (sort !== "match" || !results.length ? "" :
      interests ? ` · ${interests} 部符合偏好、片单或排期` : " · 按开播日距今天的远近排列") +
      (dismissed ? ` · 已隐藏 ${dismissed} 部不感兴趣的作品` : "");
    const active = document.activeElement;
    const activeCard = active?.closest?.(".seasonCard");
    const focusId = activeCard?.dataset.subject;
    const focusIndex = focusId ? [...grid.children].indexOf(activeCard) : -1;
    const focusVote = active?.dataset?.vote;
    const focusCta = !!active?.classList?.contains("cta");
    const prevCount = grid.children.length;
    const fromMore = active?.id === "seasonMore";
    grid.replaceChildren(...results.slice(0,limit).map(renderCard));
    if (!results.length) grid.append(node("p",dismissed ? "可在「推荐偏好」移除标记，或切到「开播先后」查看。" :
      "当前条件下没有作品，试试其他星期或重置筛选。","empty"));
    const pendingHandled = pendingFocus
      ? applyPendingFocus((seasonPreferences.votes[Number(pendingFocus.subject)] || null) === pendingFocus.expected)
      : false;
    if (!pendingHandled) {
      if (focusId) {
        const target = grid.querySelector(`[data-subject="${focusId}"]`) || grid.children[Math.min(focusIndex,grid.children.length-1)];
        const action = focusVote ? `[data-vote="${focusVote}"]` : focusCta ? ".cta:enabled" : null;
        const control = (action && target?.querySelector(action)) || target?.querySelector("button:enabled");
        (control || $("seasonQuery")).focus({preventScroll:true});
      } else if (fromMore && results.length <= limit) {
        (grid.children[prevCount]?.querySelector("button") || $("openSeasonPrefs")).focus({preventScroll:true});
      }
    }
    $("seasonMore").hidden = results.length <= limit;
  }
  $("prevSeason").onclick = () => select(catalog.ids[catalog.ids.indexOf(season)+1]);
  $("nextSeason").onclick = () => select(catalog.ids[catalog.ids.indexOf(season)-1]);
  $("currentSeason").onclick = () => {
    const current = seasons.quarter(new Date());
    if (catalog?.seasons.has(current)) select(current);
  };
  choose.onchange = () => select(Number(choose.value));
  $("seasonMore").onclick = () => { limit += seasons.pageSize; draw(); };
  for (const id of ["seasonHide","seasonQuery","seasonSort"]) {
    $(id).oninput = () => { limit = seasons.pageSize; dismissFeedback(); draw(); };
  }
  $("resetSeason").onclick = () => {
    $("seasonQuery").value = "";
    $("seasonHide").checked = true;
    $("seasonSort").value = "match";
    select(season);
  };
  let ready = false, topics;
  const genresReady = fetch("assets/anime_genres.json").then(r => r.ok ? r.json() : null).catch(() => null);
  Promise.all([catalogReady,genresReady]).then(([digest,data]) => {
    if (digest && data?.index_sha256 === digest) topics = seasons.genreIndex(data,supplemented);
  }).catch(() => { topics = new Map(); supplemented.clear(); }).finally(() => { ready = true; draw(); });
  window.addEventListener("hashchange",() => {
    if ($("seasonView").hidden) { panel.close(); dismissFeedback(); }
  });
  return draw;
})();
