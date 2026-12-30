"""Malformed local watch data must never turn into an empty list on a save."""

import json
import subprocess

from spoiler_lock.config import PROJECT_ROOT
from test_gap_guard import MARKUP, segment
from test_player_link import open_player


def test_recovery_revalidates_rows_and_disables_automation():
    subprocess.run(["node", "-e", r"""
    const a=require('node:assert/strict');
    const S=require('./extension/shelf');
    require('./extension/planner');require('./extension/catalog');require('./extension/recovery');
    const R=WatchRecovery;
    const row=S.update([],{type:'join',key:'ss:1',number:2,path:'/bangumi/play/ep2',title:'首映',at:80,total:9})[0];
    row.priorDone=[1];
    const bad={...row,key:'ss:23',episodes:[{...row.episodes[0],path:'//example.test'}]};
    const data={watchList:[bad,row,null,{...row},{...bad,key:'ss:33'}],
      watchUpdates:{'ss:1':{auto:true,confirmed:[1,2],nextLink:{number:3,path:'/bangumi/play/ep3'}}},
      watchNotes:{'ss:1':{score:49}},customKeywords:{global:['保留'],works:{'ss:1':[345]}},
      corrections:{secret:true},trial:{},watchMeter:'token'};
    const snap=JSON.stringify(data);
    const report=R.inspect(data.watchList);
    a.equal(report.candidates.length,2);
    a.ok(report.candidates.every(r=>r.duplicate));
    a.equal(report.unreadable,3);
    a.equal(R.inspect([row]),null);
    a.equal(R.inspect([]),null);
    a.equal(R.inspect(null).wrongType,true);
    const text=R.copy(data);
    a.ok(!/corrections|secret|watchMeter|trial|nextLink/.test(text));
    for(const indices of [[0],[1,3],[1,1],[1,4],[2],['1'],[-1],[],null,{},[9]])
        a.throws(()=>R.extract(data,indices));
    const {patch,skipped,text:portable}=R.extract(data,[1]);
    a.equal(skipped,2);
    a.deepEqual(patch.watchList,[{...row,active:false}]);
    a.deepEqual(patch.watchUpdates,{'ss:1':{confirmed:[1,2]}});
    a.deepEqual(S.parseBundle(portable).keywords,{global:['保留'],works:{}});
    a.ok(!Object.hasOwn(patch,'customKeywords'));
    a.deepEqual(patch.watchNotes,{});
    a.deepEqual(R.extract({watchList:'broken'},[]).patch.watchList,[]);
    a.throws(()=>R.extract({watchList:[row]},[0]));
    const many=Array.from({length:101},(_,i)=>({...row,key:'ss:'+(i+1)}));
    a.equal(R.inspect(many).candidates.length,101);
    a.throws(()=>R.extract({watchList:many},many.map((_,i)=>i)));
    a.equal(JSON.stringify(data),snap);
    """], cwd=PROJECT_ROOT, check=True)


def corrupt(worker):
    return worker.evaluate("""async () => {
      const key='ss:12', normal={key,title:'夜航',active:true,total:12,latest:2,priorDone:[1],policy:'',
        episodes:[{number:2,done:false,at:29,peak:38,path:'/bangumi/play/ep2102'}]};
      const other={key:'bgm:9',title:'明日列车',active:false,episodes:[],policy:'',latest:0,total:12};
      const state={watchList:[normal,null,other,{...normal,episodes:[{...normal.episodes[0],at:36}]}],
        watchPlans:{[key]:WatchPlanner.plan({time:'21:00',days:[1],notify:false,lead:10},Date.now())},
        watchNotes:{[key]:{note:'私人记录',score:9,updatedAt:Date.now()}},
        watchUpdates:{[key]:{confirmed:[1,2],nextLink:{path:'/bangumi/play/ep44'}}},
        customKeywords:{global:['例词'],works:{[key]:['仅本作']}},
        seasonPreferences:{genres:['奇幻']},feedback:['保持不变']};
      await chrome.storage.local.set(state);
      return state;
    }""")


