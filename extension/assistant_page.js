"use strict";
(() => {
  const A = WatchAssistant;
  const keys = {watchList:[],watchStatuses:{},watchSources:{},watchUpdates:{},watchPlans:{},
    watchActivity:{},hubPacks:{},customPacks:{},hubCatalog:null,runMode:"standalone",apiBase:"http://127.0.0.1:8000"};
  const work = $("assistantWork"), question = $("assistantQuery"), span = $("recapSpan");
  const active = () => location.hash.split("/")[0] === "#assistant";
  const stamp = (ep,ms) => `第 ${ep} 集`+(ms === null ? " · 已看完" : ` · ${clock(ms/1000)}`);
  const getAsset = file => fetch(chrome.runtime.getURL("assets/"+file+".json")).then(r => r.json());
  const nav = (label,href) => {
    const a = node("a",label);
    a.href = href;
    return a;
  };
  let assets, catalogData, state, options = [], view = null, version = 0, pending = null, selectedKey, today;

  function cancel() {
    pending?.abort();
    pending = null;
    $("assistantReply").hidden = true;
    $("assistantAnswer").textContent = $("replyMode").textContent = "";
    $("askService").disabled = $("recapService").disabled = false;
  }
  function clearRecap(hide=true) {
    cancel();
    view = null;
    $("recapView").hidden = hide;
    $("recapDossier").removeAttribute("href");
    for (const id of ["recapFacts","recapCharacters","recapLimit","recapDescription"]) $(id).replaceChildren();
    $("recapThreads").querySelector("div").replaceChildren();
    $("recapThreads").open = false;
  }
  function reply(label,answer,waiting=false) {
    $("assistantReply").hidden = false;
    $("stopService").hidden = !waiting;
    $("askService").disabled = $("recapService").disabled = waiting;
    $("replyMode").textContent = label;
    $("assistantAnswer").textContent = answer;
  }
  function localAnswer() {
    cancel();
    if (!view || !question.value.trim()) return question.focus();
    reply("离线查找",A.askLocal(view,question.value.trim()));
  }
  function renderToday(board,now) {
    $("assistantDate").textContent = `${md(now)} · ${weekday(now)}`;
    const picks = A.picks(board), list = $("assistantPicks");
    list.replaceChildren();
    for (const {label,row,detail,action,href} of picks) {
      const cell = node("div");
      const go = href.startsWith("#") ? nav(action,href) : queueLink(action,href);
      const head = node("div",null,"row");
      head.append(node("small",label),go);
      cell.append(head,node("strong",row.title),node("span",detail));
      list.append(cell);
    }
    if (!picks.length) {
      const empty = node("p",state.watchList.length ? "暂无未看完的分集或今日排期。" : "先挑一部想看的作品，开始观看后再来续看。");
      empty.append(nav("逛逛新番 →","#season"));
      list.append(empty);
    }
  }
  function drawFacts(expanded=false) {
    const facts = $("recapFacts");
    facts.replaceChildren();
    for (const f of expanded ? view.facts : view.facts.slice(-4)) {
      const line = node("div");
      const at = f.revealed_at_ms == null ? "" : ` · ${f.revealed_at_ms/1000} 秒`;
      line.append(node("b","第 "+f.revealed_at_ep+" 集"+at),node("p",f.summary));
      facts.append(line);
    }
    if (!view.facts.length) facts.append(node("p","这段进度内还没有可展示的剧情事实。未标明秒数的本集内容会在看完后解锁。"));
    $("moreFacts").hidden = view.facts.length <= 4;
    $("moreFacts").textContent = expanded ? "只看最近 4 条" : `展开本段全部 ${view.facts.length} 条`;
    $("moreFacts").onclick = () => drawFacts(!expanded);
  }
  function renderChoice(live=false) {
    const choice = options.find(x => x.row.key === work.value);
    if (!choice) return clearRecap();
    const {row,latest,gap,reason} = choice;
    if (selectedKey !== row.key) {
      question.value = "";
      span.value = "0";
    }
    selectedKey = row.key;
    $("lastPosition").textContent = latest ? `第 ${latest.number} 集 · ${clock(latest.at)}`+(latest.done ? " · 已看完" : "") : "还没有本机播放记录";
    $("lastActivity").textContent = gap === null ? "近 30 天没有可用的观看时长记录" :
      "最近一次时长记录 · "+(gap ? `${gap} 天前` : "今天");
    $("assistantReason").hidden = !reason;
    $("assistantReason").textContent = reason;
    const actions = $("assistantActions");
    actions.replaceChildren();
    if (latest) {
      actions.append(queueLink(latest.done ? "重看本集 ↗" : "打开上次位置 ↗",link(latest,latest.done)),
        actionButton("管理进度",() => openEditor(row)));
      if (!choice.pack) actions.append(nav(choice.packId ? "核对知识包" : "查找知识包",
        choice.packId ? "hub.html#"+encodeURIComponent(choice.packId) : "hub.html"));
    } else {
      actions.append(actionButton("关联进度",() => openCatalog(row)),
        actionButton("设置排期",() => openPlan(row)),actionButton("管理待看",() => openEditor(row)));
    }
    const next = A.windowFor(choice,Number(span.value));
    const samePack = live && next && view && next.pack === view.pack;
    const unchanged = samePack && next.episode === view.episode && next.ms === view.ms && next.from === view.from;
    if (unchanged) return;
    if (!next || (view && (!samePack || next.episode < view.episode ||
        (next.episode === view.episode && (next.ms ?? Infinity) < (view.ms ?? Infinity))))) question.value = "";
    clearRecap(!next);
    view = next;
    if (!view) return;
    $("recapView").hidden = false;
    $("recapLimit").textContent = "看到 "+stamp(view.episode,view.ms);
    $("recapDossier").href = "dossier.html?pack="+encodeURIComponent(view.pack.pack_id);
    const title = view.from === view.episode ? `第 ${view.from} 集` : `第 ${view.from}–${view.episode} 集`;
    $("recapDescription").textContent = `${title} · ${view.facts.length} 条已解锁事实 · 本机生成`;
    drawFacts();
    const threads = $("recapThreads");
    threads.hidden = !view.open.length;
    for (const f of view.open) {
      const line = node("p");
      line.append(node("b",f.title+"　"),document.createTextNode(f.planted_desc));
      threads.querySelector("div").append(line);
    }
    for (const ch of view.snap.nodes.slice(0,6)) {
      const pick = actionButton(ch.name,() => {
        question.value = ch.name+"是谁？";
        localAnswer();
      });
      $("recapCharacters").append(pick);
    }
    const enabled = A.endpoint(state) && !Object.hasOwn(state.customPacks,view.pack.pack_id);
    $("askService").hidden = $("recapService").hidden = !enabled;
    $("assistantMode").textContent = enabled ? "默认离线。调用本地服务前会确认发送范围。" :
      Object.hasOwn(state.customPacks,view.pack.pack_id) ? "自定义知识包仅在本机查找。" :
      "默认离线。可在扩展弹窗的引擎设置中连接本机 Python 服务，按需使用 AI。";
  }
  function renderState(live=false) {
    const saved = state, [registry,builtins] = catalogData;
    $("assistantStatus").textContent = "";
    try {
      const now = new Date();
      today = dateKey(now);
      const board = WatchUpdates.dashboard(WatchShelf.validate(saved.watchList),saved.watchSources,
        saved.watchUpdates,saved.watchPlans,saved.watchStatuses,now);
      renderToday(board,now);
      const packs = SpoilerHub.merge(builtins,saved,registry);
      options = A.choices(saved,packs,SpoilerHub.latest(registry,saved.hubCatalog).packs,now);
      if (!options.length) {
        clearRecap();
        $("assistantBody").hidden = true;
        work.replaceChildren();
        selectedKey = null;
        question.value = "";
        $("assistantStatus").textContent = saved.watchList.length ?
          "搁置和弃番作品已隐藏。恢复追番后即可回顾。" : "在 B 站护盾中加入追番后，可按本机进度回顾已看内容。";
        return;
      }
      work.replaceChildren(...options.map(x => new Option(x.row.title+(x.point ? "" : " · 暂无回顾"),x.row.key)));
      const pick = options.find(x => x.row.key === selectedKey) ||
        options.find(x => x.point && board.resume.some(r => r.row.key === x.row.key)) ||
        options.find(x => x.point) || options.find(x => x.latest) || options[0];
      work.value = pick.row.key;
      renderChoice(live);
      $("assistantBody").hidden = false;
    } catch {
      clearRecap();
      $("assistantBody").hidden = true;
      $("assistantPicks").replaceChildren();
      $("assistantStatus").textContent = "未能核对片单或知识包，请检查本机记录。";
    }
  }
  async function refresh() {
    const current = ++version;
    clearRecap();
    state = null;
    $("assistantBody").hidden = true;
    $("assistantPicks").replaceChildren();
    $("assistantStatus").textContent = "";
    options = [];
    if (!active()) {
      selectedKey = null;
      span.value = "0";
      question.value = "";
      return;
    }
    try {
      assets ??= Promise.all([getAsset("registry"),getAsset("packs_bundle")]).catch(() => {
        assets = null;
        return [{packs:[],revision:0},{}];
      });
      const [saved,data] = await Promise.all([chrome.storage.local.get(keys),assets]);
      if (current !== version || !active()) return;
      state = saved;
      catalogData = data;
      renderState();
    } catch {
      if (current === version) $("assistantStatus").textContent = "未能读取本机片单。";
    }
  }
  const unchanged = async task => {
    const checked = await chrome.storage.local.get(keys).catch(() => null);
    if (task !== pending || !active()) return false;
    if (!checked || Object.keys(keys).some(key => JSON.stringify(checked[key]) !== JSON.stringify(state[key]))) {
      question.value = "";
      refresh();
      return false;
    }
    return true;
  };
  async function service(ask) {
    const base = A.endpoint(state), query = ask ? question.value.trim() : "";
    if (!view || !base || pending || Object.hasOwn(state.customPacks,view.pack.pack_id)) return;
    if (ask && !query) return question.focus();
    const payload = A.payload(view,query);
    if (!confirm(`将《${view.pack.title}》的知识包编号、${stamp(view.episode,view.ms)}和${ask ? "当前问题" : "回顾范围"}发送至 ${base}？服务可能使用已配置的外部模型并产生费用。`)) return;
    const task = pending = new AbortController();
    reply("本地服务处理中","仍可取消或改用离线查找。",true);
    const timer = setTimeout(() => task.abort(),20000);
    try {
      if (!await unchanged(task)) return;
      const response = await fetch(base+(ask ? "/api/qa" : "/api/recap"),{
        method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload),
        credentials:"omit",redirect:"error",referrerPolicy:"no-referrer",signal:task.signal
      });
      const data = response.ok ? await response.json() : null;
      if (!await unchanged(task)) return;
      const answer = A.checkedAnswer(view,query,data);
      if (!answer || task.signal.aborted) throw Error();
      reply(ask ? "本地服务 · 剧情问答" : "本地服务 · 前情回顾",answer);
    } catch {
      if (task !== pending || !active() || !await unchanged(task)) return;
      reply("服务未返回可核对的内容 · 已切回离线",ask ? A.askLocal(view,query) : "请查看本机生成的前情回顾。");
    } finally {
      clearTimeout(timer);
      if (task === pending) pending = null;
    }
  }
  work.onchange = span.onchange = () => renderChoice();
  globalThis.openWatchAssistant = key => {
    selectedKey = key;
    location.hash = "#assistant";
  };
  $("assistantQuestion").onsubmit = event => { event.preventDefault(); localAnswer(); };
  $("askService").onclick = () => service(true);
  $("recapService").onclick = () => service(false);
  question.oninput = $("stopService").onclick = cancel;
  window.addEventListener("hashchange",refresh);
  window.addEventListener("pagehide",clearRecap);
  window.addEventListener("pageshow",e => { if (e.persisted) refresh(); });
  chrome.storage.onChanged.addListener((changes,area) => {
    if (area !== "local" || !active() || !Object.keys(changes).some(k => Object.hasOwn(keys,k))) return;
    if (!state) return refresh();
    // Keep focus and typed questions during ordinary player ticks. Invalidate answers
    // synchronously on an actual cursor change, pack replacement or service reconfiguration.
    for (const k of Object.keys(keys)) if (changes[k]) state[k] = changes[k].newValue ?? keys[k];
    const reset = ["hubPacks","customPacks","hubCatalog","runMode","apiBase"].some(k => changes[k]);
    renderState(!reset);
  });
  setInterval(() => {
    if (active() && today !== dateKey(new Date())) refresh();
  },60000);
  refresh();
})();
