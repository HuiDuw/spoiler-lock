"use strict";
(() => {
  const A = WatchAssistant;
  const keys = {watchList:[],watchStatuses:{},watchSources:{},watchUpdates:{},watchPlans:{},watchMoments:{},
    watchActivity:{},hubPacks:{},customPacks:{},hubCatalog:null,runMode:"standalone",apiBase:"http://127.0.0.1:8000"};
  const work = $("assistantWork"), question = $("assistantQuery"), span = $("recapSpan");
  const active = () => location.hash.split("/")[0] === "#assistant";
  let playerTarget;
  const stamp = (ep,ms) => `第 ${ep} 集`+(ms === null ? " · 已看完" : ` · ${clock(ms/1000)}`);
  const isMac = /mac/i.test(navigator.platform || navigator.userAgent || "");
  const getAsset = file => fetch(chrome.runtime.getURL("assets/"+file+".json")).then(r => {
    if (!r.ok) throw Error("asset_http_error");
    return r.json();
  });
  const stable = value => JSON.stringify(value,(_,v) => {
    if (!v || typeof v !== "object" || Array.isArray(v)) return v;
    return Object.fromEntries(Object.keys(v).sort().map(k => [k,v[k]]));
  });
  const nav = (label,href) => {
    const a = node("a",label);
    a.href = href;
    return a;
  };
  const copyButton = (id,label) => {
    const btn = node("button",label,"assistantCopy");
    btn.type = "button";
    btn.id = id;
    return btn;
  };
  // 动态挂载复制按钮与快捷键提示，无需修改共享的 shelf.html。
  const replyActions = node("div",null,"row replyActions");
  const copyReply = copyButton("copyReply","复制内容");
  copyReply.hidden = true;
  const stopService = $("stopService");
  stopService.before(replyActions);
  replyActions.append(copyReply,stopService);
  const moreFacts = $("moreFacts");
  const factActions = node("div",null,"recapFactActions");
  const copyRecap = copyButton("copyRecap","复制回顾");
  copyRecap.hidden = true;
  moreFacts.before(factActions);
  factActions.append(moreFacts,copyRecap);
  const shortcutHint = node("small",`${isMac ? "⌘+Enter" : "Ctrl+Enter"} 离线查找 · Esc 取消请求`);
  shortcutHint.id = "assistantShortcutHint";
  $("assistantQuestion").append(shortcutHint);

  let assets, catalogData, state, options = [], view = null, version = 0, pending = null, selectedKey, today;
  let composing = false, assetFailed = false, optionSignature = "";
  const copyTimers = new Map();
  const isImeEvent = event => composing || event?.isComposing === true || event?.keyCode === 229;

  function resetCopy(btn) {
    clearTimeout(copyTimers.get(btn));
    copyTimers.delete(btn);
    if (btn.dataset.label) btn.textContent = btn.dataset.label;
    delete btn.dataset.copied;
    delete btn.dataset.failed;
  }
  async function writeClipboard(text) {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return;
    }
    const helper = document.createElement("textarea");
    helper.value = text;
    helper.setAttribute("readonly","");
    helper.style.cssText = "position:fixed;left:-9999px;top:0;opacity:0";
    document.body.append(helper);
    helper.select();
    try {
      if (!document.execCommand("copy")) throw Error("copy_failed");
    } finally {
      helper.remove();
    }
  }
  async function handleCopy(btn,text) {
    if (!text) return;
    btn.dataset.label ??= btn.textContent;
    resetCopy(btn);
    try {
      await writeClipboard(text);
      btn.textContent = "已复制";
      btn.dataset.copied = "true";
    } catch {
      btn.textContent = "复制失败";
      btn.dataset.failed = "true";
    }
    copyTimers.set(btn,setTimeout(() => resetCopy(btn),1800));
  }
  function cancel() {
    pending?.abort();
    pending = null;
    resetCopy(copyReply);
    copyReply.hidden = true;
    stopService.hidden = true;
    $("assistantReply").hidden = true;
    delete $("assistantReply").dataset.tone;
    $("assistantAnswer").textContent = $("replyMode").textContent = "";
    $("askService").disabled = $("recapService").disabled = false;
  }
  function clearRecap(hide=true) {
    cancel();
    resetCopy(copyRecap);
    copyRecap.hidden = true;
    view = null;
    $("recapView").hidden = hide;
    $("recapDossier").removeAttribute("href");
    for (const id of ["recapFacts","recapCharacters","recapLimit","recapDescription"]) $(id).replaceChildren();
    $("recapThreads").querySelector("div").replaceChildren();
    $("recapThreads").open = false;
  }
  function reply(label,answer,waiting=false,tone="") {
    const box = $("assistantReply");
    box.hidden = false;
    if (tone) box.dataset.tone = tone;
    else delete box.dataset.tone;
    stopService.hidden = !waiting;
    copyReply.hidden = waiting || !answer;
    if (waiting) resetCopy(copyReply);
    $("askService").disabled = $("recapService").disabled = waiting;
    $("replyMode").textContent = label;
    $("assistantAnswer").textContent = answer;
  }
  function localAnswer() {
    cancel();
    const query = question.value.trim();
    if (!view) return;
    if (!query) {
      reply("提示","请先输入人名或已出现的剧情线索。",false,"warn");
      return question.focus();
    }
    reply("离线查找",A.askLocal(view,query));
  }
  function pickAction({label,action,href,row,detail},extra=false) {
    const internal = href.startsWith("#");
    const go = internal ? nav(action,href) : queueLink(action,href);
    go.setAttribute("aria-label",`${row.title} · ${label} · ${detail} · ${action}`);
    go.dataset.task = label;
    if (extra) {
      go.className = "pickExtra";
      go.textContent = (href === "#queue/catchup" ? "待补 · " : "") + detail + " →";
    }
    if (internal) go.addEventListener("click",event => {
      if (event.defaultPrevented || event.ctrlKey || event.altKey || event.metaKey || event.shiftKey) return;
      // Locate the work in this tab only. Its key may contain a private title.
      window.addEventListener("hashchange",()=>{
        if (location.hash !== href) return;
        const group = href === "#queue/catchup" ? "catchupList" : "agendaList";
        const line = [...$(group).children].find(el=>el.dataset.work === row.key);
        const heading = line?.querySelector("h3");
        if (heading) {
          heading.tabIndex = -1;
          heading.focus({preventScroll:true});
          line.scrollIntoView({block:"nearest"});
        }
      },{once:true});
    });
    return go;
  }
  function renderToday(board,now) {
    $("assistantDate").textContent = `${md(now)} · ${weekday(now)}`;
    const picks = A.picks(board), list = $("assistantPicks");
    const active = document.activeElement;
    const focused = list.contains(active) && active.dataset.task;
    const focusKey = focused && active.closest("[data-work]")?.dataset.work;
    list.replaceChildren();
    for (const pick of picks) {
      const {label,row,detail,extras} = pick;
      const cell = node("div");
      cell.dataset.work = row.key;
      const head = node("div",null,"row");
      head.append(node("small",label),pickAction(pick));
      cell.append(head,node("strong",row.title),node("span",detail));
      for (const extra of extras) cell.append(pickAction(extra,true));
      list.append(cell);
    }
    if (!picks.length) {
      const empty = node("p",state.watchList.length ? "暂无未看完的分集或今日排期。" : "先挑一部想看的作品，开始观看后再来续看。");
      empty.append(nav("逛逛新番 →","#season"));
      list.append(empty);
    }
    if (focused) {
      const cell = [...list.children].find(el=>el.dataset.work === focusKey);
      const same = cell && [...cell.querySelectorAll("a")].find(a=>a.dataset.task === focused);
      (same || cell?.querySelector("a") || list.querySelector("a"))?.focus({preventScroll:true});
    }
  }
  function drawFacts(expanded=false) {
    const facts = $("recapFacts");
    facts.replaceChildren();
    for (const f of expanded ? view.facts : view.facts.slice(-4)) {
      const line = node("div");
      const at = A.formatFactTime(f.revealed_at_ms);
      line.append(node("b","第 "+f.revealed_at_ep+" 集"+(at ? " · "+at : "")),node("p",f.summary));
      facts.append(line);
    }
    if (!view.facts.length) {
      facts.append(node("p","这段进度内还没有可展示的剧情事实。未标明秒数的本集内容会在看完后解锁。"));
      if (Number(span.value) === 1 && view.snap.facts.length > 0) {
        const widen = actionButton("改为自动范围查看前情",() => {
          span.value = "0";
          renderChoice();
        });
        widen.className = "emptyFactAction";
        facts.append(widen);
      }
    }
    moreFacts.hidden = view.facts.length <= 4;
    moreFacts.textContent = expanded ? "只看最近 4 条" : `展开本段全部 ${view.facts.length} 条`;
    moreFacts.onclick = () => drawFacts(!expanded);
  }
  function renderChoice(live=false) {
    const choice = options.find(x => x.row.key === work.value);
    if (!choice) return clearRecap();
    const {row,latest,gap,reason} = choice;
    const switchedWork = selectedKey !== row.key;
    if (switchedWork) {
      question.value = "";
      span.value = "0";
    }
    selectedKey = row.key;
    PersonalMoments.render(row,state);
    $("lastPosition").textContent = latest ? `第 ${latest.number} 集 · ${clock(latest.at)}`+(latest.done ? " · 已看完" : "") : "还没有本机播放记录";
    $("lastActivity").textContent = gap === null ? "近 30 天没有可用的观看时长记录" :
      "最近一次时长记录 · "+(gap ? `${gap} 天前` : "今天");
    const displayReason = reason || (assetFailed && !choice.pack ? "内置知识包资料读取失败，请点击重试或稍后刷新页面。" : "");
    $("assistantReason").hidden = !displayReason;
    $("assistantReason").textContent = displayReason;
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
    const samePackId = next && view && next.pack.pack_id === view.pack.pack_id;
    const samePackRef = live && samePackId && next.pack === view.pack;
    const unchangedView = samePackRef && next.episode === view.episode && next.ms === view.ms && next.from === view.from;
    if (unchangedView) return;
    // 切换回顾范围或进度前进时保留草稿；仅在切换作品、更换知识包版本或进度回退时清空提问。
    const rolledBack = samePackId && (next.episode < view.episode ||
      (next.episode === view.episode && (next.ms ?? Infinity) < (view.ms ?? Infinity)));
    const resetDraft = !next || switchedWork || (view && (!samePackId || (live && !samePackRef) || rolledBack));
    if (resetDraft) question.value = "";
    clearRecap(!next);
    view = next;
    if (!view) return;
    $("recapView").hidden = false;
    $("recapLimit").textContent = "看到 "+stamp(view.episode,view.ms);
    $("recapDossier").href = "dossier.html?pack="+encodeURIComponent(view.pack.pack_id);
    const title = view.from === view.episode ? `第 ${view.from} 集` : `第 ${view.from}–${view.episode} 集`;
    $("recapDescription").textContent = `${title} · ${view.facts.length} 条已解锁事实 · 本机生成`;
    drawFacts();
    copyRecap.hidden = !view.facts.length && !view.open.length;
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
    question.placeholder = view.snap.nodes.length ?
      "输入人名或已出现的线索，也可以点上方人物查看档案" :
      "当前进度尚未解锁登场角色，可先输入线索关键词查找";
    const base = A.endpoint(state);
    const isCustom = Object.hasOwn(state.customPacks || {},view.pack.pack_id);
    const invalidEndpoint = state.runMode === "local_backend" && !base;
    const enabled = Boolean(base) && !isCustom;
    $("askService").hidden = $("recapService").hidden = !enabled;
    const modeEl = $("assistantMode");
    if (invalidEndpoint) {
      modeEl.dataset.warn = "true";
      modeEl.textContent = "本机服务地址无效（仅支持 http/https 的 localhost、127.0.0.1 或 [::1]，不含账号密码、查询参数或锚点），已保持离线模式。";
    } else {
      delete modeEl.dataset.warn;
      modeEl.textContent = enabled ? "默认离线。调用本地服务前会确认发送范围。" :
        isCustom ? "自定义知识包仅在本机查找。" :
        "默认离线。可在扩展弹窗的引擎设置中连接本机 Python 服务，按需使用 AI。";
    }
  }
  function renderState(live=false) {
    const saved = state, [registry,builtins] = catalogData;
    const statusEl = $("assistantStatus");
    statusEl.replaceChildren();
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
        PersonalMoments.clear();
        $("assistantBody").hidden = true;
        work.replaceChildren();
        optionSignature = "";
        selectedKey = null;
        question.value = "";
        if (saved.watchList.length) {
          statusEl.append(document.createTextNode("搁置和弃番作品已隐藏。恢复追番后即可回顾。"),nav("前往我的追番 →","#library"));
        } else {
          statusEl.append(document.createTextNode("在 B 站护盾中加入追番后，可按本机进度回顾已看内容。"),nav("逛逛新番 →","#season"));
        }
        return;
      }
      const nextSignature = options.map(x => `${x.row.key}\0${x.row.title}\0${x.point ? 1 : 0}`).join("\n");
      const pick = options.find(x => x.row.key === selectedKey) ||
        options.find(x => x.point && board.resume.some(r => r.row.key === x.row.key)) ||
        options.find(x => x.point) || options.find(x => x.latest) || options[0];
      if (nextSignature !== optionSignature) {
        optionSignature = nextSignature;
        work.replaceChildren(...options.map(x => new Option(x.row.title+(x.point ? "" : " · 暂无剧情包回顾"),x.row.key)));
      }
      work.value = pick.row.key;
      if (assetFailed) {
        statusEl.append(document.createTextNode("未能读取内置知识包资料，部分回顾可能不可用。"),actionButton("重试",refresh));
      }
      renderChoice(live);
      $("assistantBody").hidden = false;
      if (playerTarget) {
        const target = playerTarget;
        playerTarget = null;
        if (!PersonalMoments.fromPlayer(target))
          statusEl.textContent = "播放位置已变化，请重新选择便签位置。";
      }
    } catch {
      clearRecap();
      PersonalMoments.clear();
      $("assistantBody").hidden = true;
      $("assistantPicks").replaceChildren();
      optionSignature = "";
      statusEl.append(document.createTextNode("未能核对片单或知识包，请检查本机记录。"),actionButton("重试",refresh));
    }
  }
  async function refresh() {
    const current = ++version;
    clearRecap();
    PersonalMoments.clear(true);
    state = null;
    optionSignature = "";
    $("assistantBody").hidden = true;
    $("assistantPicks").replaceChildren();
    $("assistantStatus").replaceChildren();
    options = [];
    if (!active()) {
      selectedKey = null;
      playerTarget = null;
      span.value = "0";
      question.value = "";
      composing = false;
      return;
    }
    try {
      assets ??= Promise.all([getAsset("registry"),getAsset("packs_bundle")]).then(data => {
        assetFailed = false;
        return data;
      }).catch(() => {
        assets = null;
        assetFailed = true;
        return [{packs:[],revision:0},{}];
      });
      const [saved,data] = await Promise.all([chrome.storage.local.get(keys),assets]);
      if (current !== version || !active()) return;
      state = saved;
      catalogData = data;
      renderState();
    } catch {
      if (current === version) {
        $("assistantStatus").replaceChildren(document.createTextNode("未能读取本机片单。"),actionButton("重试",refresh));
      }
    }
  }
  const unchanged = async (task,currentView,currentKey) => {
    const checked = await chrome.storage.local.get(keys).catch(() => null);
    if (task !== pending || !active() || view !== currentView || selectedKey !== currentKey) return false;
    if (!checked) {
      question.value = "";
      refresh();
      return false;
    }
    const resetKeys = ["hubPacks","customPacks","hubCatalog","runMode","apiBase"];
    if (resetKeys.some(key => stable(checked[key]) !== stable(state[key]))) {
      question.value = "";
      refresh();
      return false;
    }
    try {
      const [registry,builtins] = catalogData;
      const packs = SpoilerHub.merge(builtins,checked,registry);
      const nextChoice = A.choices(checked,packs,SpoilerHub.latest(registry,checked.hubCatalog).packs,new Date())
        .find(x => x.row.key === currentKey);
      const next = A.windowFor(nextChoice,Number(span.value));
      if (!next || next.pack.pack_id !== currentView.pack.pack_id) {
        question.value = "";
        refresh();
        return false;
      }
      if (next.episode !== currentView.episode || next.ms !== currentView.ms ||
          next.from !== currentView.from || stable(next.facts) !== stable(currentView.facts)) {
        const rolledBack = next.episode < currentView.episode ||
          (next.episode === currentView.episode && (next.ms ?? Infinity) < (currentView.ms ?? Infinity));
        if (rolledBack) question.value = "";
        refresh();
        return false;
      }
    } catch {
      question.value = "";
      refresh();
      return false;
    }
    return true;
  };
  const MAX_SERVICE_BYTES = 512 * 1024;
  async function service(ask) {
    if (!state || !view || pending) return;
    const base = A.endpoint(state), query = ask ? question.value.trim() : "";
    if (!base || Object.hasOwn(state.customPacks || {},view.pack.pack_id)) return;
    if (ask && !query) {
      reply("提示","请先输入人名或已出现的剧情线索。",false,"warn");
      return question.focus();
    }
    const currentView = view, currentKey = selectedKey, currentVersion = version;
    const payload = A.payload(currentView,query);
    if (!confirm(`将《${currentView.pack.title}》的知识包编号、${stamp(currentView.episode,currentView.ms)}和${ask ? "当前问题" : "回顾范围"}发送至 ${base}？服务可能使用已配置的外部模型并产生费用。`)) return;
    // 确认对话框期间可能发生切换作品、进度回退或配置变更，需再次校验快照一致性。
    if (currentVersion !== version || !active() || !state || view !== currentView || selectedKey !== currentKey ||
        pending || A.endpoint(state) !== base || Object.hasOwn(state.customPacks || {},currentView.pack.pack_id) ||
        (ask && question.value.trim() !== query)) return;
    const task = pending = new AbortController();
    let timedOut = false;
    let httpFailed = false;
    reply("本地服务处理中","仍可取消或改用离线查找。",true);
    const timer = setTimeout(() => {
      timedOut = true;
      task.abort();
    },20000);
    try {
      if (!await unchanged(task,currentView,currentKey)) return;
      const response = await SpoilerLoopback.post(base,ask ? "/api/qa" : "/api/recap",payload,task.signal);
      if (!response.ok) {
        httpFailed = true;
        throw Error("http_error");
      }
      const data = await SpoilerLoopback.read(response,MAX_SERVICE_BYTES);
      if (!await unchanged(task,currentView,currentKey)) return;
      const answer = A.checkedAnswer(currentView,query,data);
      if (!answer || task.signal.aborted || view !== currentView) throw Error("invalid_answer");
      reply(ask ? "本地服务 · 剧情问答" : "本地服务 · 前情回顾",answer);
    } catch (err) {
      if (task !== pending || !active() || !await unchanged(task,currentView,currentKey)) return;
      const label = timedOut ? "本地服务响应超时 · 已切回离线" :
        (err.message === "pairing" || err.message?.includes("授权")) ? "请在扩展弹窗重新连接本机服务 · 已切回离线" :
        httpFailed ? "本地服务暂不可用 · 已切回离线" : "服务未返回可核对的内容 · 已切回离线";
      reply(label,ask ? A.askLocal(currentView,query) : "请查看本机生成的前情回顾。",false,"warn");
    } finally {
      clearTimeout(timer);
      if (task === pending) pending = null;
    }
  }
  work.onchange = span.onchange = () => renderChoice();
  globalThis.openWatchAssistant = key => {
    selectedKey = key;
    if (active()) {
      if (state && catalogData) renderState();
      else refresh();
      return;
    }
    location.hash = "#assistant";
  };
  copyReply.onclick = () => handleCopy(copyReply,$("assistantAnswer").textContent.trim());
  copyRecap.onclick = () => handleCopy(copyRecap,A.formatRecapText(view));
  question.addEventListener("compositionstart",() => { composing = true; });
  question.addEventListener("compositionend",() => { composing = false; });
  question.addEventListener("blur",() => { composing = false; });
  question.addEventListener("keydown",event => {
    if (isImeEvent(event)) return;
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      localAnswer();
    }
  });
  document.addEventListener("keydown",event => {
    if (!active() || isImeEvent(event) || document.querySelector("dialog[open]")) return;
    if (event.key === "Escape") {
      if (pending || !$("assistantReply").hidden) {
        event.preventDefault();
        cancel();
      }
      return;
    }
    const target = event.target;
    const editable = target && (target.matches?.("input,textarea,select,button,[contenteditable='true']") || target.isContentEditable);
    if (event.key === "/" && !editable && !event.ctrlKey && !event.metaKey && !event.altKey && !$("recapView").hidden) {
      event.preventDefault();
      question.focus();
    }
  });
  $("assistantQuestion").onsubmit = event => {
    event.preventDefault();
    if (composing) return;
    localAnswer();
  };
  $("askService").onclick = () => service(true);
  $("recapService").onclick = () => service(false);
  question.oninput = stopService.onclick = cancel;
  window.addEventListener("hashchange",refresh);
  window.addEventListener("pagehide",() => {
    composing = false;
    clearRecap();
    PersonalMoments.clear();
  });
  window.addEventListener("pageshow",e => { if (e.persisted) refresh(); });
  chrome.storage.onChanged.addListener((changes,area) => {
    if (area !== "local") return;
    if (changes.runMode || changes.apiBase) SpoilerLoopback.forget();
    PersonalMoments.prune(changes);
    if (!active() || !Object.keys(changes).some(k => Object.hasOwn(keys,k))) return;
    if (!state) return refresh();
    // Keep focus and typed questions during ordinary player ticks. Invalidate answers
    // synchronously on an actual cursor change, pack replacement or service reconfiguration.
    for (const k of Object.keys(keys)) if (changes[k]) state[k] = changes[k].newValue ?? keys[k];
    const reset = ["hubPacks","customPacks","hubCatalog","runMode","apiBase"].some(k => changes[k]);
    renderState(!reset);
  });
  chrome.permissions.onRemoved.addListener(change=>{
    if (!change.origins?.some(value=>SpoilerLoopback.origins.includes(value))) return;
    SpoilerLoopback.forget();
    if (active() && pending) cancel();
  });
  setInterval(() => {
    if (active() && today !== dateKey(new Date())) refresh();
  },60000);
  async function start() {
    const token = /^#assistant\/write\/([a-f0-9-]{36})$/.exec(location.hash)?.[1];
    if (token) {
      history.replaceState(null,"","#assistant");
      const result = await chrome.runtime.sendMessage({type:"TAKE_MOMENT",token}).catch(()=>null);
      if (!active()) return;
      if (result?.ok) {
        playerTarget = result.target;
        selectedKey = playerTarget.key;
      } else playerTarget = {};
    }
    await refresh();
  }
  start();
})();
