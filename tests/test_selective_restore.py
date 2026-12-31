"""Offline, selective recovery from a private backup, including same-key conflicts."""

import json
import subprocess

from spoiler_lock.config import PROJECT_ROOT


def test_only_verified_missing_episodes_are_eligible():
    script = r"""
    const assert = require("node:assert/strict");
    const S = require("./extension/shelf"), R = require("./extension/restore");
    require("./extension/planner"); require("./extension/catalog");
    const ep = (n,id=n)=>({number:n,at:30,peak:35,done:true,path:"/bangumi/play/ep"+id});
    const row = {key:"ss:12",title:"夏日侦探社",active:true,latest:4,total:10,policy:"balanced",
      episodes:[ep(1),ep(4)],priorDone:[2]};
    const base = {watchList:[row],watchUpdates:{"ss:12":{skipped:[5]}}};
    const saved = {...row,active:false,latest:7,episodes:[1,2,3,4,5,6,7].map(n=>ep(n)),priorDone:undefined};
    const backup = {format:"spoilerlock-watchlist-v5",rows:[saved],
      updates:{"ss:12":{skipped:[6]}},moments:{"ss:12":[
        {number:3,at:1,text:"私人正文"},{number:5,at:2,text:"跳过"},{number:4,at:30,text:"旧集便签"}]}};
    const parsed = S.parseBundle(JSON.stringify(backup));
    const check = (state=base,copy=parsed)=>R.inspect(state,copy).items[0];
    const item = check();
    assert.equal(item.mode,"fill");
    assert.deepEqual(item.numbers,[3,7]);
    assert.equal(item.notes,1);
    assert.ok(!JSON.stringify(item).includes("私人正文"));
    const select = {items:[item],global:false};
    const apply = (s=select,state=base)=>R.apply(state,parsed,R.inspect(state,parsed),s);
    const result = apply();
    assert.equal(result.watchList[0].latest,4);
    assert.deepEqual(result.watchList[0].episodes.map(e=>e.number),[3,7,1,4]);
    assert.deepEqual(result.watchList[0].priorDone,[2]);
    assert.equal(result.moments["ss:12"][0].text,"私人正文");
    assert.deepEqual(row.episodes.map(e=>e.number),[1,4]);
    for(const selection of [null,{}, {items:[],global:false}, {items:[item,item],global:false},
      {items:[{...item,numbers:[4]}],global:false}, {items:[{...item,mode:"add"}],global:false}])
      assert.throws(()=>apply(selection));
    for(const state of [{...base,watchStatuses:{"ss:12":"dropped"}},
        {...base,watchList:[{...row,total:9}]},
        {...base,watchList:[{...row,episodes:[ep(1,77),ep(4)]}]},
        {...base,watchList:[{...row,episodes:[ep(1,3),ep(4)]}]},
        {...base,watchList:[row,{...row,key:"ss:25",episodes:[ep(3)],latest:3}]}]) {
      assert.equal(check(state).mode,"skip");
      assert.throws(()=>apply(select,state));
    }
    const nameKey = "title:夏日侦探社";
    const local = {watchList:[{...row,key:nameKey,episodes:[ep(4)]}]};
    const named = {...parsed,rows:[{...saved,key:nameKey,episodes:[ep(7)]}]};
    assert.equal(check(local,named).mode,"skip");
    const sameSource = {[nameKey]:{id:88}};
    assert.equal(check({...local,watchSources:sameSource},{...named,sources:sameSource}).mode,"fill");
    assert.equal(check({...local,watchSources:{[nameKey]:{id:99}}},{...named,sources:sameSource}).mode,"skip");
    const newWork = {...parsed,rows:[{...saved,key:"ss:91",episodes:[ep(7)]}]};
    assert.ok(check(local,newWork).reason);
    for (const stale of [
      {watchPlans:{"ss:91":{notify:true}}}, {watchUpdates:{"ss:91":{auto:true}}},
      {watchNotes:{"ss:91":{note:"旧笔记"}}}, {watchMoments:{"ss:91":[]}},
      {watchActivity:{"2026-12-15":{"ss:91":25000}}}
    ]) assert.equal(check({...local,...stale},newWork).mode,"skip");
    const repeated = {...newWork,rows:[{...newWork.rows[0],episodes:[ep(2,7),ep(7)]}]};
    assert.equal(check({watchList:[]},repeated).mode,"skip");
    const resumed = {...base,watchList:[{...row,episodes:[ep(1),{...ep(4),at:82,peak:82}]}]};
    assert.equal(apply(select,resumed).watchList[0].episodes.at(-1).at,82);
    const duplicate = {...parsed,rows:[parsed.rows[0],{...parsed.rows[0],key:"ss:80"}]};
    const empty = {watchList:[]}, review = R.inspect(empty,duplicate);
    assert.ok(review.items.every(i=>i.reason));
    assert.throws(()=>R.apply(empty,duplicate,review,{items:review.items,global:false}),/只能选一条/);
    assert.equal(R.apply(empty,duplicate,review,{items:[review.items[1]],global:false}).added.length,1);
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


def episode(number, path=None, at=45, done=True):
    return {"number": number, "path": path or f"/bangumi/play/ep{number}",
            "at": at, "peak": at, "done": done}


def show(key, title, *episodes):
    return {"key": key, "title": title, "active": True, "policy": "protect",
            "latest": episodes[-1]["number"], "total": 12, "episodes": list(episodes)}


def select_backup(page, data):
    page.set_input_files("#file", {"name": "spoilerlock-watchlist.private.json",
        "mimeType": "application/json", "buffer": json.dumps(data, ensure_ascii=False).encode()})
    page.wait_for_selector("#restoreDialog[open]")


def initial():
    return {"watchList": [show("ss:11", "星轨列车", episode(1), episode(3, at=529, done=False))],
            "watchMoments": {"ss:11": [{"number": 3, "at": 21, "text": "本机便签"}]},
            "watchPlans": {"ss:11": {"days": [3], "time": "20:00", "lead": 0, "notify": False}},
            "watchNotes": {"ss:11": {"note": "本机评分笔记", "score": 9, "updatedAt": 10}},
            "customKeywords": {"global": ["已有词"], "works": {}}}


def fixture():
    return {"format": "spoilerlock-watchlist-v5",
            "rows": [show("ss:11", "星轨列车", episode(1), episode(2), episode(3, at=27)),
                     show("ss:12", "雨港电台", episode(1, "/bangumi/play/ep818")),
                     show("ss:13", "远山来信", episode(1, "/bangumi/play/ep819"))],
            "plans": {"ss:12": {"days": [3], "time": "21:30", "lead": 10, "notify": True}},
            "moments": {"ss:11": [{"number": 2, "at": 10, "text": "备份隐藏正文"}]},
            "notes": {"ss:11": {"note": "备份评分笔记", "score": 1, "updatedAt": 20}},
            "keywords": {"global": ["私人屏蔽词"], "works": {"ss:12": ["作品词"]}}}


def test_review_is_private_and_fill_never_replaces_local_positions(center):
    expect, worker, open_page = center
    original = initial()
    worker.evaluate("data=>chrome.storage.local.set(data)", original)
    page = open_page()
    page.set_viewport_size({"width": 320, "height": 650})
    before = worker.evaluate("chrome.storage.local.get(null)")
    select_backup(page, fixture())
    expect(page.locator("#restoreTotals")).to_contain_text("可新增 2 部")
    expect(page.locator("#restoreSummary")).to_have_text("新增 2 部")
    expect(page.locator("#restoreItems [data-mode=fill]")).to_contain_text("补第 2 集")
    for private in ("备份隐藏正文", "私人屏蔽词", "备份评分笔记", "/bangumi/", "作品词", "本机便签"):
        assert private not in page.locator("#restoreDialog").text_content()
    for width, height in [(320, 520), (320, 850), (600, 520), (860, 710), (1280, 800)]:
        page.set_viewport_size({"width": width, "height": height})
        assert page.locator("#restoreDialog").evaluate("d=>d.scrollWidth<=d.clientWidth && d.clientWidth<=innerWidth")
        assert page.locator(".restoreBody").evaluate("d=>d.scrollWidth<=d.clientWidth")
    assert not page.is_checked("#restoreGlobal")
    page.keyboard.press("Escape")
    expect(page.locator("#restoreDialog")).to_be_hidden()
    expect(page.locator("#restoreItems")).to_be_empty()
    assert worker.evaluate("chrome.storage.local.get(null)") == before

    select_backup(page, fixture())
    page.click("#restoreNone")
    expect(page.locator("#restoreConfirm")).to_be_disabled()
    page.fill("#restoreQuery", "雨港")
    page.click("#restoreNew")
    page.fill("#restoreQuery", "星轨")
    page.check("#restoreItems [data-mode=fill] input")
    expect(page.locator("#restoreSummary")).to_have_text("新增 1 部 · 补入 1 集")
    expect(page.locator("#restoreCaution")).to_be_visible()
    page.click("#restoreConfirm")
    expect(page.locator("#notice")).to_contain_text("已导入 1 部作品，为 1 部补入 1 集，跳过 1 部")
    expect(page.locator("#notice")).to_be_focused()
    expect(page.locator("#notice")).to_be_in_viewport()
    data = worker.evaluate("chrome.storage.local.get(null)")
    old, new = data["watchList"]
    assert old["latest"] == 3 and old["active"] and old["policy"] == "protect"
    assert old["episodes"] == [episode(2), *original["watchList"][0]["episodes"]]
    assert new["key"] == "ss:12" and not new["active"]
    assert data["watchNotes"] == original["watchNotes"]
    assert data["watchPlans"]["ss:11"] == original["watchPlans"]["ss:11"]
    assert not data["watchPlans"]["ss:12"]["notify"]
    assert data["customKeywords"] == {"global": ["已有词"], "works": {"ss:12": ["作品词"]}}
    assert data["watchMoments"]["ss:11"] == [*original["watchMoments"]["ss:11"], *fixture()["moments"]["ss:11"]]


def test_race_with_player_rejects_entire_selection_then_allows_new_preview(center):
    expect, worker, open_page = center
    worker.evaluate("data=>chrome.storage.local.set(data)", initial())
    page = open_page()
    select_backup(page, fixture())
    page.check("#restoreItems [data-mode=fill] input")
    page.check("#restoreGlobal")
    current = worker.evaluate("""async () => {
      const {watchList} = await chrome.storage.local.get("watchList");
      watchList[0].episodes.push({path:"/bangumi/play/ep2",number:2,at:314,peak:345,done:false});
      watchList[0].latest = 2;
      await chrome.storage.local.set({watchList});
      return await chrome.storage.local.get(null);
    }""")
    page.click("#restoreConfirm")
    expect(page.locator("#restoreProblem")).to_contain_text("已变化")
    assert worker.evaluate("chrome.storage.local.get(null)") == current
    page.click("#restoreRecheck")
    expect(page.locator("#restoreItems [data-mode=skip]")).to_have_count(1)
    assert not page.is_checked("#restoreGlobal")
    page.check("#restoreGlobal")
    page.click("#restoreConfirm")
    expect(page.locator("#notice")).to_contain_text("已导入 2 部作品")
    data = worker.evaluate("chrome.storage.local.get(null)")
    assert data["watchList"][0] == current["watchList"][0]
    assert data["watchMoments"] == current["watchMoments"]
    assert data["customKeywords"]["global"] == ["已有词", "私人屏蔽词"]


def test_near_full_restore_selects_what_fits_and_rejects_unreviewed_input(center):
    expect, worker, open_page = center
    rows = [show(f"ss:{n}", f"本机 {n}", episode(1, f"/bangumi/play/ep{n}")) for n in range(2000, 2099)]
    worker.evaluate("watchList=>chrome.storage.local.set({watchList})", rows)
    page = open_page()
    payload = {"format": "spoilerlock-watchlist-v1", "rows": fixture()["rows"][1:]}
    result = page.evaluate("""text=>chrome.runtime.sendMessage({
      type:"WATCH_LIST",payload:{type:"restore",text}
    })""", json.dumps(payload))
    assert not result["ok"]
    select_backup(page, payload)
    expect(page.locator("#restoreProblem")).to_contain_text("还可加 1 部")
    expect(page.locator("#restoreConfirm")).to_be_disabled()
    page.locator("#restoreItems input").last.uncheck()
    page.click("#restoreConfirm")
    expect(page.locator("#notice")).to_contain_text("已导入 1 部作品")
    after = worker.evaluate("chrome.storage.local.get('watchList')")["watchList"]
    assert len(after) == 100 and after[:-1] == rows and after[-1]["key"] == "ss:12"
    select_backup(page, payload)
    page.click("#restoreNone")
    expect(page.locator("#restoreConfirm")).to_be_disabled()
    page.click("#restoreCancel")


def test_empty_and_sync_entries_keep_focus_and_explain_mismatched_files(center):
    expect, worker, open_page = center
    page = open_page()
    page.set_viewport_size({"width": 320, "height": 560})
    backup = {"name": "private.json", "mimeType": "application/json", "buffer": json.dumps(fixture()).encode()}
    lite = {"name": "small.json", "mimeType": "application/json",
            "buffer": b'{"v":1,"at":1000,"items":[[712000,1,0,12]]}'}
    expect(page.locator("#importEmpty")).to_be_visible()
    for button in ("#importEmpty", "#importPrivate"):
        if button == "#importPrivate":
            page.click('.views a[href="#sync"]')
        with page.expect_file_chooser() as chooser:
            page.click(button)
        chooser.value.set_files(backup)
        expect(page.locator("#restoreCancel")).to_be_focused()
        page.keyboard.press("Escape")
        expect(page.locator(button)).to_be_focused()
        assert not worker.evaluate("chrome.storage.local.get('watchList')").get("watchList")
    page.set_input_files("#file", lite)
    expect(page.locator("#notice")).to_contain_text("选择精简文件")
    expect(page.locator("#notice")).to_be_focused()
    page.set_input_files("#liteFile", backup)
    expect(page.locator("#transferStatus")).to_contain_text("预览完整备份")
    select_backup(page, fixture())
    page.click("#restoreConfirm")
    expect(page.locator("#notice")).to_be_focused()
    expect(page.locator("#notice")).to_contain_text("已导入 3 部作品")
    page.click('.views a[href="#library"]')
    expect(page.locator("#importEmpty")).to_be_hidden()
    expect(page.locator("#cards article")).to_have_count(3)
