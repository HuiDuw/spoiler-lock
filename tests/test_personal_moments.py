"""Viewers without a knowledge pack can still leave progress-locked notes."""

import json
import subprocess

from spoiler_lock.config import PROJECT_ROOT
from test_player_link import open_player
from test_time_budget import load_local_media


def test_shared_cursor_note_visibility_and_compatible_private_backup():
    subprocess.run(["node", "-e", r"""
    const a=require('node:assert/strict'), S=require('./extension/shelf');
    require('./extension/planner');require('./extension/recovery');
    const key='ss:42';
    const ep=(number,at,done=false)=>({number,at,peak:at,done,path:'/bangumi/play/ep'+number});
    const row={key,title:'千里电台',active:true,latest:2,episodes:[ep(1,90,true),ep(2,35)],policy:'',total:0};
    const note={number:2,at:35,text:'桥上落了一把伞'};
    const write={...note,path:row.episodes[1].path,before:null};
    const notes=[note];
    a.deepEqual(S.editMoment(row,{},'',[],write),notes);
    a.deepEqual(S.editMoment(row,{},'',notes,{...write,before:note.text,text:null}),[]);
    const seen=(r,skipped)=>S.visibleAt(S.continuousPoint(r,skipped),note);
    a.equal(seen(row),true);
    a.equal(seen(row,[1]),false);
    a.equal(seen({...row,episodes:[ep(1,90),ep(2,35)]}),false);
    a.equal(seen({...row,episodes:[ep(2,35)]}),false);
    a.equal(seen({...row,priorDone:[1],episodes:[ep(2,35)]}),true);
    a.equal(seen({...row,episodes:[ep(1,90,true),{...ep(2,35,true),at:34}]}),false);
    a.equal(seen({...row,episodes:[ep(1,90,true),ep(2,35,true)]}),true);
    a.equal(seen(row,'malformed'),false);
    a.throws(()=>S.editMoment(row,{},'hold',[],write));
    a.throws(()=>S.editMoment(row,{skipped:[1]},'',[],write));
    a.throws(()=>S.editMoment(row,{},'',notes,write));
    a.throws(()=>S.editMoment(row,{},'',[],{...write,path:'/bangumi/play/ep123'}));
    a.throws(()=>S.editMoment(row,{},'',[],{...write,at:36}));
    a.throws(()=>S.editMoment(row,{},'',[],{...write,text:''}));
    a.throws(()=>S.editMoment(row,{},'',[],{...write,text:'\u0000'}));
    a.throws(()=>S.editMoment(row,{},'',[],{...write,text:'a'.repeat(121)}));
    const many=Array.from({length:S.momentLimit},(_,at)=>({...note,at}));
    a.throws(()=>S.editMoment(row,{},'',many,write),/最多/);
    const input={rows:[row],moments:{[key]:notes},
      plans:{[key]:{start:'2027-01-05',days:[2],time:'20:00',notify:true,lead:10,
        exceptions:{'2027-01-12':null}}}};
    const b=S.backupBundle(input);
    const read=obj=>S.parseBundle(JSON.stringify(obj));
    a.equal(b.format,'spoilerlock-watchlist-v5');
    a.equal(S.backupBundle({...input,moments:{}}).format,S.calendarFormat);
    a.deepEqual(read(b).moments,input.moments);
    a.deepEqual(read(b).plans[key].exceptions,input.plans[key].exceptions);
    a.equal(read(b).rows[0].active,false);
    a.equal(read(b).plans[key].notify,false);
    for (const moments of [{'ss:13':notes},{[key]:[note,note]},{[key]:[{...note,extra:true}]},
          {[key]:[{...note,number:3}]},{[key]:[{...note,at:-1}]},{[key]:[{...note,at:1.5}]},
          {[key]:[{...note,text:null}]},{[key]:[]},null,{},undefined])
      a.throws(()=>read({...b,moments}));
    for(const format of [S.format,S.calendarFormat,S.bundleFormat]) a.throws(()=>read({...b,format}));
    const rescue=WatchRecovery.extract({watchList:[row,null],watchMoments:input.moments},[0]);
    a.deepEqual(rescue.patch.watchMoments,input.moments);
    a.equal(S.stats(row).completed,1);
    """], cwd=PROJECT_ROOT, check=True)


