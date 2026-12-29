"""A jump in the player must not implicitly reveal the missing episodes."""

import subprocess

from spoiler_lock.config import PROJECT_ROOT
from test_player_link import open_player


def test_player_gap_requires_contiguous_explicit_completions():
    subprocess.run(["node", "-e", r"""
    const A=require("node:assert/strict"), S=require("./extension/shelf");
    require("./extension/page_shield");
    const row={key:"pack:test",title:"演示",total:6,latest:5,active:false,policy:"",
      episodes:[5,3,2,1].map(number=>({number,done:number!==2,at:18,peak:89,path:"/bangumi/play/ep"+number}))};
    const work={key:row.key,number:5,path:row.episodes[0].path};
    const old=JSON.stringify(row), gap=S.playbackGap(row,5);
    A.deepEqual(gap,{number:2,reason:"unfinished"});
    A.deepEqual(S.returnToGap(row,gap,work),{number:2,at:18,href:"https://www.bilibili.com/bangumi/play/ep2?t=18"});
    for (const [prop,value] of [["path","/bangumi/play/ep5"],["path","/bangumi/play/ss2"],
      ["path","//example.org"],["path","/bangumi/play/ep1"],["at",-5],["done",true]]) {
      const eps=row.episodes.map(ep=>ep.number===2 ? {...ep,[prop]:value} : ep);
      A.equal(S.returnToGap({...row,episodes:eps},gap,work),null);
    }
    A.equal(S.returnToGap(row,gap,{...work,key:"pack:other"}),null);
    A.deepEqual(S.playbackGap(row,5,[1]),{number:1,reason:"skipped"});
    A.equal(S.playbackGap(row,2),null);
    A.equal(S.playbackGap(null,5),null);
    A.equal(S.playbackGap(row,0),null);
    A.equal(S.playbackGap(row,10000),null);
    A.equal(JSON.stringify(row),old);
    const filled={...row,episodes:row.episodes.map(e=>({...e,done:true}))};
    A.deepEqual(S.playbackGap(filled,5),{number:4,reason:"missing"});
    filled.episodes.push({...filled.episodes[0],number:4});
    A.equal(S.playbackGap(filled,5),null);
    A.equal(S.playbackGap(filled,5,[4]).reason,"skipped");
    A.equal(S.playbackGap(filled,5,[5]),null);
    A.equal(S.playbackGap({...row,episodes:[{number:1,done:1}]},5).number,1);
    A.equal(PageShield.episodeTitleBoundary({playing:5,gap,episode:1}),1);
    A.equal(PageShield.episodeTitleBoundary({playing:5,gap,episode:0}),0);
    A.equal(PageShield.episodeTitleBoundary({playing:5,manualEpisode:0}),0);
    A.equal(PageShield.episodeTitleBoundary({playing:0}),null);
    A.equal(PageShield.shouldAutoPause({follow:{...filled,total:5},gap}),false);
    """], cwd=PROJECT_ROOT, check=True)


KEY = "pack:madoka_magica"
EPISODE_LIST = "".join(
    f'<a class="ep-item" href="/bangumi/play/ep{n if n != 5 else 4321}">'
    f'<img class="ep-cover" id="thumb{n}"><span class="ep-title" id="ep{n}">第{n}集 这一集</span></a>'
    for n in range(1, 7)
)
MARKUP = f'<div class="ep-list">{EPISODE_LIST}</div>'


def tracked(worker, completed=(1,), *, skipped=(), at=187, key=KEY):
    row = {
        "key": key, "title": "魔法少女小圆" if key == KEY else "晴天电台",
        "policy": "", "active": True, "latest": 5, "total": 12,
        "episodes": [
            {"number": n, "path": f"/bangumi/play/ep{4321 if n == 5 else n}",
             "at": at if n == 2 else 60, "peak": 600, "done": n in completed}
            for n in (1, 2, 3, 4, 5)
        ],
    }
    state = {"watchList": [row], "watchUpdates": {key: {"skipped": skipped, "confirmed": [1, 2, 3, 4, 5]}}}
    worker.evaluate("v => chrome.storage.local.set(v)", state)
    return row


def segment(player):
    body = bytes(player.evaluate("""() => Array.from(SpoilerLockCodec.buildTestSegReply(
      ['夏洛特','哈哈哈'].map((content,i)=>({id:i+1,progressMs:60000,content}))))"""))
    player.route("**/x/v2/dm/web/seg.so?*", lambda r: r.fulfill(body=body, content_type="application/octet-stream"), times=1)
    return player.evaluate("""async () => {
        const r=await fetch('/x/v2/dm/web/seg.so?segment_index=1');
        return SpoilerLockCodec.decodeSegReply(await r.arrayBuffer()).elems.map(e=>e.content);
    }""")


