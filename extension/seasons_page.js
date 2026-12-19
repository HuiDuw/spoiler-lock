"use strict";
globalThis.drawSeason = (() => {
  const seasons = WatchSeasons;
  const days = ["周日","周一","周二","周三","周四","周五","周六"];
  let catalog, season = null, selectedDay = null, limit = 18, busy = false;
  const heading = $("seasonLabel"), grid = $("seasonList"), choose = $("seasonSelect");
  const button = (label,click) => {
    const el = node("button",label);
    el.type = "button";
    el.onclick = click;
    return el;
  };
  function select(id) {
    season = id;
    selectedDay = null;
    limit = 18;
    draw();
  }
  function renderDay(id,label,n) {
    const el = button(label,() => {
      selectedDay = selectedDay === id ? null : id;
      limit = 18;
      draw();
      $("seasonDays").querySelector('[aria-pressed="true"]')?.focus({preventScroll:true});
    });
    el.append(node("b",String(n)));
    el.setAttribute("aria-pressed",String(id === selectedDay));
    return el;
  }
  function renderCard({item,weekday,time,saved,reasons}) {
    const el = node("article",null,"seasonCard");
    const date = item.start.slice(5).replace("-"," / ");
    const meta = node("div",null,"row");
    meta.append(node("strong",date+" 开播"),node("span",time ? days[weekday]+" "+time : "周播时间待定"));
    el.append(meta,node("h2",item.title));
    if (item.original && item.original !== item.title) el.append(node("small",item.original));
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
    const add = button(saved ? "已在片单" : "＋ 待看",async () => {
      if (busy || saved) return;
      busy = true;
      add.disabled = true;
      try {
        const result = await commit({type:"batchAdd",items:[{source:item}]});
        if (result.added) offerPending(item.title);
        else notify("片单已满或这部作品已加入，请核对片单。");
      } catch (err) { notify(err.message); }
      finally { busy = false; add.disabled = saved; }
    });
    add.disabled = saved;
    add.setAttribute("aria-label", (saved ? "已在片单 " : "加入待看 ")+item.title);
    add.className = "cta";
    el.dataset.subject = String(item.id);
    foot.append(more,add);
    el.append(foot);
    return el;
  }
  function draw() {
    if ($("seasonView").hidden || !ready) return;
    if (!catalog) {
      catalog = seasons.prepare(index);
      choose.replaceChildren(...catalog.ids.map(id => new Option(seasons.name(id),String(id))));
      choose.disabled = !catalog.ids.length;
    }
    if (!catalog.ids.length) {
      $("seasonCount").textContent = "本地索引读取失败，可到片单使用搜番追番。";
      return;
    }
    const current = seasons.quarter(new Date());
    season ??= catalog.ids.find(id => id <= current) ?? catalog.ids.at(-1);
    const pos = catalog.ids.indexOf(season);
    heading.textContent = seasons.name(season);
    choose.value = String(season);
    $("prevSeason").disabled = pos === catalog.ids.length-1;
    $("nextSeason").disabled = pos === 0;
    $("currentSeason").disabled = !catalog.seasons.has(current) || current === season;
    const sort = $("seasonSort").value;
    const {results,counts,available,owned,interests,unknown} = seasons.browse(catalog,{rows,sources,statuses,notes,plans},
      {season,day:selectedDay,sort,query:$("seasonQuery").value.trim(),hide:$("seasonHide").checked});
    $("seasonIntro").textContent = `收录 ${catalog.seasons.get(season).length} 部 · 已追 ${owned} 部`+
      (!catalog.seasons.has(current) ? " · 本季未收录，显示所选季度" : "");
    $("seasonDays").replaceChildren(renderDay(null,"全部",available),
      ...[1,2,3,4,5,6,0].map(i => renderDay(i,days[i],counts[i])),renderDay(-1,"待定",unknown));
    $("seasonCount").textContent = `${results.length} 部` + (sort !== "match" ? "" :
      interests ? ` · ${interests} 部与片单或排期相符` : " · 按开播日距今天的远近排列");
    grid.replaceChildren(...results.slice(0,limit).map(renderCard));
    if (!results.length) grid.append(node("p","当前条件下没有作品，试试其他星期或清空筛选。","empty"));
    $("seasonMore").hidden = results.length <= limit;
  }
  $("prevSeason").onclick = () => select(catalog.ids[catalog.ids.indexOf(season)+1]);
  $("nextSeason").onclick = () => select(catalog.ids[catalog.ids.indexOf(season)-1]);
  $("currentSeason").onclick = () => select(seasons.quarter(new Date()));
  choose.onchange = () => select(Number(choose.value));
  $("seasonMore").onclick = () => { limit += 18; draw(); };
  for (const id of ["seasonHide","seasonQuery","seasonSort"]) {
    $(id).oninput = () => { limit = 18; draw(); };
  }
  $("resetSeason").onclick = () => {
    $("seasonQuery").value = "";
    $("seasonHide").checked = true;
    $("seasonSort").value = "match";
    select(season);
  };
  let ready = false;
  catalogReady.then(() => { ready = true; draw(); });
  return draw;
})();