KEY = "ss:4242"


def seed(worker):
    return worker.evaluate("""async () => {
      const ep=(number,at,done=false)=>({number,at,peak:at,done,path:'/bangumi/play/ep'+number});
      const row={key:'ss:4242',title:'海岸来信',active:true,latest:2,total:0,
        episodes:[ep(1,1311,true),ep(2,111)],policy:''};
      await chrome.storage.local.set({watchList:[row],watchNotes:{[row.key]:{score:7,note:'普通短评',updatedAt:100}}});
      return row;
    }""")


def tick(worker, at):
    worker.evaluate("""async at=>{
      const {watchList}=await chrome.storage.local.get('watchList');
      await chrome.storage.local.set({watchList:WatchShelf.update(watchList,{
        type:'track',key:'ss:4242',number:2,path:'/bangumi/play/ep2',at})});
    }""", at)


def test_notes_on_unpacked_works_relock_and_never_follow_playback_ticks(center):
    expect, worker, open_page = center
    row = seed(worker)
    page = open_page("shelf.html#assistant")
    expect(page.locator("#recapView")).to_be_hidden()
    expect(page.locator("#momentCard")).to_be_visible()
    expect(page.locator("#momentReplay")).to_have_attribute("href", "https://www.bilibili.com/bangumi/play/ep2?t=81")
    page.click("#momentAdd")
    content = "本机私人伏笔 <img src=x onerror=alert(1)>"
    page.fill("#momentText", content)
    tick(worker, 134)
    expect(page.locator("#lastPosition")).to_contain_text("2:14")
    expect(page.locator("#momentText")).to_be_focused()
    expect(page.locator("#momentAnchor")).to_contain_text("1:51")
    page.locator("#momentText").press("Control+Enter")
    expect(page.locator("#momentFeed p")).to_have_text(content)
    assert not page.locator("#momentFeed img").count()
    expect(page.locator("#momentFeed a")).to_have_attribute("href", "https://www.bilibili.com/bangumi/play/ep2?t=111")
    expect(page.locator("#momentForm")).to_be_hidden()
    saved = worker.evaluate("chrome.storage.local.get('watchMoments')")["watchMoments"]
    assert saved[KEY] == [{"number": 2, "at": 111, "text": content}]
    page.click("#momentFeed button:first-of-type")
    expect(page.locator("#momentText")).to_have_value(content)
    tick(worker, 110)
    expect(page.locator("#momentSummary")).to_contain_text("已隐藏 1 条")
    assert content not in page.locator("body").text_content()
    assert page.locator("#momentText").input_value() == ""
    assert not page.locator("#momentFeed a").count()
    tick(worker, 111)
    expect(page.locator("#momentFeed p")).to_have_text(content)
    worker.evaluate("chrome.storage.local.set({watchUpdates:{'ss:4242':{confirmed:[1],skipped:[1]}}})")
    expect(page.locator("#momentAdd")).to_be_hidden()
    expect(page.locator("#momentReplay")).to_be_hidden()
    expect(page.locator("#momentFeed")).to_be_empty()
    expect(page.locator("#momentGap")).to_be_visible()
    worker.evaluate("chrome.storage.local.remove('watchUpdates')")
    expect(page.locator("#momentFeed p")).to_have_text(content)
    worker.evaluate("chrome.storage.local.set({watchStatuses:{'ss:4242':'hold'}})")
    expect(page.locator("#momentCard")).to_be_hidden()
    expect(page.locator("#momentFeed")).to_be_empty()
    worker.evaluate("chrome.storage.local.remove('watchStatuses')")
    expect(page.locator("#momentFeed p")).to_have_text(content)
    page.click('.views a[href="#library"]')
    expect(page.locator("#momentFeed")).to_be_empty()
    assert content not in page.locator("body").text_content()
    assert worker.evaluate("chrome.storage.local.get('watchNotes')")["watchNotes"][KEY]["note"] == "普通短评"
    assert row["episodes"][0]["done"]


