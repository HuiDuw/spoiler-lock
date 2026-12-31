"use strict";
(() => {
  const $ = id => document.getElementById(id);
  const library = ["核对片单","shelf.html#library"], calendar = ["查看日历","shelf.html#calendar"];
  const updates = ["核对更新","shelf.html#updates"], queue = ["今日追番","shelf.html#queue"];
  const warning = (label,tip,link) => ({kind:"warn",label,tip,link});
  const info = (label,tip,link) => ({kind:"info",label,tip,link});
  const ready = (label,tip) => ({kind:"ready",label,tip});
  const unknown = warning("暂时无法检查","请重试。若刚更新扩展，请先刷新已打开的播放页。");
  // Both the screen and the copyable report use these finite dictionaries.
  // Never interpolate returned strings or include data from the web page.
  const choices = {
    record:["进度记录",{
      detached:info("未连接播放页","在 B 站正片页打开扩展弹窗，点击「自检」。也可在护盾里点「追番自检」。"),
      timeout:warning("原页面未响应","请确认原播放页仍在运行。可以切回原页，等待加载后重新检查。"),
      starting:info("正在启动","等待播放页加载完成，再重新检查。"),
      blocked:warning("片单只读","请先备份并核对无法读取的片单。",library),
      switching:warning("切集中","页面地址已变，播放器仍显示上集信息。等切集完成，或刷新播放页。"),
      video:warning("未找到播放器","先回原页加载正片。登录提示、预告或尚未加载的视频可能没有可用播放器。"),
      unrecognized:warning("作品或集号不明确","打开独立正片或分 P，核对页面标题和选中集号。未识别时不会猜测或改写进度。"),
      join:info("还未追番","在原页点护盾「加入追番」。已有记录时，先看是否可「接到已有追番」或「关联待看并追番」。待看不会自动记录。"),
      paused:info("记录已暂停","在「我的追番」中点管理，恢复追番并开启自动记录。关闭弹幕护盾不会暂停记录。",library),
      failed:warning("上次保存失败","先检查下方存储空间和片单。不要清空浏览器数据，处理后可回到原页点「记录到这里」。",library),
      conflict:warning("其他页面更新了进度","已保留较新的记录。若要改用当前画面，请在原页主动点「记录到这里」。"),
      preserved:info("已保留上次位置","播放器从较早位置启动。点「跳回」继续，或点「记录到这里」改用当前画面。"),
      waiting:info("等待本集开始","播放正片后再检查，或在护盾中点「记录到这里」。只拖动暂停画面不会保存。"),
      tracking:ready("正在记录","正常播放时约每 15 秒保存一次，暂停时也会尝试保存。"),
      saved:ready("已有本集记录","从弹窗或片单继续观看。只拖动暂停画面不会自动更新进度。")
    }],
    shield:["剧情保护",{
      off:info("护盾已关闭","需要过滤时，请在扩展弹窗开启护盾并刷新播放页。追番记录可单独工作。"),
      gap:info("跳集保护中","前面仍有未完、缺失或跳过的集数。请先补看，或在片单中补记已在别处看完的前集。",library),
      manual:info("手动范围","这页按手动确认的范围防护。若有疑问，在护盾中恢复自动判断。"),
      generic:info("通用保护","未使用作品专属资料，主要识别剧透表达。可核对是否已安装对应版本。",["知识包中心","hub.html"]),
      uncertain:warning("等待确认集号","请先核对选集与页面标题，再确认已看集数。"),
      pack:ready("已匹配知识包","按本次进度保护。资料覆盖和时间标注会影响效果。")
    }],
    segments:["弹幕处理",{
      off:info("未开启","弹幕处理随护盾关闭。"),
      waiting:info("尚未收到分段","打开 B 站弹幕并播放正片。若弹幕在扩展启动前已加载，请刷新原页。"),
      partial:warning("存在未完成检测","有分段超时或引擎异常。严格模式会隐藏未完成检测的弹幕，可在弹窗重检引擎。"),
      seen:ready("收到分段","护盾已收到弹幕。处理统计也可能包括预加载的分段。")
    }],
    next:["下一集直达",{
      unsupported:info("此地址不适用","只从 B 站番剧独立分集页获取下一集链接。普通视频和整季页面不会生成。"),
      inactive:info("尚未记录","加入追番并开启记录后，扩展才会保存已识别的下一集链接。"),
      gap:info("先核对前集","为避免跳过未看内容，请先核对进度。",queue),
      last:info("已到登记末集","如果这部作品仍在更新，请检查总集数。",library),
      available:ready("看到了选集链接","保存进度时会核对链接。看完本集且没有更早的缺集时，才会建议打开下一集。"),
      absent:info("未找到可靠链接","等同一组选集加载完成。没有明确的下一集链接时，请回原页自行选集。")
    }],
    list:["本机片单",{
      damaged:warning("片单暂时只读","先保存原始副本，按提示核对可保留的记录。不要卸载或清空数据。",library),
      metadata:warning("附加资料异常","先导出私人备份并检查片单。此处不改动原记录。",library),
      ready:ready("分集记录可读"),
      empty:info("还没有作品","到新番发现选一部待看，或从播放页直接加入。",["逛逛新番","shelf.html#season"])
    }],
    space:["扩展存储",{
      high:warning("已用九成以上","先导出私人备份。确认保存后，再整理不需要的本机记录或可选包。",library),
      ready:ready("已用不足九成")
    }],
    calendar:["排期提醒",{
      off:info("尚未开启","排期不会自动开启通知。请为需要提醒的作品勾选「桌面提醒」。",calendar),
      inactive:info("暂时没有活动排期","搁置、弃番和已看完的作品不发送排期提醒。",calendar),
      permission:warning("缺少通知权限","在日历重新勾选桌面提醒，保存时允许通知。",calendar),
      denied:warning("浏览器禁止通知","请检查浏览器与系统的通知设置，再重新检查。"),
      failed:warning("上次通知失败","核对通知权限和系统设置。浏览器休眠或关闭也可能影响提醒。",calendar),
      blocked:info("等待核对片单","片单恢复后再检查排期。"),
      ended:info("未找到未来排期","请核对计划的起止日期以及本次是否停播。",calendar),
      due:info("已到提醒时间","等待后台处理。若没有收到通知，请核对系统勿扰设置并稍后重检。"),
      missing:warning("定时任务缺失","可点下方「重排缺失的任务」，恢复已开启的提醒。"),
      ready:ready("提醒已安排")
    }],
    refresh:["资料自动刷新",{
      off:info("当前无需刷新","只有已关联资料并开启自动刷新的活动作品才会定期查询。",updates),
      blocked:info("等待核对片单"),
      permission:warning("缺少资料访问权限","在更新页重新开启对应作品的自动刷新。",updates),
      notice:warning("改期通知未就绪","核对浏览器通知设置，再开启改期通知。",updates),
      retry:warning("上次刷新未完成","可以等待下次尝试，或前往更新页查看具体原因。",updates),
      missing:warning("定时任务缺失","可点下方「重排缺失的任务」。自检不会主动请求新资料。"),
      ready:ready("已安排下次刷新")
    }],
    engine:["离线引擎",{
      ready:ready("模型已加载并完成试算"),
      failed:warning("离线检测未完成","重新加载扩展，刷新已打开的播放页。请使用同一个安装包中的全部文件。")
    }],
    local:["可选 Python 服务",{
      off:info("使用浏览器离线模式"),
      invalid:warning("本机地址无效","请在弹窗的引擎设置中核对本机地址。"),
      permission:warning("缺少本机访问权限","在引擎设置中重新保存并授权，或切回浏览器离线。"),
      allowed:info("有本机访问权限","自检不连接服务。要验证配对，请在扩展弹窗点「重检」。")
    }]
  };
  const fields = Object.keys(choices);
  const status = (key,code) => typeof code === "string" && Object.hasOwn(choices[key][1],code) ?
    choices[key][1][code] : unknown;
  function make(tag,text) {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    return node;
  }
  function row(key,value) {
    const line = make("div"), heading = make("div"), badge = make("span",value.label);
    line.className = "check";
    line.id = "check-"+key;
    heading.className = "row";
    badge.className = "state";
    badge.dataset.kind = value.kind;
    heading.append(make("b",choices[key][0]),badge);
    line.append(heading);
    if (value.tip) line.append(make("p",value.tip));
    if (value.link) {
      const link = make("a",value.link[0]+" →");
      link.href = value.link[1];
      line.append(link);
    }
    return line;
  }
  async function player() {
    try {
      const tab = await chrome.tabs.getCurrent();
      if (tab?.openerTabId >= 0) {
        const reply = await chrome.tabs.sendMessage(tab.openerTabId,{type:"CHECK_PLAYBACK"},{frameId:0});
        if (reply?.record) return reply;
      }
    } catch { /* No content script, closed source, or extension reloaded. */ }
    return {record:"detached"};
  }
  // A discarded or hung opener must not block the independent device checks.
  async function bounded(job,ms,fallback) {
    let timer;
    try {
      const deadline = new Promise(resolve=>{ timer = setTimeout(()=>resolve(fallback),ms); });
      return await Promise.race([job,deadline]);
    } catch { return fallback; }
    finally { clearTimeout(timer); }
  }
  function draw(playback,device,repair) {
    $("player").replaceChildren();
    $("device").replaceChildren();
    const values = new Map();
    const version = chrome.runtime.getManifest().version;
    const lines = ["SpoilerLock "+version+" · 本机自检 v1"];
    for (const key of fields) {
      const video = ["record","shield","segments","next"].includes(key);
      if (video && key !== "record" && ["detached","starting","timeout"].includes(playback.record)) continue;
      const value = status(key,(video ? playback : device)?.[key]);
      values.set(key,value);
      $(video ? "player" : "device").append(row(key,value));
      lines.push(choices[key][0]+"　"+value.label);
    }
    const first = ["list","space","record","engine","local","calendar","refresh","shield","segments"]
      .find(key=>values.get(key)?.kind === "warn");
    let item = values.get(first || "record");
    const missing = device?.calendar === "missing" || device?.refresh === "missing";
    if (!first && item.kind === "ready") {
      item = playback.shield === "gap" ? values.get("shield") :
        info("本集进度可用","可从「今日追番」查看续看和待补集数。若护盾未生效，请核对下方的剧情保护和弹幕处理。",queue);
    }
    if (repair && !missing && device && !first) {
      item = info("定时任务已重新核对","请在下方确认提醒和自动刷新的当前状态。自检没有发送测试通知或查询新资料。");
    }
    $("priority").textContent = first ? "优先查看" : "检查摘要";
    $("highlight").dataset.warn = String(!!first);
    $("summary").textContent = (first ? choices[first][0]+" · " : "")+item.label;
    $("tip").textContent = item.tip || "本次检查已完成。";
    $("resolve").hidden = !item.link;
    if (item.link) {
      $("resolve").textContent = item.link[0]+" →";
      $("resolve").href = item.link[1];
    } else $("resolve").removeAttribute("href");
    $("repairBox").hidden = !missing;
    $("report").value = lines.join("\n");
    $("checks").hidden = $("sharing").hidden = false;
  }
  let busy = false;
  async function run(repair=false) {
    if (busy) return;
    busy = true;
    $("again").disabled = $("repair").disabled = $("copyReport").disabled = true;
    $("copyStatus").textContent = "";
    $("resolve").hidden = true;
    $("tip").textContent = "";
    $("summary").textContent = "正在核对本机状态…";
    try {
      const type = repair ? "REPAIR_SCHEDULES" : "LOCAL_CHECKS";
      const [playback,reply] = await Promise.all([
        bounded(player(),3000,{record:"timeout"}),
        bounded(chrome.runtime.sendMessage({type}),6000,null)
      ]);
      draw(playback,reply?.ok ? reply.checks : null,repair);
    } catch {
      $("checks").hidden = $("sharing").hidden = $("resolve").hidden = true;
      $("report").value = "";
      $("summary").textContent = "自检暂不可用";
      $("tip").textContent = "请重新加载扩展并打开自检页。";
    } finally {
      busy = false;
      $("again").disabled = $("repair").disabled = $("copyReport").disabled = false;
    }
  }
  $("again").onclick = () => run();
  $("repair").onclick = () => run(true);
  $("copyReport").onclick = async () => {
    if (busy || !$("report").value) return;
    try {
      await navigator.clipboard.writeText($("report").value);
      $("copyStatus").textContent = "已复制到剪贴板";
    } catch {
      $("report").select();
      $("copyStatus").textContent = "已选中，请按 Ctrl / ⌘ + C 复制";
    }
  };
  run();
})();
