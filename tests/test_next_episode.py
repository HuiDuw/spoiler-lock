"""Only navigate to an adjacent Bilibili link actually observed in the active episode list."""

import subprocess

import pytest

from spoiler_lock.config import PROJECT_ROOT
from test_player_link import open_player, seed_pending


def test_next_episode_rejects_conflicting_evidence_and_never_counts_as_seen():
    script = r"""
    const assert=require('node:assert/strict'), nav=require('./extension/episode_nav');
    const S=require('./extension/shelf'), P=require('./extension/planner');
    require('./extension/updates');
    const U=WatchUpdates;
    for (const bad of ['/video/BV333','/bangumi/play/ss1','/bangumi/play/ep0','https://bilibili.com/bangumi/play/ep2',
        '//example.org/bangumi/play/ep2','https://www.bilibili.com@other.test/bangumi/play/ep10',
        '/bangumi/play/ep10/?from=discarded\nbad','/bangumi/play/ep123\\extra','/bangumi/play/ep002']) {
      assert.equal(nav.pathOf(bad),'');
    }
    const path='/bangumi/play/ep17', after='/bangumi/play/ep8234';
    assert.equal(nav.pathOf('//www.bilibili.com'+after+'/?from=x#abc'),after);
    for (const text of ['第7话 预告','第7集 PV','第7话 第8话','7.5','7-8','第7集片段','SP7','新的 第7集',
        '第7话/8话','未上线','第7话 即将','第7集 番外','EP7 OP','07 特别篇','预告 7']) assert.equal(nav.numberOf(text),0,text);
    for (const text of ['07','EP.7','第７集','第7話 未命名','7. 标题']) assert.equal(nav.numberOf(text),7,text);
    const now=+new Date('2026-12-30T12:34'),key='ss:3';
    const ep={number:6,path,done:true,at:14,peak:14};
    const row={key,title:'演示片单',episodes:[ep],total:7,active:true,policy:'',latest:6};
    const state={nextLink:U.adjacent(row,{},now,{number:7,path:after,title:'secret',duration:99})};
    assert.deepEqual(state.nextLink,{from:path,number:7,path:after,seen:now});
    assert.deepEqual(U.queue(row,state),{added:[],unseen:[]});
    assert.equal(U.nextEpisode(row,state,now).href,'https://www.bilibili.com'+after);
    const view=(r,s,t=now,status={})=>U.dashboard([r],{},{[key]:s},{},status,new Date(t));
    assert.equal(view(row,state).following.length,1);
    assert.equal(view(row,state).missing,0);
    assert.equal(U.picker(row,{}).href,'https://www.bilibili.com/bangumi/play/ss3');
    assert.equal(U.picker({...row,key:'title:x'},{media:482}).href,'https://www.bilibili.com/bangumi/media/md482/');
    assert.equal(U.picker({...row,key:'title:x'},{media:Infinity}).href,'https://www.bilibili.com'+path);
    assert.equal(U.picker({...row,key:'title:x',episodes:[{...ep,path:'//other.test'}]},{}),null);
    assert.equal(U.lastPicker(view(row,{}).report).row.key,key);
    assert.equal(U.lastPicker(view({...row,total:6},{}).report),null);
    assert.equal(U.lastPicker(view(row,{},now,{[key]:'hold'}).report),null);
    for (const s of [{skipped:[7]},{skipped:[6]},{confirmed:[4,6,7]}])
      assert.equal(U.nextEpisode(row,{...state,...s},now),null);
    for (const patch of [{path:'https://other.test'},{number:77},{from:'/bangumi/play/ep1000'},
        {path:after+'?t=8'},{path},{seen:now+1},{seen:now-31*86400000}])
      assert.equal(U.nextEpisode(row,{nextLink:{...state.nextLink,...patch}},now),null);
    for (const patch of [{active:false},{total:6},{episodes:[{...ep,done:false}]},
        {episodes:[ep,{...ep,number:7}]},{episodes:[ep,{...ep,number:2,path:'/video/BV112',done:false}]}])
      assert.equal(view({...row,...patch},state).following.length,0);
    assert.equal(view(row,state,now,{[key]:'hold'}).following.length,0);
    assert.equal(view(row,state,now,{[key]:'dropped'}).following.length,0);
    assert.ok(!JSON.stringify(S.backupBundle({rows:[row],updates:{[key]:state}})).includes(after));
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


ITEMS = """
<div class="ep-list">
 <a class="ep-item" href="/bangumi/play/ep4321"><span class="ep-title">第5话 起点</span></a>
 <a class="ep-item" href="//www.bilibili.com/bangumi/play/ep982?from=noprivate#section">
    <span class="ep-title">第6话 绝不能存入本机的分集标题</span></a>
 <a class="ep-item" href="/bangumi/play/ep128"><span class="ep-title">第6话 预告</span></a>