def test_gap_guard_filters_real_segment_and_relocks_on_undo_without_changing_history(center):
    expect, worker, open_page = center
    initial = tracked(worker)
    home = open_page()
    player = open_player(home.context, extra=MARKUP)
    player.set_viewport_size({"width": 360, "height": 700})
    expect(player.locator("#sl-mode")).to_contain_text("第 5 集")
    expect(player.locator("#sl-episode")).to_have_value("1")
    expect(player.locator("#sl-progress-note")).to_contain_text("第 2 集还没看完")
    expect(player.locator("#sl-gap-back")).to_contain_text("回第 2 集 · 3:07")
    expect(player.locator("#sl-clock")).to_be_empty()
    expect(player.locator("#ep3")).to_have_attribute("data-sl-shield", "hidden")
    expect(player.locator("#thumb3")).to_have_attribute("data-sl-thumb-shield", "hidden")
    expect(player.locator("#ep1")).not_to_have_attribute("data-sl-shield", "hidden")
    assert segment(player) == ["哈哈哈"]
    player.click("#sl-recap")
    expect(player.locator("#sl-answer")).to_contain_text("丘比")
    with player.context.expect_page() as spawned:
        player.click("#sl-dossier")
    page = spawned.value
    page.wait_for_url("**/dossier.html?*")
    assert "ep=1" in page.url and "end=1" in page.url
    page.close()
    player.bring_to_front()
    tracked(worker, at=192)
    expect(player.locator("#sl-gap-back")).to_contain_text("3:12")
    expect(player.locator("#sl-answer")).to_contain_text("丘比")
    player.evaluate("document.querySelector('#sl-gap-confirm').click()")
    expect(player.locator("#sl-episode")).to_have_value("1")
    player.once("dialog", lambda d: d.dismiss())
    player.click("#sl-gap-confirm")
    expect(player.locator("#sl-episode")).to_have_value("1")
    player.once("dialog", lambda d: d.accept())
    player.click("#sl-gap-confirm")
    expect(player.locator("#sl-progress-note")).to_contain_text("仅本页")
    expect(player.locator("#sl-episode")).to_have_value("4")
    expect(player.locator("#sl-answer")).to_be_empty()
    expect(player.locator("#ep3")).not_to_have_attribute("data-sl-shield", "hidden")
    assert segment(player) == ["夏洛特", "哈哈哈"]
    saved = worker.evaluate("chrome.storage.local.get('watchList')")["watchList"][0]
    initial["episodes"][1]["at"] = 192
    assert saved == initial
    player.click("#sl-gap-confirm")
    expect(player.locator("#sl-episode")).to_have_value("1")
    expect(player.locator("#ep3")).to_have_attribute("data-sl-shield", "hidden")
    # The drawer intentionally covers the player on narrow screens.
    player.click("#sl-close")
    player.click("#ep3")
    expect(player.locator("#ep3")).to_have_attribute("data-sl-shield", "revealed")
    player.click("#sl-fab")
    tracked(worker, completed=(1, 2, 3, 4))
    expect(player.locator("#sl-gap-actions")).to_be_hidden()
    expect(player.locator("#sl-episode")).to_have_value("4")
    player.click("#sl-recap")
    expect(player.locator("#sl-answer")).to_contain_text("丘比")
    tracked(worker, completed=(1, 2, 3, 4), skipped=(1,))
    expect(player.locator("#sl-progress-note")).to_contain_text("第 1 集已跳过")
    expect(player.locator("#sl-episode")).to_have_value("0")
    expect(player.locator("#sl-answer")).to_be_empty()
    expect(player.locator("#sl-qa")).to_be_hidden()
    expect(player.locator("#sl-dossier")).to_be_disabled()
    expect(player.locator("#ep1")).to_have_attribute("data-sl-shield", "hidden")
    expect(player.locator("#ep3")).to_have_attribute("data-sl-shield", "hidden")
    assert segment(player) == ["哈哈哈"]
    player.locator("#sl-episode").fill("2")
    player.locator("#sl-episode").press("Tab")
    expect(player.locator("#sl-mode")).to_contain_text("手动确认")
    player.click("#sl-auto")
    expect(player.locator("#sl-episode")).to_have_value("0")
    assert player.evaluate("document.querySelector('#sl-drawer').scrollWidth<=document.querySelector('#sl-drawer').clientWidth+1")


def test_missing_prefix_after_join_and_route_change_never_infers_completion(center):
    expect, worker, open_page = center
    player = open_player(open_page().context, extra=MARKUP)
    expect(player.locator("#sl-episode")).to_have_value("4")
    player.once("dialog", lambda d: d.accept())
    player.click("#sl-follow")
    expect(player.locator("#sl-episode")).to_have_value("0")
    expect(player.locator("#sl-progress-note")).to_contain_text("第 1 集没有观看记录")
    expect(player.locator("#sl-gap-back")).to_be_hidden()
    player.once("dialog", lambda d: d.accept())
    player.click("#sl-gap-confirm")
    expect(player.locator("#sl-episode")).to_have_value("4")
    player.evaluate("""() => {
        history.pushState({},'', '/bangumi/play/ep6');
        document.title='魔法少女小圆 第6话';
    }""")
    expect(player.locator("#sl-mode")).to_contain_text("第 6 集")
    expect(player.locator("#sl-episode")).to_have_value("0")
    expect(player.locator("#sl-gap-confirm")).to_contain_text("我已看过前 5 集")
    eps = worker.evaluate("chrome.storage.local.get('watchList')")["watchList"][0]["episodes"]
    assert [ep["number"] for ep in eps] == [5]


def test_generic_show_can_return_to_unfinished_episode_without_guessing(center):
    expect, worker, open_page = center
    tracked(worker, key="title:晴天电台")
    player = open_player(open_page().context, title="晴天电台 第5集", extra=MARKUP)
    expect(player.locator("#sl-mode")).to_contain_text("通用")
    expect(player.locator("#sl-progress-note")).to_contain_text("第 2 集还没看完")
    expect(player.locator("#ep4")).to_have_attribute("data-sl-shield", "hidden")
    player.click("#sl-gap-back")
    expect(player).to_have_url("https://www.bilibili.com/bangumi/play/ep2?t=187")