def test_concurrent_moment_edits_full_export_remove_and_restore(center):
    expect, worker, open_page = center
    seed(worker)
    page = open_page("shelf.html#assistant")
    page.click("#momentAdd")
    page.fill("#momentText", "船票在蓝色口袋里")
    page.click("#saveMoment")
    expect(page.locator("#momentFeed p")).to_have_text("船票在蓝色口袋里")
    other = open_page("shelf.html#assistant")
    other.click("#momentAdd")
    other.fill("#momentText", "草稿不串写")
    page.click("#momentAdd")
    page.fill("#momentText", "修订后的线索")
    page.click("#saveMoment")
    expect(other.locator("#momentFeed")).to_contain_text("修订后的线索")
    other.click("#saveMoment")
    expect(other.locator("#momentMessage")).to_contain_text("其他页面修改")
    expect(other.locator("#momentText")).to_have_value("草稿不串写")
    other.click("#cancelMoment")
    page.click('.views a[href="#library"]')
    page.on("dialog", lambda d: d.accept())
    with page.expect_download() as raw:
        page.click("#export")
    bundle = json.loads(raw.value.path().read_bytes())
    assert bundle["format"] == "spoilerlock-watchlist-v5"
    assert bundle["moments"][KEY][0]["text"] == "修订后的线索"
    with page.expect_download() as journal:
        page.click("#exportMarkdown")
    assert "修订后的线索" not in journal.value.path().read_text(encoding="utf-8")
    page.click("#manage")
    page.click("#remove")
    expect(page.locator("#empty")).to_be_visible()
    expect(other.locator("#momentFeed")).to_be_empty()
    assert not worker.evaluate("chrome.storage.local.get('watchMoments')")["watchMoments"]
    page.set_input_files("#file", raw.value.path())
    expect(page.locator("#restoreItems")).to_contain_text("1 条便签")
    assert "修订后的线索" not in page.locator("#restoreDialog").text_content()
    page.click("#restoreConfirm")
    expect(other.locator("#momentFeed p")).to_have_text("修订后的线索")
    assert not worker.evaluate("chrome.storage.local.get('watchList')")["watchList"][0]["active"]
    other.once("dialog", lambda d: d.accept())
    other.get_by_role("button", name="删除 第 2 集 · 1:51 的便签").click()
    expect(other.locator("#momentFeed")).to_be_empty()
    assert not worker.evaluate("chrome.storage.local.get('watchMoments')")["watchMoments"]


def test_draft_survives_tab_navigation_but_cannot_resurface_after_rollback(center):
    expect, worker, open_page = center
    seed(worker)
    page = open_page("shelf.html#assistant")
    page.click("#momentAdd")
    page.fill("#momentText", "船上有一朵红色的花")
    page.click('.views a[href="#library"]')
    expect(page.locator("#momentText")).to_have_value("")
    assert not worker.evaluate("chrome.storage.local.get('watchMoments')")
    tick(worker, 117)
    page.evaluate("location.hash='#assistant'")
    expect(page.locator("#momentAnchor")).to_contain_text("草稿 · 第 2 集 · 1:51")
    expect(page.locator("#momentText")).to_have_value("船上有一朵红色的花")
    page.click('.views a[href="#library"]')
    expect(page.locator("#momentText")).to_have_value("")
    tick(worker, 105)
    tick(worker, 130)
    page.evaluate("location.hash='#assistant'")
    expect(page.locator("#momentSummary")).to_contain_text("2:10")
    expect(page.locator("#momentForm")).to_be_hidden()
    page.click("#momentAdd")
    expect(page.locator("#momentText")).to_have_value("")
    page.fill("#momentText", "只在此标签页")
    page.reload()
    expect(page.locator("#momentCard")).to_be_visible()
    expect(page.locator("#momentText")).to_have_value("")
    assert not worker.evaluate("chrome.storage.local.get('watchMoments')")