</div>
"""


def test_next_episode_shortcut_only_after_completion_and_disappears_on_undo(center):
    expect, worker, open_page = center
    seed_pending(worker)
    home = open_page()
    player = open_player(home.context, extra=ITEMS)
    player.once("dialog", lambda dialog: dialog.accept())
    player.click("#sl-link-pending")
    expect(player.locator("#sl-watch-note")).to_contain_text("已关联待看")
    data = worker.evaluate("chrome.storage.local.get(null)")
    next_link = data["watchUpdates"]["pack:madoka_magica"]["nextLink"]
    assert next_link["number"] == 6 and next_link["path"] == "/bangumi/play/ep982"
    assert "绝不能存入本机" not in str(data) and "noprivate" not in str(data)
    popup = open_page("popup.html")
    expect(popup.locator("#lastShow")).to_contain_text("第 5 集")
    q = open_page("shelf.html#queue/resume")
    q.set_viewport_size({"width": 320, "height": 720})
    q.get_by_text("标记看完", exact=True).click()
    direct = "https://www.bilibili.com/bangumi/play/ep982"
    expect(q.locator("#resumeList .queuePlay")).to_have_attribute("href", direct)
    expect(q.locator("#resumeList")).to_contain_text("第 6 集")
    expect(q.locator("#catchupCount")).to_have_text("0 集")
    expect(popup.locator("#lastShow")).to_have_attribute("href", direct)
    expect(home.locator("#continue")).to_have_attribute("href", direct)
    expect(home.locator("#cards")).to_contain_text("接第 6 集")
    assistant = open_page("shelf.html#assistant")
    expect(assistant.locator('#assistantPicks a').first).to_have_attribute("href", direct)
    assert q.evaluate("document.documentElement.scrollWidth<=innerWidth")
    assert worker.evaluate("chrome.storage.local.get('watchList')")["watchList"][0]["latest"] == 5
    q.click("#queueMessage button")
    expect(q.locator("#resumeList .queuePlay")).to_contain_text("继续观看")
    expect(popup.locator("#lastShow")).to_contain_text("第 5 集")
    expect(home.locator("#continue")).to_have_attribute("href", "https://www.bilibili.com/bangumi/play/ep4321?t=75")
    home.click('a[href="#queue"]')
    home.get_by_text("标记看完", exact=True).click()
    expect(q.locator("#resumeList .queuePlay")).to_contain_text("接下一集")
    player.evaluate("""() => {
      history.pushState({},'','/bangumi/play/ep982');
      document.title='魔法少女小圆 第6话';
      document.querySelector('video').currentTime=30;
    }""")
    expect(player.locator("#sl-mode")).to_contain_text("第 6 集")
    player.click("#sl-follow")
    expect(player.locator("#sl-watch-note")).to_contain_text("已记录第 6 集")
    expect(q.locator("#resumeList .queuePlay")).to_have_attribute("href", direct + "?t=30")
    assert "nextLink" not in worker.evaluate("chrome.storage.local.get('watchUpdates')")["watchUpdates"]["pack:madoka_magica"]


@pytest.mark.parametrize("replacement", [
    '<a class="ep-item" href="/bangumi/play/ep339"><span class="ep-title">第6话 另一个地址</span></a>',
    '</div><div class="ep-list"><a class="ep-item" href="/bangumi/play/ep987">第6话</a>',
])
def test_no_guess_across_multiple_candidates_or_separate_lists(center, replacement):
    expect, worker, open_page = center
    page = open_page()
    if replacement.startswith('</div>'):
        markup = ITEMS.replace('第6话 绝不能存入本机的分集标题', '外传')
    else:
        markup = ITEMS
    player = open_player(page.context, extra=markup.replace('</div>', replacement + '</div>'))
    player.once("dialog", lambda dialog: dialog.accept())
    player.click("#sl-follow")
    expect(player.locator("#sl-watch-note")).to_contain_text("已加入追番")
    assert "nextLink" not in str(worker.evaluate("chrome.storage.local.get('watchUpdates')"))


def test_preview_badge_outside_number_falls_back_to_actual_player(center):
    expect, worker, open_page = center
    home = open_page()
    markup = ITEMS.replace("第6话 绝不能存入本机的分集标题</span>", "6</span><i>预告</i>")
    player = open_player(home.context, extra=markup)
    player.once("dialog", lambda dialog: dialog.accept())
    player.click("#sl-follow")
    expect(player.locator("#sl-watch-note")).to_contain_text("已加入追番")
    queue = open_page("shelf.html#queue/resume")
    queue.get_by_text("标记看完", exact=True).click()
    popup = open_page("popup.html")
    previous = "https://www.bilibili.com/bangumi/play/ep4321"
    for target in [home.locator("#continue"), queue.locator("#queueEmpty a").first, popup.locator("#selectNext")]:
        expect(target).to_have_attribute("href", previous)
        expect(target).to_contain_text("回第 5 集选集")
    expect(popup.locator("#lastShow")).to_be_hidden()
    expect(queue.locator("#resumeCount")).to_have_text("0 部")
    expect(queue.locator("#catchupCount")).to_have_text("0 集")
    assert "nextLink" not in str(worker.evaluate("chrome.storage.local.get('watchUpdates')"))
