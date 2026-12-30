"""Offline troubleshooting must not collect the episode or change playback."""

import json

from test_player_link import open_player


def seed(worker):
    worker.evaluate("""async () => {
        const key='pack:tide_letters';
        const row={key,title:'私有测试番名',total:2,active:true,policy:'',latest:2,
          episodes:[{number:2,at:62,peak:65,done:false,path:'/bangumi/play/ep4321'}]};
        await chrome.storage.local.set({watchList:[row],watchNotes:{[key]:{note:'私人笔记不能公开',updatedAt:111}},
          watchMoments:{[key]:[{number:2,at:50,text:'私人便签也不能公开'}]},
          customKeywords:{global:['私人词表'],works:{}},apiBase:'http://127.0.0.1:58888',runMode:'local_backend'});
    }""")


def test_player_can_ask_for_help_and_refresh_does_not_query_other_tabs(center):
    expect, worker, open_page = center
    seed(worker)
    home = open_page()
    ctx = home.context
    player = open_player(ctx, title="潮汐来信 第2集")
    expect(player.locator("#sl-gap-edit")).to_be_visible()
    with ctx.expect_page() as new:
        player.click("#sl-check")
    help_page = new.value
    expect(help_page.locator("#check-record")).to_contain_text("已有本集记录")
    expect(help_page.locator("#check-shield")).to_contain_text("跳集保护中")
    expect(help_page.locator("#check-next")).to_contain_text("先核对前集")
    expect(help_page.locator("#check-local")).to_contain_text("缺少本机访问权限")
    expect(help_page.locator("#check-list")).to_contain_text("分集记录可读")
    expect(help_page.locator("#check-engine")).to_contain_text("模型已加载并完成试算")
    assert help_page.url.endswith("/support.html")
    assert not home.evaluate("chrome.runtime.sendMessage({type:'LOCAL_CHECKS'})")["ok"]
    assert not home.evaluate("chrome.runtime.sendMessage({type:'REPAIR_SCHEDULES'})")["ok"]
    raw = help_page.evaluate("chrome.runtime.sendMessage({type:'LOCAL_CHECKS'})")
    video = help_page.evaluate("""async () => {
      const t=await chrome.tabs.getCurrent();
      return chrome.tabs.sendMessage(t.openerTabId,{type:'CHECK_PLAYBACK'},{frameId:0})
    }""")
    assert video == {"record": "saved", "shield": "gap", "next": "gap", "segments": "waiting"}
    assert set(raw["checks"]) == {"list", "space", "calendar", "refresh", "engine", "local"}
    help_page.click("#sharing summary")
    text = help_page.input_value("#report")
    assert "跳集保护中" in text and "SpoilerLock" in text
    help_page.evaluate("""Object.defineProperty(navigator,'clipboard',{value:{
        writeText:async data=>{window.copied=data;}}})""")
    help_page.click("#copyReport")
    expect(help_page.locator("#copyStatus")).to_contain_text("已复制")
    assert help_page.evaluate("window.copied") == text
    issue = help_page.locator("#sharing a").get_attribute("href")
    assert issue == "https://github.com/HuiDuw/spoiler-lock/issues/new?template=usage.md"
    all_text = text + help_page.locator("body").text_content() + issue + json.dumps([video, raw], ensure_ascii=False)
    for value in ["潮汐来信", "私有测试", "私人", "ep4321", "tide_letters", "58888", "1:02", "127.0.0.1",
                  "bilibili.com", worker.evaluate("chrome.runtime.id")]:
        assert value not in all_text
    worker.evaluate("""async()=>{
      const {watchList}=await chrome.storage.local.get('watchList');
      watchList[0].active=false;
      await chrome.storage.local.set({watchList,enabled:false,runMode:"standalone"});
    }""")
    expect(player.locator("#sl-follow")).to_contain_text("记录已暂停")
    other = open_player(ctx, path="/bangumi/play/ep99", title="魔法少女小圆 第5集")
    help_page.bring_to_front()
    help_page.click("#again")
    expect(help_page.locator("#check-record")).to_contain_text("记录已暂停")
    expect(help_page.locator("#check-shield")).to_contain_text("护盾已关闭")
    player.close()
    help_page.click("#again")
    expect(help_page.locator("#check-record")).to_contain_text("未连接播放页")
    assert not help_page.locator("#check-next").count()
    assert "跳集保护中" not in help_page.input_value("#report")
    assert not other.is_closed()


def test_direct_help_is_read_only_without_any_network_or_new_grants(center):
    expect, worker, open_page = center
    seed(worker)
    worker.evaluate("""async () => {
      const {watchList}=await chrome.storage.local.get('watchList');
      await chrome.storage.local.set({watchList:[...watchList,null]});
      self.calls=[];
      const fetch0=self.fetch;
      self.fetch=(url,...args)=>{
        if(String(url).startsWith('http'))self.calls.push(url);
        return fetch0(url,...args);
      };
    }""")
    before = worker.evaluate("chrome.storage.local.get(null)")
    permissions = worker.evaluate("chrome.permissions.getAll()")
    home = open_page("start.html")
    calls = []
    home.context.on("request", lambda req: calls.append(req.url) if req.url.startswith("http") else None)
    home.context.set_offline(True)
    home.click('a[href="support.html"]')
    expect(home.locator("#summary")).to_contain_text("片单暂时只读")
    expect(home.locator("#resolve")).to_have_attribute("href", "shelf.html#library")
    expect(home.locator("#repair")).to_be_hidden()
    assert not worker.evaluate("self.calls")
    home.click("#sharing summary")
    home.evaluate("""Object.defineProperty(navigator,'clipboard',{value:{
      writeText:async()=>{throw Error('private error message')}}})""")
    home.click("#copyReport")
    expect(home.locator("#copyStatus")).to_contain_text("已选中")
    assert "private error" not in home.locator("body").inner_text()
    for width in (320, 360, 390, 540, 740, 751, 800, 960, 1280):
        home.set_viewport_size({"width": width, "height": 750})
        assert home.evaluate("document.documentElement.scrollWidth<=innerWidth")
    assert not calls
    assert worker.evaluate("chrome.storage.local.get(null)") == before
    assert worker.evaluate("chrome.permissions.getAll()") == permissions
    home.click("#resolve")
    expect(home.locator("#recovery")).to_be_visible()