def test_from_player_writes_only_in_extension_and_hides_future_text_from_service(center, loopback_extension):
    expect, worker, open_page = center
    seed(worker)
    worker.evaluate("""async () => {
      const {watchList}=await chrome.storage.local.get('watchList');
      watchList.push({key:'pack:tide_letters',title:'潮汐来信',active:true,total:2,latest:1,policy:'',
        episodes:[{number:1,at:35,peak:35,done:false,path:'/bangumi/play/ep4321'}]});
      await chrome.storage.local.set({watchList,runMode:'local_backend',apiBase:'http://127.0.0.1:8000'});
    }""")
    home = open_page()
    requests = []
    home.context.route("http://127.0.0.1:8000/**", lambda route: (
        requests.append((route.request.url, route.request.post_data or "")),
        route.fulfill(json={"status": "ok", "llm_mode": "mock", "extension_api": 1})
        if route.request.url.endswith("/api/extension/check") else route.fulfill(status=503, body="unavailable"),
    ))
    player = open_player(home.context, title="潮汐来信 第1集")
    expect(player.locator("#sl-write-moment")).to_have_text("写便签 · 0:35 ↗")
    with home.context.expect_page() as new_tab:
        player.click("#sl-write-moment")
    assistant = new_tab.value
    expect(assistant.locator("#momentText")).to_be_focused()
    expect(assistant.locator("#momentAnchor")).to_contain_text("第 1 集 · 0:35")
    assert assistant.url.endswith("/shelf.html#assistant")
    private = "这一段是我的私人备注"
    assistant.fill("#momentText", private)
    assistant.click("#saveMoment")
    expect(assistant.locator("#momentFeed p")).to_have_text(private)
    assert private not in player.locator("body").text_content()
    assert private not in home.locator("body").text_content()
    assistant.once("dialog", lambda d: d.accept())
    assistant.click("#recapService")
    expect(assistant.locator("#replyMode")).to_contain_text("离线")
    assert len(requests) == 2 and requests[0][0].endswith("/api/extension/check") and requests[0][1] == "{}"
    assert requests[1][0].endswith("/api/recap")
    assert private not in json.dumps(json.loads(requests[1][1]), ensure_ascii=False)
    assert not worker.evaluate("chrome.storage.sync.get(null)")
    worker.evaluate("""async () => {
      const {watchList}=await chrome.storage.local.get('watchList');
      watchList[1].episodes[0].at=34;
      await chrome.storage.local.set({watchList});
    }""")
    expect(assistant.locator("#momentFeed")).to_be_empty()
    assert private not in assistant.locator("body").text_content()
    assert "没有邮票" not in assistant.locator("#recapFacts").inner_text()
    # Requests from the page cannot open another show's private note by guessing a key.
    result = worker.evaluate("""openMoment({tab:{id:3},frameId:0,url:'https://www.bilibili.com/bangumi/play/ep4321'},
      {key:'ss:4242',number:2,path:'/bangumi/play/ep2',at:111})""")
    assert not result["ok"]


def test_writing_during_playback_pauses_on_the_actual_scene(center):
    expect, worker, open_page = center
    worker.evaluate("""chrome.storage.local.set({watchList:[{
      key:'pack:tide_letters',title:'潮汐来信',active:true,total:2,latest:1,policy:'',
      episodes:[{number:1,at:25,peak:25,done:false,path:'/bangumi/play/ep4321'}]}]})""")
    home = open_page()
    player = open_player(home.context, title="潮汐来信 第1集")
    load_local_media(player, 37)
    player.bring_to_front()
    player.evaluate("document.querySelector('video').play()")
    expect(player.locator("#sl-write-moment")).to_have_text("暂停并写便签 ↗")
    with home.context.expect_page() as opened:
        player.click("#sl-write-moment")
    page = opened.value
    expect(page.locator("#momentText")).to_be_focused()
    paused, at = player.evaluate("() => {const v=document.querySelector('video');return [v.paused,Math.floor(v.currentTime)]}")
    assert paused and at >= 37
    position = worker.evaluate("chrome.storage.local.get('watchList')")["watchList"][0]["episodes"][0]
    assert position["at"] == at
    expect(page.locator("#momentAnchor")).to_contain_text(f"{at // 60}:{at % 60:02}")
    assert not worker.evaluate("chrome.storage.local.get('watchMoments')")
    page.click("#cancelMoment")
    assert player.evaluate("document.querySelector('video').paused")
