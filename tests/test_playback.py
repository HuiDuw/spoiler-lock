"""Conservative playback progress and request ordering across SPA navigation."""
import subprocess

import pytest

from spoiler_lock.config import PROJECT_ROOT


def test_progress_evidence_and_edition_matching():
    script = r"""
    const assert = require("node:assert/strict");
    const hub = require("./extension/hub_core");
    const {packs} = require("./extension/assets/registry.json");
    for (const [title, n] of [
        ["魔法少女小圆 第十二话", 12], ["《魔法少女小圆》第 ０３ 集", 3],
        ["魔法少女小圆　EP. 07_哔哩哔哩", 7], ["魔法少女小圆 Episode 2", 2],
        ["魔法少女小圆 S01E08", 8], ["魔法少女小圆第十話", 10],
        ["魔法少女小圆 第一集 EP01", 1], ["魔法少女小圆 第两集", 2]]) {
      assert.equal(hub.match(title,packs).id,"madoka_magica",title);
      assert.deepEqual(hub.playback(title),{episode:n,conflict:false},title);
    }
    for (const [title, n] of [
        ["新番 第九十九集",99],["新番 第〇八集",8],["新番 第一〇七集",107],
        ["新番 第123话",123],["新番 第 2 话 EP02",2],["新番 第0话",0],
        ["新番 EP12.5",0],["新番 EP1234",0],["新番 第1000话",0],["新番 第十十话",0],
        ["新番 第十三季",0], ["作品 2026 年 全 12 话",0],["STEP11",0]]) {
      assert.equal(hub.playback(title).episode,n,title);
    }
    assert.deepEqual(hub.playback("新番",["０２ 片名","第二話"]),{episode:2,conflict:false});
    assert.deepEqual(hub.playback("EP.7",["7. 标题"]),{episode:7,conflict:false});
    assert.deepEqual(hub.playback("新番",["12.5"]),{episode:0,conflict:false});
    for (const [title, nodes] of [
        ["新番 第2集",["第十二话"]],["EP6",["2","6"]],["第七集与第八集",[]],
        ["第1-12集",["3"]],["EP01~EP12",[]],["EP.01-03",[]],["新番",["2 至 5"]],["第０话",["3"]]]) {
      assert.deepEqual(hub.playback(title,nodes),{episode:0,conflict:true},title);
    }
    for (const title of [
        "魔法少女小圆 - 第十一季 第1集","魔法少女小圆 - Season 11 EP.01",
        "魔法少女小圆 - S02E01", "魔法少女小圆 - 集合剧场版",
        "魔法少女小圆 - 外傳", "魔法少女小圆 - 第三期",
        "Re:Zero - 新编集版 第3话", "命运石之门 - 总集篇 第4集"]) {
      assert.equal(hub.match(title,packs),null,title);
    }
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


def test_stale_episode_conflict_and_delayed_requests(tmp_path, loopback_extension):
    pw = pytest.importorskip("playwright.sync_api")
    extension = loopback_extension
    with pw.sync_playwright() as driver, driver.chromium.launch_persistent_context(
        str(tmp_path / "profile"), headless=True, channel="chromium",
        args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
    ) as ctx:
        ctx.set_default_timeout(6500)
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.route("https://www.bilibili.com/bangumi/play/**", lambda route: route.fulfill(
            body="<title>潮汐来信 第二集</title><body><video></video></body>", content_type="text/html; charset=utf-8"))
        page.goto("https://www.bilibili.com/bangumi/play/ep999")
        page.click("#sl-fab")
        page.evaluate("document.querySelector('video').currentTime = 70")
        pw.expect(page.locator("#sl-clock")).to_contain_text("70 秒")
        worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        raw = bytes(page.evaluate("""() => Array.from(SpoilerLockCodec.buildTestSegReply([
          {id:1,content:'海图',progressMs:70000}]))"""))
        page.route("**/seg.so*", lambda route: route.fulfill(body=raw, content_type="application/octet-stream"))
        fetch = """async () => {
            const response = await window.fetch('/x/v2/dm/web/seg.so?segment_index=1');
            return SpoilerLockCodec.decodeSegReply(await response.arrayBuffer()).elems.map(e=>e.content);
        }"""
        assert page.evaluate(fetch) == ["海图"]
        # Navigation arrives first. Never guess from the ep identifier or retain a previous unlock.
        page.evaluate("history.pushState({}, '', '/bangumi/play/ep123456')")
        assert page.evaluate(fetch) == []
        pw.expect(page.locator("#sl-episode")).to_have_value("0")
        pw.expect(page.locator("#sl-progress-note")).to_contain_text("旧标题")
        pw.expect(page.locator("#sl-qa")).to_be_hidden()
        page.evaluate("""() => {
          document.title = "潮汐来信 EP.02_哔哩哔哩";
          const active = document.body.appendChild(document.createElement("span"));
          active.className = "ep-item cursor"; active.textContent = "1";
        }""")
        pw.expect(page.locator("#sl-progress-note")).to_contain_text("多个集号")
        assert page.evaluate(fetch) == []
        page.fill("#sl-episode", "2")
        page.locator("#sl-episode").press("Tab")
        pw.expect(page.locator("#sl-mode")).to_contain_text("手动确认")
        assert page.evaluate(fetch) == ["海图"]
        page.click("#sl-auto")
        assert page.evaluate(fetch) == []
        page.evaluate("document.querySelector('.ep-item').textContent='第２话'")
        pw.expect(page.locator("#sl-progress-note")).to_be_hidden()
        pw.expect(page.locator("#sl-clock")).to_contain_text("70 秒")
        assert page.evaluate(fetch) == ["海图"]
        # Hold replies to simulate real asynchronous backend reordering.
        worker.evaluate("""async () => {
          const orig = self.fetch;
          self.waiting = {};
          self.fetch = (url, options) => {
            if (String(url).endsWith('/api/extension/check'))
              return Promise.resolve(Response.json({extension_api:1,status:'ok',llm_mode:'mock'}));
            if (String(url).endsWith('/api/qa')) {
              const {pack_id,episode,position_ms,query} = JSON.parse(options.body);
              return new Promise(resolve => {
                self.waiting[query] = () => resolve(Response.json({pack_id,episode,position_ms,query,answer:query + "的回答",
                  guardrail_report:{passed:true,risk_level:"safe",action_taken:"pass",violations:[]},
                  retrieved_facts:[packsBundle[pack_id].facts[0]]}));
              });
            }
            if (String(url).endsWith('/api/danmaku/filter')) {
              const {items} = JSON.parse(options.body);
              return new Promise(resolve => {
                self.waiting.filter = () => resolve(Response.json({
                  decisions:items.map(({id}) => ({id,blocked:false}))
                }));
              });
            }
            return orig(url,options);
          };
          await chrome.storage.local.set({runMode:'local_backend'});
        }""")
        for query in ["问题甲","问题乙"]:
            page.fill("#sl-query", query)
            page.click("#sl-ask")
            worker.evaluate("""async q => {
              for(let i=0; i<100 && !self.waiting[q]; i++) await new Promise(r=>setTimeout(r,5));
              if (!self.waiting[q]) throw new Error("Missing backend request");
            }""", query)
        worker.evaluate("self.waiting['问题乙']()")
        pw.expect(page.locator("#sl-answer")).to_have_text("问题乙的回答")
        worker.evaluate("self.waiting['问题甲']()")
        # Verify the older response actually returned before inspecting the final text.
        worker.evaluate("async () => { await new Promise(r=>setTimeout(r,100)); }")
        pw.expect(page.locator("#sl-answer")).to_have_text("问题乙的回答")
        # Seeking clears QA without discarding filter results for scheduled comment timestamps.
        raw = bytes(page.evaluate("""() => Array.from(SpoilerLockCodec.buildTestSegReply([
          {id:2,content:'今天的天气真好啊',progressMs:23000}]))"""))
        page.evaluate("() => {window.pendingSegment = (" + fetch + ")();}")
        worker.evaluate("""async () => {
          for(let i=0; i<100 && !self.waiting.filter; i++) await new Promise(r=>setTimeout(r,5));
          if (!self.waiting.filter) throw new Error('Expected backend decision');
        }""")
        page.evaluate("document.querySelector('video').dispatchEvent(new Event('seeking'))")
        worker.evaluate("self.waiting.filter()")
        assert page.evaluate("window.pendingSegment") == ["今天的天气真好啊"]
        pw.expect(page.locator("#sl-answer")).to_have_text("")
        assert not errors