def test_support_repairs_only_scheduled_opt_ins_without_touching_records(center):
    expect, worker, open_page = center
    seed(worker)
    worker.evaluate("""async () => {
      const key='pack:tide_letters', now=Date.now(), t=new Date(now+86400000);
      const plan=WatchPlanner.plan({days:[t.getDay()],time:'20:00',lead:10,notify:true},now);
      const original=chrome.permissions.contains;
      chrome.permissions.contains=async p=>p.permissions?.includes('notifications') ||
        p.origins?.includes('https://api.bgm.tv/*') || original(p);
      self.requested=false;
      chrome.permissions.request=async()=>{self.requested=true;return false};
      await chrome.storage.local.set({runMode:'standalone',watchPlans:{[key]:plan},
        watchSources:{[key]:{id:122,title:'个人番名'}},watchUpdates:{[key]:{auto:true,next:now+7200000}}});
      await chrome.alarms.clear('watch-calendar');
      await chrome.alarms.clear('watch-subjects');
    }""")
    before = worker.evaluate("chrome.storage.local.get(null)")
    support = open_page("support.html")
    expect(support.locator("#check-calendar")).to_contain_text("定时任务缺失")
    expect(support.locator("#check-refresh")).to_contain_text("定时任务缺失")
    assert not worker.evaluate("chrome.alarms.getAll()")
    support.click("#repair")
    expect(support.locator("#check-calendar")).to_contain_text("提醒已安排")
    expect(support.locator("#check-refresh")).to_contain_text("已安排下次刷新")
    expect(support.locator("#repairBox")).to_be_hidden()
    alarms = worker.evaluate("chrome.alarms.getAll()")
    assert {a["name"] for a in alarms} == {"watch-calendar", "watch-subjects"}
    assert not worker.evaluate("self.requested")
    assert worker.evaluate("chrome.storage.local.get(null)") == before
    support.click("#again")
    expect(support.locator("#again")).to_be_enabled()
    assert worker.evaluate("chrome.alarms.getAll()") == alarms


def test_only_fixed_report_labels_can_be_rendered_on_read_failure(center):
    expect, _, open_page = center
    support = open_page("support.html")
    expect(support.locator("#again")).to_be_enabled()
    support.evaluate("""()=>{
      chrome.runtime.sendMessage=async()=>({ok:true,checks:{list:'<script>private info</script>',
        local:'__proto__',space:{value:'private info'},engine:'constructor',calendar:'ready'}});
      chrome.tabs.getCurrent=async()=>({openerTabId:1});
      chrome.tabs.sendMessage=async()=>({record:'<img src=bad>',next:'private info',url:'secret'});
    }""")
    support.click("#again")
    expect(support.locator("#check-list")).to_contain_text("暂时无法检查")
    expect(support.locator("#check-record")).to_contain_text("暂时无法检查")
    output = support.locator("body").text_content() + support.input_value("#report")
    assert "private info" not in output and "secret" not in output and "__proto__" not in output
    assert not support.locator("#checks img").count()
    support.evaluate("() => {chrome.runtime.sendMessage=async()=>{throw Error('private failure')}}")
    support.click("#again")
    expect(support.locator("#check-calendar")).to_contain_text("暂时无法检查")
    assert "private failure" not in support.input_value("#report")


def test_unresponsive_player_never_hides_device_checks_or_replaces_a_retry(center):
    expect, worker, open_page = center
    page = open_page("support.html")
    expect(page.locator("#check-engine")).to_contain_text("模型已加载并完成试算")
    page.clock.install()
    page.evaluate("""() => {
      chrome.tabs.getCurrent=async()=>({openerTabId:9});
      chrome.tabs.sendMessage=()=>new Promise(resolve=>{ window.oldResponse = resolve; });
    }""")
    page.click("#again")
    page.wait_for_function("typeof window.oldResponse === 'function'")
    page.clock.fast_forward(3200)
    expect(page.locator("#check-record")).to_contain_text("原页面未响应")
    expect(page.locator("#again")).to_be_enabled()
    expect(page.locator("#check-engine")).to_contain_text("模型已加载并完成试算")
    assert not page.locator("#check-shield").count()

    page.evaluate("() => {chrome.tabs.sendMessage=async()=>({record:'detached'})}")
    worker.evaluate("() => {standaloneEngine.predict=()=>({label:'SAFE',confidence:NaN})}")
    page.click("#again")
    expect(page.locator("#check-record")).to_contain_text("未连接播放页")
    expect(page.locator("#check-engine")).to_contain_text("离线检测未完成")
    page.evaluate("window.oldResponse({record:'tracking'})")
    assert "正在记录" not in page.input_value("#report")

    page.evaluate("() => {chrome.runtime.sendMessage=()=>new Promise(()=>{})}")
    page.click("#again")
    page.clock.fast_forward(6200)
    expect(page.locator("#check-list")).to_contain_text("暂时无法检查")
    expect(page.locator("#again")).to_be_enabled()
