"""Opt-in playback records, independent from the spoiler unlock timeline."""

import json
import subprocess

import pytest

from spoiler_lock.config import PROJECT_ROOT


def test_shelf_records_and_import():
    script = """
    const assert = require('node:assert/strict');
    const S = require('./extension/shelf');
    const url = 'https://www.bilibili.com/video/BV123?p=3&from=ignore#private';
    const work = S.identify('示例 第三话：小标题_哔哩哔哩', null, 3, url);
    assert.deepEqual(work, {key:'title:示例', title:'示例', number:3, total:0, path:'/video/BV123?p=3'});
    assert.equal(S.identify('示例 EP.04',null,4,url).key,work.key);
    assert.notEqual(S.identify('示例 S02E04',null,4,url).key,work.key);
    assert.equal(S.identify('示例',null,0,url),null);
    assert.equal(S.identify('示例',null,1,'https://example.org/video/BV123'),null);
    const pack = {pack_id:'test',title:'作品',total_episodes:4};
    assert.equal(S.identify('别名 第三集',pack,3,url).key,'pack:test');
    assert.equal(S.identify('作品 第五集',pack,5,url),null);
    let rows = S.update([],{...work,type:'join',at:90});
    assert.equal(S.link(S.episode(rows[0])), 'https://www.bilibili.com/video/BV123?p=3&t=90');
    const tick = {...work,type:'track',at:12};
    rows = S.update(rows,{...tick,number:8,path:'/bangumi/play/ep888',ended:true});
    rows = S.update(rows,tick);
    assert.deepEqual(S.stats(rows[0]),{highest:8,completed:1,finished:false});
    assert.equal(S.episode(rows[0]).peak,90);
    assert.equal(S.episode(rows[0]).at,12);
    assert.equal(S.episode(rows[0],4),undefined);
    assert.equal(S.link(S.episode(rows[0],8),true),'https://www.bilibili.com/bangumi/play/ep888?t=0');
    const before = {...rows[0], ...S.episode(rows[0])};
    const action = {...before,type:'edit',policy:'balanced',before};
    rows = S.update(rows,{...tick,at:95});
    assert.throws(()=>S.update(rows,{...action,at:5}));
    rows = S.update(rows,action);
    assert.equal(rows[0].policy,'balanced');
    assert.equal(S.episode(rows[0]).at,95);
    const encode = rows => JSON.stringify({format:S.format,rows});
    const backup = encode(rows);
    assert.equal(S.update(rows,{type:'restore',text:backup}).length,1);
    const restored = S.parse(backup);
    assert.equal(restored[0].active,false);
    assert.equal(S.update(restored,tick),restored);
    for (const change of [{path:'//example.com'}, {path:'/video/BV123?tracking=1'},
        {at:-1}, {at:100}, {done:1}, {url:'https://example.com'}]) {
      const bad = JSON.parse(backup);
      Object.assign(bad.rows[0].episodes.at(-1),change);
      assert.throws(()=>S.parse(JSON.stringify(bad)));
    }
    assert.throws(()=>S.parse(encode([...rows,...rows])));
    assert.throws(()=>S.parse(encode([{...rows[0],notes:'secret'}])));
    assert.throws(()=>S.parse(encode([{...rows[0],latest:99}])));
    assert.deepEqual(S.update(S.update(rows,{type:'remove',key:work.key}),tick),[]);
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


def test_watch_list_player_cycle(tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    extension = PROJECT_ROOT / "extension"
    with pw.sync_playwright() as driver, driver.chromium.launch_persistent_context(
        str(tmp_path / "profile"), channel="chromium", headless=True,
        args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
    ) as ctx:
        ctx.set_default_timeout(6500)
        errors = []
        ctx.on("page", lambda p: p.on("pageerror", lambda error: errors.append(str(error))))
        worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        base = worker.url.rsplit("/", 1)[0]
        page = ctx.new_page()
        page.route("https://www.bilibili.com/video/**", lambda route: route.fulfill(
            body="<title>孤岛邮局 第3集</title><body><video></video></body>", content_type="text/html; charset=utf-8"))
        page.goto("https://www.bilibili.com/video/BV123?p=2&from=ignored")
        page.click("#sl-fab")

        def records():
            return worker.evaluate("async () => (await chrome.storage.local.get('watchList')).watchList")

        def play(sec, stop="pause"):
            page.evaluate("""([sec,stop]) => {
              const v = document.querySelector('video');
              v.currentTime = sec;
              v.dispatchEvent(new Event('playing'));
              v.dispatchEvent(new Event(stop));
            }""", [sec, stop])

        play(75)
        assert records() is None
        page.once("dialog", lambda dialog: dialog.dismiss())
        page.click("#sl-follow")
        assert records() is None
        page.on("dialog", lambda dialog: dialog.accept())
        page.click("#sl-follow")
        pw.expect(page.locator("#sl-resume")).to_have_text("跳到 1:15")
        assert records()[0]["key"] == "title:孤岛邮局"
        page.evaluate("""() => {
          const v = document.querySelector('video');
          v.currentTime = 0;
          v.dispatchEvent(new Event('playing'));
        }""")
        assert records()[0]["episodes"][0]["at"] == 75
        page.click("#sl-resume")
        assert page.evaluate("document.querySelector('video').currentTime") == 75
        page.evaluate("history.pushState({}, '', '/video/BV456');")
        pw.expect(page.locator("#sl-follow")).to_be_disabled()
        play(243)
        assert records()[0]["latest"] == 3
        page.evaluate("document.title='孤岛邮局 第8集'")
        pw.expect(page.locator("#sl-follow")).to_have_text("记录到这里")
        worker.evaluate("chrome.storage.local.set({enabled:false})")
        pw.expect(page.locator("#sl-mode")).to_contain_text("关闭")
        play(110, "ended")
        pw.expect(page.locator("#sl-resume")).to_have_text("跳到 1:50")
        with ctx.expect_page() as opened:
            page.click("#sl-shelf")
        center = opened.value
        center.on("dialog", lambda dialog: dialog.accept())
        pw.expect(center.locator("#headline")).to_have_text("孤岛邮局")
        pw.expect(center.locator("article")).to_contain_text("已看完 1 / ? 集")
        center.set_viewport_size({"width": 360, "height": 640})
        assert center.evaluate("document.documentElement.scrollWidth <= innerWidth")
        center.click("#manage")
        center.select_option("#ep", "3")
        assert center.locator("#resume").get_attribute("href") == "https://www.bilibili.com/video/BV123?p=2&t=75"
        center.fill("#at", "0:35")
        center.fill("#total", "12")
        center.select_option("#policy", "balanced")
        center.uncheck("#active")
        center.click("#save")
        pw.expect(center.locator("#editor")).to_be_hidden()
        pw.expect(page.locator("#sl-follow")).to_have_text("记录已暂停")
        worker.evaluate("chrome.storage.local.set({enabled:true})")
        pw.expect(page.locator("#sl-risk option").first).to_contain_text("作品设置 · 平衡")
        raw = bytes(page.evaluate("""() => Array.from(SpoilerLockCodec.buildTestSegReply([
          {id:1,content:'居然有人看',progressMs:5000}]))"""))
        page.route("**/seg.so*", lambda route: route.fulfill(body=raw, content_type="application/octet-stream"))
        assert page.evaluate("""async () => {
          const response = await fetch('/x/v2/dm/web/seg.so?segment_index=1');
          return SpoilerLockCodec.decodeSegReply(await response.arrayBuffer()).elems.length;
        }""") == 1
        play(200)
        pw.expect(center.locator("#detail")).to_contain_text("1:50")
        popup = ctx.new_page()
        popup.goto(base + "/popup.html")
        pw.expect(popup.locator("#lastShow")).to_contain_text("孤岛邮局")
        with center.expect_download() as downloaded:
            center.click("#export")
        data = json.loads(downloaded.value.path().read_bytes())
        assert data["format"] == "spoilerlock-watchlist-v1"
        assert "ignored" not in json.dumps(data)
        assert data["rows"] == records()
        center.click("article button")
        center.click("#remove")
        pw.expect(center.locator("#empty")).to_be_visible()
        pw.expect(popup.locator("#lastShow")).to_be_hidden()
        center.set_input_files("#file", downloaded.value.path())
        pw.expect(center.locator("#notice")).to_contain_text("已导入 1 部")
        assert not records()[0]["active"]
        center.click("#manage")
        center.check("#active")
        center.click("#save")
        pw.expect(page.locator("#sl-follow")).to_have_text("记录到这里")
        page.bring_to_front()
        page.evaluate("history.pushState({}, '', '/video/BV123?p=2'); document.title='孤岛邮局 第3集'")
        pw.expect(page.locator("#sl-resume")).to_have_text("跳到 0:35")
        play(21)
        pw.expect(center.locator("#detail")).to_contain_text("上次 0:21")
        pw.expect(center.locator("#detail")).to_contain_text("最远 1:15")
        pw.expect(center.locator("article")).to_contain_text("已看完 1 / 12 集")
        assert not errors


def test_long_watch_numbering_is_separate_from_unlocks():
    script = r"""
    const assert = require('node:assert/strict');
    const S = require('./extension/shelf'), hub = require('./extension/hub_core');
    const watch = (s,labels=[]) => hub.playback(s,labels,true).episode;
    for (const n of [999,1000,1283,9999]) {
      assert.equal(watch('示例 第'+n+'话'),n);
      assert.equal(watch('示例 EP.'+n),n);
      assert.equal(watch('示例',['第 '+n+' 集']),n);
      if (n>999) assert.equal(hub.playback('示例 第'+n+'话').episode,0);
    }
    assert.equal(watch('示例 第1283话',['第123集']),0);
    for (const t of ['示例 第10000集','示例 第1283集 预告','示例 SP 第5话','示例 第1集~第3集',
                     '示例 第1000.5集','示例 第5话 预告片']) assert.equal(watch(t),0);
    const identify = (suffix,rows=[]) => S.identify('示例 第二季 第1283集',null,1283,
      'https://www.bilibili.com/bangumi/play/'+suffix,rows);
    const w = identify('ss123');
    assert.equal(w.key,'ss:123');
    assert.notEqual(w.key,identify('ss124').key);
    const join = {...w,type:'join',at:5};
    const rows = S.update([],join);
    const legacy = S.update([],{...join,key:'title:示例第二季'});
    assert.equal(identify('ss123',legacy).key,legacy[0].key);
    assert.equal(S.backup(rows).format,'spoilerlock-watchlist-v2');
    assert.equal(S.parse(JSON.stringify(S.backup(rows)))[0].latest,1283);
    assert.throws(()=>S.update([],{...join,number:10000}));
    assert.equal(identify('ep987').key,'title:示例第二季');
    const withEpisode=S.update(rows,{...join,type:'track',path:'/bangumi/play/ep987'});
    assert.equal(identify('ep987',withEpisode).key,w.key);
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)