def test_recovery_export_verify_and_reject_stale_changes(center):
    expect, worker, open_page = center
    before = corrupt(worker)
    home, second = open_page(), open_page("shelf.html#calendar")
    pop = open_page("popup.html")
    expect(pop.locator("#lastShow")).to_be_hidden()
    expect(pop.locator("#reviewList")).to_be_visible()
    for page in [home, second]:
        expect(page.locator("#watchCenter")).to_be_hidden()
        expect(page.locator("#rescueList label")).to_have_count(3)
        expect(page.locator("#rescueCount")).to_have_text("已选 1 部")
    for width in [320, 600, 1280]:
        home.set_viewport_size({"width": width, "height": 820})
        assert home.evaluate("document.documentElement.scrollWidth <= innerWidth")
    # A restore message sent behind the disabled UI must fail too.
    result = home.evaluate("""chrome.runtime.sendMessage({type:'WATCH_LIST',
        payload:{type:'remove',key:'ss:12'}})""")
    assert not result["ok"] and "暂停写入" in result["error"]
    home.check('#rescueList input[value="0"]')
    home.check('#rescueList input[value="3"]')
    expect(home.locator('#rescueList input[value="0"]')).not_to_be_checked()
    expect(home.locator("#rescueCount")).to_have_text("已选 2 部")
    home.once("dialog", lambda d: d.accept())
    with home.expect_download() as portable:
        home.click("#saveSelected")
    bundle = json.loads(portable.value.path().read_text(encoding="utf-8"))
    assert len(bundle["rows"]) == 2
    assert bundle["rows"][1]["episodes"][0]["at"] == 36
    assert bundle["notes"]["ss:12"]["score"] == 9
    with home.expect_download() as raw:
        home.click("#saveOriginal")
    data = json.loads(raw.value.path().read_text(encoding="utf-8"))["state"]
    assert data["watchList"] == before["watchList"]
    assert "nextLink" not in data["watchUpdates"]["ss:12"]
    assert "feedback" not in data and "seasonPreferences" not in data
    home.set_input_files("#rescueFile", portable.value.path())
    expect(home.locator("#rescueMessage")).to_contain_text("副本与当前记录不一致")
    # A verified copy alone is not consent.
    home.once("dialog", lambda d: d.dismiss())
    home.set_input_files("#rescueFile", raw.value.path())
    expect(home.locator("#verifyOriginal")).to_be_enabled()
    assert worker.evaluate("chrome.storage.local.get('watchList')")["watchList"] == before["watchList"]
    # Another tab writes some keywords after previewing. This must invalidate the fingerprint.
    token = second.evaluate("""async () => WatchRecovery.fingerprint(WatchRecovery.copy(
      await chrome.storage.local.get(WatchRecovery.names)))""")
    worker.evaluate("chrome.storage.local.set({customKeywords:{global:['后写入'],works:{'ss:213':['其他作品']}}})")
    result = second.evaluate("""before=>chrome.runtime.sendMessage({type:'WATCH_LIST',
        payload:{type:'recover',indices:[0,2],before}})""", token)
    assert not result["ok"] and "已变化" in result["error"]
    home.set_input_files("#rescueFile", raw.value.path())
    expect(home.locator("#rescueMessage")).to_contain_text("副本与当前记录不一致")
    with home.expect_download() as latest:
        home.click("#saveOriginal")
    home.once("dialog", lambda d: d.accept())
    home.set_input_files("#rescueFile", latest.value.path())
    expect(home.locator("#recovery")).to_be_hidden()
    expect(second.locator("#recovery")).to_be_hidden()
    expect(second.locator("#calendarView")).to_be_visible()
    expect(pop.locator("#reviewList")).to_be_hidden()
    expect(pop.locator("#shelfCount")).to_contain_text("2 部")
    expect(home.locator("#cards")).to_contain_text("夜航")
    expect(home.locator("#cards")).to_contain_text("私人记录")
    saved = worker.evaluate("chrome.storage.local.get(null)")
    assert saved["watchList"] == [before["watchList"][2], {**before["watchList"][3], "active": False}]
    assert saved["watchPlans"]["ss:12"]["time"] == "21:00"
    assert saved["customKeywords"]["global"] == ["后写入"]
    assert saved["customKeywords"]["works"] == {"ss:213": ["其他作品"]}
    assert saved["watchNotes"] == before["watchNotes"]
    assert saved["seasonPreferences"] == before["seasonPreferences"]
    assert saved["feedback"] == before["feedback"]


def test_unreadable_storage_keeps_player_locked_until_user_recovers(center):
    expect, worker, open_page = center
    home = open_page()
    pop = open_page("popup.html")
    player = open_player(home.context, extra=MARKUP)
    expect(player.locator("#sl-episode")).to_have_value("4")
    for bad in [{"wrong": ["data"]}, None]:
        worker.evaluate("v=>chrome.storage.local.set({watchList:v})", bad)
        expect(home.locator("#recovery")).to_be_visible()
        expect(home.locator("#rescueSummary")).to_contain_text("无法识别片单结构")
        expect(pop.locator("#reviewList")).to_be_visible()
        expect(player.locator("#sl-episode")).to_have_value("0")
        expect(player.locator("#sl-follow")).to_be_disabled()
        expect(player.locator("#sl-progress-note")).to_contain_text("暂停记录")
        expect(player.locator("#ep1")).to_have_attribute("data-sl-shield", "hidden")
        assert segment(player) == ["哈哈哈"]
        result = worker.evaluate("""saveWatchList({tab:{id:1},url:'https://www.bilibili.com/bangumi/play/ep4321'},
          {type:'join',key:'ss:1',title:'新片',path:'/bangumi/play/ep4321',number:1,total:10,at:43})""")
        assert not result["ok"]
        assert worker.evaluate("chrome.storage.local.get('watchList')")["watchList"] == bad
    with home.expect_download() as raw:
        home.click("#saveOriginal")
    home.once("dialog", lambda d: d.accept())
    home.set_input_files("#rescueFile", raw.value.path())
    expect(home.locator("#empty")).to_be_visible()
    expect(pop.locator("#pickFirst")).to_be_visible()
    expect(player.locator("#sl-episode")).to_have_value("4")
    expect(player.locator("#sl-follow")).to_be_enabled()
    assert worker.evaluate("chrome.storage.local.get('watchList')")["watchList"] == []
