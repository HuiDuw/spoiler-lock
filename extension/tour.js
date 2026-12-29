// The tour deliberately has no storage, extension messaging or live player access.
(async () => {
  "use strict";
  const $ = id => document.getElementById(id);
  const S = WatchShelf, P = WatchPlanner, U = WatchUpdates;
  const engine = new SpoilerLockStandalone.StandaloneEngine();
  async function assets() {
    // The downloadable HTML supplies this data inline at build time.
    if (globalThis.tourAssets) {
      const {pack,meta,binary} = globalThis.tourAssets;
      return {pack,meta,weights:Uint8Array.from(atob(binary),c=>c.charCodeAt(0)).buffer};
    }
    const responses = await Promise.all(["packs_bundle.json","textcnn_meta.json","textcnn_int8.bin"]
      .map(name=>fetch("assets/"+name)));
    if (responses.some(response=>!response.ok)) throw Error("Missing tour data");
    const [packs,meta,weights] = await Promise.all([responses[0].json(),responses[1].json(),responses[2].arrayBuffer()]);
    return {pack:packs.tide_letters,meta,weights};
  }

  let pack;
  try {
    const data = await assets();
    pack = data.pack;
    if (pack?.pack_id !== "tide_letters" || pack.total_episodes !== 2) throw Error("Wrong tour story");
    engine.loadModel(data.weights,data.meta);
  } catch {
    $("loading").textContent = "演示资料未能加载。请重新打开完整的离线体验文件，或在已安装的扩展中打开体验页。";
    return;
  }
  const bundle = {[pack.pack_id]:pack};
  const key = "pack:"+pack.pack_id;
  const sample = ["这个镜头好美","没有邮票啊","岚舟声音好听","原来是海图"];
  const original = {key,title:pack.title,number:1,total:pack.total_episodes,path:"/bangumi/play/ep1",at:24};
  const mock = new Date(2027,0,6,12);
  const basePlan = {days:[5],time:"20:00",lead:0,notify:false};
  let rows, playing, second;
  function setSchedule(mode) {
    const exceptions = mode === "regular" ? {} : {"2027-01-08":mode === "skip" ? null :
      {day:"2027-01-09",time:"21:30"}};
    const rules = P.plan({...basePlan,exceptions},+mock);
    const show = {key:"ss:8",title:"雨港电台",episodes:[],total:12};
    const list = P.events([show],{[show.key]:rules},mock,10);
    const text = event => event ? P.weekday(event.date)+" "+event.time : "停播";
    const first = list.find(e=>e.originalDay==="2027-01-08");
    $("thisWeek").textContent = text(first);
    $("nextWeek").textContent = text(list.find(e=>e.originalDay==="2027-01-15"));
    $("weekOne").classList.toggle("exception",mode!=="regular");
    $("change").textContent = mode === "regular" ? "原定时间" : mode === "move" ? "仅本周改期" : "本周不提醒";
    for (const id of ["regular","move","skip"]) $(id).setAttribute("aria-pressed",String(id===mode));
  }

  function track(number,at,ended=false) {
    playing = number;
    second = at;
    rows = S.update(rows,{type:"track",key,number,at,ended,path:"/bangumi/play/ep"+number});
  }
  function factText(f) {
    return f.summary.replace(/^第\s*\d+\s*集片段\s*\d+：/u,"").replace(/。；/gu,"。");
  }
  function announce(id,text) {
    if ($(id).textContent !== text) $(id).textContent = text;
  }
  function render() {
    const row = rows[0], gap = S.playbackGap(row,playing);
    const current = S.episode(row,playing);
    const back = gap && S.episode(row,gap.number);
    const episode = gap ? gap.number-1 : playing;
    const ms = gap ? null : second*1000;
    const decisions = engine.filterBatchStandalone(pack.pack_id,episode,
      sample.map((text,i)=>({id:"example"+i,text})),bundle,false,ms).decisions;
    const count = decisions.filter(d=>d.blocked).length;
    $("comments").replaceChildren(...decisions.map((verdict,i) => {
      const item = document.createElement("li");
      item.classList.toggle("masked",verdict.blocked);
      item.textContent = verdict.blocked ? "未解锁的弹幕" : sample[i];
      return item;
    }));
    $("nowPlaying").textContent = "第 "+playing+" 集";
    announce("summary","已隐藏 "+count+" / "+decisions.length+" 条");
    announce("protection",gap ? "跳集保护中" : "按当前进度保护");
    $("time").value = second;
    $("elapsed").textContent = S.clock(second);
    $("time").setAttribute("aria-valuetext",S.clock(second));
    const resume = U.dashboard(rows,{},{},{},{},mock).resume[0]?.episode;
    const position = "第 "+playing+" 集 · "+S.clock(current.at)+" / 1:30";
    $("bookmark").textContent = gap ? "第 1 集还没看完，已暂停解锁后续剧情。" :
      current.done && second < 90 ? "重看中 · "+position :
      current.done && playing === 1 ? "第 1 集已看完"+(resume ? " · 第 2 集停在 "+S.clock(resume.at) : "") :
      current.done ? "两集均已看完" : position;
    const point = S.dossierProgress(pack,{watchList:rows});
    const facts = point ? DossierCore.buildDossierSnapshot(pack,point.episode,point.ms).facts : [];
    $("recap").replaceChildren(...facts.slice(-2).map(f=>{
      const item = document.createElement("p");
      const stamp = document.createElement("small");
      stamp.textContent = "第 "+f.revealed_at_ep+" 集 · "+S.clock(Math.ceil(f.revealed_at_ms/1000));
      item.append(stamp,document.createTextNode(factText(f)));
      return item;
    }));
    if (!facts.length) $("recap").textContent = "还没有解锁的情节。";
    $("return").hidden = !back;
    if (back) $("return").textContent = "回第 1 集 · "+S.clock(back.at);
    $("jump").hidden = playing === 2 || current.done;
    announce("tip",gap ? "回顾只到第 1 集上次的位置。打开第 2 集不会默认前面都看过。" :
      playing === 1 ? (second < 35 ? "接着看到 0:35，留意弹幕和回顾有什么变化。" : current.done ?
        "可以接着看第 2 集，也可以拖回 0:34 重新体验保护。" :
        "新线索已解锁。拖回 0:34，或试着跳到第 2 集。") :
      second < 65 ? "看完第 1 集后，回顾会跟着第 2 集的时间解锁。" :
        "把进度拖回 1:04，看看刚才的弹幕和线索如何再次隐藏。");
    $("advance").textContent = gap ? "补看完第 1 集" :
      playing === 1 ? (second < 35 ? "接着看到 0:35" : current.done ? "接第 2 集" : "看完并接第 2 集") :
      second < 17 ? "接着看到 0:17" : second < 65 ? "接着看到 1:05" :
      second < 90 ? "看完本集" : "重新体验续看";
  }
  function resetPlayer() {
    rows = S.update([],{...original,type:"join"});
    playing = 1;
    second = original.at;
    render();
  }
  $("advance").onclick = () => {
    if (S.playbackGap(rows[0],playing)) {
      const at = second;
      track(1,90,true);
      track(2,at);
    } else if (playing === 1 && second >= 35) {
      track(1,90,true);
      track(2,S.episode(rows[0],2)?.at ?? 0);
    } else if (playing === 1) track(1,35);
    else if (second >= 90) return resetPlayer();
    else if (second >= 65) track(2,90,true);
    else track(2,second<17 ? 17 : 65);
    render();
  };
  $("jump").onclick = () => {
    track(2,S.episode(rows[0],2)?.at ?? 20);
    render();
    $("return").focus({preventScroll:true});
  };
  $("return").onclick = () => {
    track(1,S.episode(rows[0],1).at);
    render();
    $("jump").focus({preventScroll:true});
  };
  $("time").oninput = () => {
    const at = Number($("time").value);
    track(playing,at,at===90);
    render();
  };
  for (const mode of ["regular","move","skip"]) $(mode).onclick = () => setSchedule(mode);
  $("reset").onclick = () => { resetPlayer(); setSchedule("regular"); };
  resetPlayer();
  setSchedule("regular");
  $("loading").hidden = true;
  $("demo").hidden = false;
})();
