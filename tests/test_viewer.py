"""Test the actual MV3 onboarding, viewer settings and opt-in aggregate counters."""
import json
from pathlib import Path
import subprocess

import pytest

from spoiler_lock.config import PROJECT_ROOT


def test_trial_calendar_and_export():
    script = """
      const assert = require('node:assert/strict');
      const {day,active,update,report} = require('./extension/trial');
      const first = day(new Date(2026,11,31,23,59));
      assert.equal(first+1,day(new Date(2027,0,1,0,1)));
      const row = {type:'segment',total:60,hidden:7,pending:2, url:'ignore', text:'ignore'};
      assert.equal(update(null,row,first),null);
      let state = update(null,{type:'start'},first);
      assert.equal(update(state,{type:'rate',value:'miss'},first),state);
      for (const total of [-1,0,1,1.2,Infinity,1e9]) {
        assert.equal(update(state,{...row,total},first),state);
      }
      state = update(state,row,first);
      state = update(state,row,first);
      state = update(state,{type:'rate',value:'over'},first);
      state = update(state,{type:'rate',value:'good'},first);
      assert.equal(update(state,{type:'rate',value:'arbitrary text'},first),state);
      state = update(state,row,first+6);
      assert.equal(update(state,row,first+7),state);
      assert.equal(update(state,row,first-1),state);
      assert.ok(!active(state,first+7));
      const data = report(state);
      assert.equal(data.days.length,7);
      assert.deepEqual(data.days[0],{day:1,segments:2,total:120,hidden:14,pending:4,rating:'good'});
      assert.equal(data.days[6].total,60);
      assert.ok(!JSON.stringify(data).includes('ignore'));
      state = update(state,{type:'stop'},first+6);
      assert.equal(update(state,row,first+6),state);
      assert.equal(update(state,{type:'clear'},first+6),null);
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


def test_guide_and_tab_preferences(tmp_path: Path, loopback_extension):
    pw = pytest.importorskip("playwright.sync_api")
    extension = loopback_extension
    with pw.sync_playwright() as driver, driver.chromium.launch_persistent_context(
        str(tmp_path / "profile"), channel="chromium", headless=True,
        args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
    ) as ctx:
        ctx.set_default_timeout(8000)
        errors = []
        ctx.on("page", lambda page: page.on("pageerror", lambda error: errors.append(str(error))))
        worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        url = worker.url.rsplit("/", 1)[0]
        popup = ctx.new_page()
        popup.goto(url + "/popup.html")
        pw.expect(popup.locator("#firstRun")).to_be_visible()
        popup.select_option("#dock", "left")
        popup.check("#compact")
        popup.click("#btnSave")
        pw.expect(popup.locator("#saveStatus")).to_contain_text("已保存")
        with ctx.expect_page() as opened:
            popup.click("#firstRun")
        guide = opened.value
        pw.expect(guide.locator("#summary")).to_contain_text("2 / 3")
        guide.fill("#sandboxInput", "真·凶·就·是·他")
        guide.click("#sandboxBtn")
        pw.expect(guide.locator("#sandboxResult")).to_contain_text("将隐藏")
        guide.fill("#sandboxInput", "这集作画好稳")
        guide.press("#sandboxInput", "Enter")
        pw.expect(guide.locator("#sandboxResult")).to_contain_text("将保留")
        guide.check('[value="balanced"]')
        pw.expect(guide.locator("#summary")).to_contain_text("1 / 3")
        guide.set_viewport_size({"width": 360, "height": 680})
        assert guide.evaluate("document.documentElement.scrollWidth <= innerWidth")
        guide.click("#apply")
        pw.expect(guide.locator("#current")).to_contain_text("已保存")
        popup.reload()
        pw.expect(popup.locator("#riskMode")).to_have_value("balanced")
        pw.expect(popup.locator("#firstRun")).to_be_hidden()
        pw.expect(popup.locator("#compact")).to_be_checked()
        pw.expect(popup.locator("#dock")).to_have_value("left")
        page = ctx.new_page()
        page.set_viewport_size({"width": 360, "height": 560})
        page.route("https://www.bilibili.com/video/**", lambda route: route.fulfill(
            body="<title>新番示例 第3话</title><body></body>", content_type="text/html; charset=utf-8"))
        page.goto("https://www.bilibili.com/video/BV123")
        pw.expect(page.locator("#sl-fab-label")).to_be_hidden()
        assert page.locator("#sl-fab").bounding_box()["x"] == 20
        page.click("#sl-fab")
        pw.expect(page.locator("#sl-fab")).to_have_attribute("aria-expanded", "true")
        page.keyboard.press("Escape")
        pw.expect(page.locator("#sl-drawer")).to_be_hidden()
        page.click("#sl-fab")
        assert page.locator("#sl-drawer").bounding_box()["y"] > 0
        raw = bytes(page.evaluate("""() => Array.from(SpoilerLockCodec.buildTestSegReply(
          ['居然有人看','他下一集就会死'].map((content,i) => ({id:i+1,content,progressMs:5000*i}))))"""))
        page.route("**/seg.so*", lambda route: route.fulfill(body=raw, content_type="application/octet-stream"))

        def segment():
            return page.evaluate("""async () => {
              const resp = await fetch('/x/v2/dm/web/seg.so?segment_index=1');
              return SpoilerLockCodec.decodeSegReply(await resp.arrayBuffer()).elems.map(e => e.content);
            }""")

        assert segment() == ["居然有人看"]
        pw.expect(page.locator("#sl-checked")).to_have_text("2")
        pw.expect(page.locator("#sl-hidden")).to_have_text("1")
        assert worker.evaluate("async () => !(await chrome.storage.local.get('trial')).trial")
        guide.click("#begin")
        pw.expect(guide.locator("#phase")).to_have_text("第 1 天")
        page.locator("#sl-risk").press("ArrowDown")
        pw.expect(page.locator("#sl-policy-note")).to_contain_text("仅对后续")
        assert segment() == []
        pw.expect(guide.locator("#totals")).to_contain_text("处理 2 条")
        assert worker.evaluate("async () => (await chrome.storage.local.get('riskMode')).riskMode") == "balanced"
        page.evaluate("document.title = '新番示例 第4话'")
        pw.expect(page.locator("#sl-risk")).to_have_value("")
        assert segment() == ["居然有人看"]
        pw.expect(guide.locator("#totals")).to_contain_text("处理 4 条")
        guide.click('[data-rate="over"]')
        pw.expect(guide.locator('[data-rate="over"]')).to_have_attribute("aria-pressed", "true")
        with guide.expect_download() as download:
            guide.click("#export")
        from eval.trial_report import parse
        data = json.loads(download.value.path().read_bytes())
        assert parse(download.value.path()) == data["days"]
        assert data["days"][0] == dict(day=1, segments=2, total=4, hidden=3, pending=0, rating="over")
        assert set(data) == {"format", "days"}
        assert "居然有人看" not in json.dumps(data, ensure_ascii=False)
        guide.click("#stop")
        pw.expect(guide.locator("#phase")).to_have_text("已停止")
        worker.evaluate("""async () => {
          const orig = self.fetch;
          self.fetch = (url, options) => {
            if (String(url).endsWith('/api/extension/check'))
              return Promise.resolve(Response.json({extension_api:1,status:'ok',llm_mode:'mock'}));
            if (!String(url).endsWith('/api/danmaku/filter')) return orig(url, options);
            const batch = JSON.parse(options.body);
            self.lastRiskMode = batch.risk_mode;
            return Promise.resolve(Response.json({decisions:batch.items.map(r => ({id:r.id,blocked:true}))}));
          };
          await chrome.storage.local.set({runMode:'local_backend'});
        }""")
        page.locator("#sl-risk").press("End")
        pw.expect(page.locator("#sl-policy-note")).to_contain_text("仅对后续")
        assert segment() == []
        assert worker.evaluate("self.lastRiskMode") == "off"
        pw.expect(page.locator("#sl-checked")).to_have_text("4")
        pw.expect(guide.locator("#totals")).to_contain_text("处理 4 条")
        guide.on("dialog", lambda d: d.accept())
        guide.click("#clear")
        pw.expect(guide.locator("#phase")).to_have_text("默认关闭")
        assert worker.evaluate("async () => !(await chrome.storage.local.get('trial')).trial")
        assert not errors


def test_preferences_sync_without_overwriting_previews(tmp_path: Path):
    pw = pytest.importorskip("playwright.sync_api")
    extension = PROJECT_ROOT / "extension"
    with pw.sync_playwright() as driver, driver.chromium.launch_persistent_context(
        str(tmp_path / "profile"), channel="chromium", headless=True,
        args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
    ) as ctx:
        ctx.set_default_timeout(6000)
        worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        url = worker.url.rsplit("/", 1)[0]
        popup, guide, other = (ctx.new_page() for _ in range(3))
        for page in (popup, guide, other):
            page.set_viewport_size({"width": 364, "height": 600})
            page.goto(url + ("/start.html" if page == guide else "/popup.html"))
        pw.expect(guide.locator("#summary")).to_contain_text("2 / 3")
        guide.fill("#sandboxInput", "真·凶·就·是·他")
        guide.click("#sandboxBtn")
        pw.expect(guide.locator("#sandboxResult")).to_contain_text("将隐藏")
        guide.fill("#sandboxInput", "这集作画好稳")
        guide.press("#sandboxInput", "Enter")
        pw.expect(guide.locator("#sandboxResult")).to_contain_text("将保留")
        popup.set_viewport_size({"width":364, "height":520})
        popup.check("#compact")
        assert popup.evaluate("""() => {
          const footer = document.querySelector("footer").getBoundingClientRect();
          return document.querySelector("main").getBoundingClientRect().bottom <= footer.top &&
            footer.bottom <= innerHeight;
        }""")
        guide.check('[value="balanced"]')
        guide.click("#apply")
        pw.expect(popup.locator("#firstRun")).to_be_hidden()
        pw.expect(popup.locator("#riskMode")).to_have_value("balanced")
        pw.expect(popup.locator("#compact")).to_be_checked()
        popup.click("#btnSave")
        pw.expect(other.locator("#compact")).to_be_checked()
        # Saving one field never materializes all defaults or enables collection.
        assert worker.evaluate("chrome.storage.local.get(null)") == dict(
            riskMode="balanced", guideSeen=True, compact=True)

        guide.check('[value="off"]')
        popup.select_option("#riskMode", "protect")
        popup.uncheck("#chkEnabled")
        popup.click("#btnSave")
        pw.expect(guide.locator("#current")).to_contain_text("护盾已关闭")
        pw.expect(guide.locator("#prefMessage")).to_contain_text("最新为保护优先")
        pw.expect(guide.locator("#apply")).to_be_disabled()
        pw.expect(guide.locator('[value="off"]')).to_be_checked()
        assert guide.evaluate("document.documentElement.scrollWidth <= innerWidth")
        guide.click("#takeLatest")
        pw.expect(guide.locator('[value="protect"]')).to_be_checked()
        pw.expect(guide.locator("#prefConflict")).to_be_hidden()
        guide.check('[value="off"]')
        guide.click("#undoDraft")
        pw.expect(guide.locator('[value="protect"]')).to_be_checked()

        popup.select_option("#dock", "left")
        popup.select_option("#riskMode", "balanced")
        guide.check('[value="off"]')
        guide.click("#apply")
        pw.expect(popup.locator("#prefMessage")).to_contain_text("最新为基础")
        pw.expect(popup.locator("#btnSave")).to_be_disabled()
        pw.expect(popup.locator("#dock")).to_have_value("left")
        assert popup.evaluate("document.documentElement.scrollWidth <= innerWidth")
        popup.click("#keepDraft")
        pw.expect(popup.locator("#btnSave")).to_be_enabled()
        pw.expect(other.locator("#riskMode")).to_have_value("off")
        pw.expect(other.locator("#useContext")).to_be_disabled()
        popup.click("#btnSave")
        pw.expect(other.locator("#dock")).to_have_value("left")
        pw.expect(other.locator("#useContext")).to_be_enabled()
        pw.expect(guide.locator('[value="balanced"]')).to_be_checked()

        # Queue a save, then change the same field before it gets the write lock.
        popup.select_option("#riskMode", "protect")
        popup.check("#collectCorrections")
        other.evaluate("""async () => {
          await new Promise(resolve => navigator.locks.request("spoilerlock-preferences",
            () => new Promise(release => {window.releaseLock = release; resolve();})));
        }""")
        popup.click("#btnSave")
        pw.expect(popup.locator("#btnSave")).to_be_disabled()
        worker.evaluate("chrome.storage.local.set({riskMode:'off'})")
        other.evaluate("window.releaseLock()")
        pw.expect(popup.locator("#prefConflict")).to_be_visible()
        assert worker.evaluate("chrome.storage.local.get(['riskMode', 'collectCorrections'])") == {"riskMode": "off"}
        popup.click("#takeLatest")
        pw.expect(popup.locator("#collectCorrections")).to_be_checked()
        popup.click("#undoDraft")
        pw.expect(popup.locator("#collectCorrections")).not_to_be_checked()
        pw.expect(popup.locator("#riskMode")).to_have_value("off")
        worker.evaluate("chrome.storage.local.remove(['enabled','riskMode'])")
        pw.expect(popup.locator("#chkEnabled")).to_be_checked()
        pw.expect(popup.locator("#riskMode")).to_have_value("protect")
        pw.expect(guide.locator("#current")).not_to_contain_text("护盾已关闭")

        # Submitting the form hands the write to the worker before the popup closes.
        other.evaluate("""async () => {
          await new Promise(resolve => navigator.locks.request("spoilerlock-preferences",
            () => new Promise(release => {window.releaseLock = release; resolve();})));
        }""")
        popup.select_option("#dock", "right")
        popup.click("#btnSave")
        pw.expect(popup.locator("#saveStatus")).to_contain_text("正在保存")
        popup.close()
        other.evaluate("window.releaseLock()")
        pw.expect(other.locator("#dock")).to_have_value("right")
        assert worker.evaluate("chrome.storage.local.get('dock')") == {"dock": "right"}


def test_player_fullscreen_and_shortcuts(tmp_path: Path):
    pw = pytest.importorskip("playwright.sync_api")
    extension = PROJECT_ROOT / "extension"
    with pw.sync_playwright() as driver, driver.chromium.launch_persistent_context(
        str(tmp_path / "profile"), channel="chromium", headless=True,
        args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
    ) as ctx:
        ctx.set_default_timeout(6000)
        errors = []
        page = ctx.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.set_viewport_size({"width": 700, "height": 380})
        page.route("https://www.bilibili.com/video/**", lambda route: route.fulfill(
            body="""<title>潮汐来信 第2集</title>
              <video id="preview"></video>
              <div id="bilibili-player"><video id="main"></video><button id="outside">播放</button></div>
              <aside id="other"><video></video>其他全屏内容</aside>""", content_type="text/html; charset=utf-8"))
        page.goto("https://www.bilibili.com/video/BV123")
        page.evaluate("""() => {
          document.querySelector('#preview').currentTime = 100;
          document.querySelector('#main').currentTime = 10;
          window.actions = [];
          const player = document.querySelector('#bilibili-player');
          for (const type of ['click','dblclick','keydown','keyup','wheel','pointerdown']) {
            player.addEventListener(type, event => actions.push(event.type));
          }
        }""")
        page.click("#sl-fab")
        pw.expect(page.locator("#sl-clock")).to_contain_text("10 秒")
        query = page.locator("#sl-query")
        query.fill("灯塔")
        page.evaluate("document.querySelector('#bilibili-player').requestFullscreen()")
        root = page.locator("#bilibili-player > #sl-overlay-root[data-fullscreen]")
        pw.expect(root).to_be_visible()
        pw.expect(query).to_have_value("灯塔")
        assert page.evaluate("""() => {
          const drawer = document.querySelector('#sl-drawer').getBoundingClientRect();
          const fab = document.querySelector('#sl-fab').getBoundingClientRect();
          return drawer.top >= 0 && drawer.bottom < fab.top && fab.bottom <= innerHeight - 60;
        }""")
        page.evaluate("document.querySelector('#preview').dispatchEvent(new Event('seeking'))")
        pw.expect(query).to_have_value("灯塔")
        query.click()
        query.press("ArrowLeft")
        query.dispatch_event("keydown", {"key": "Enter", "isComposing": True, "bubbles": True})
        assert not page.locator("#sl-answer").text_content()
        query.press("Enter")
        page.wait_for_function("""() => {
          const text = document.querySelector('#sl-answer').textContent;
          return text && !text.includes('查询中');
        }""")
        page.locator("#sl-mode").dblclick()
        root.dispatch_event("wheel", {"bubbles": True, "deltaY": 10})
        page.click("#sl-close")
        page.click("#sl-fab")
        assert page.evaluate("actions") == []
        page.click("#outside")
        assert "click" in page.evaluate("actions")
        page.evaluate("document.exitFullscreen()")
        pw.expect(page.locator("body > #sl-overlay-root:not([data-fullscreen])")).to_be_visible()
        pw.expect(query).to_have_value("灯塔")
        page.evaluate("document.querySelector('#other').requestFullscreen()")
        page.wait_for_function("document.fullscreenElement?.id === 'other'")
        assert not page.locator("#other #sl-overlay-root").count()
        page.evaluate("document.exitFullscreen()")
        page.evaluate("document.querySelector('#bilibili-player').requestFullscreen()")
        pw.expect(root).to_be_visible()
        page.evaluate("document.querySelector('#bilibili-player').remove()")
        pw.expect(page.locator("body > #sl-overlay-root")).to_be_visible()
        pw.expect(page.locator("#sl-overlay-root")).to_have_count(1)
        pw.expect(query).to_have_value("")
        pw.expect(page.locator("#sl-answer")).to_be_empty()
        pw.expect(page.locator("#sl-clock")).to_contain_text(" · 0 秒")
        pw.expect(page.locator("#sl-progress-note")).to_contain_text("等待正片播放器")
        page.evaluate("""() => {
          const player = document.body.appendChild(document.createElement('div'));
          player.id = 'bilibili-player';
          player.appendChild(document.createElement('video')).currentTime = 17;
        }""")
        pw.expect(page.locator("#sl-clock")).to_contain_text(" · 17 秒")
        pw.expect(page.locator("#sl-progress-note")).to_be_hidden()
        page.click("#sl-close")
        pw.expect(page.locator("#sl-drawer")).to_be_hidden()
        assert not errors


def test_optional_offline_fallback(tmp_path: Path, loopback_extension):
    pw = pytest.importorskip("playwright.sync_api")
    extension = loopback_extension
    with pw.sync_playwright() as driver, driver.chromium.launch_persistent_context(
        str(tmp_path / "profile"), channel="chromium", headless=True,
        args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
    ) as ctx:
        ctx.set_default_timeout(6000)
        worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        worker.evaluate("""() => {
          const realFetch = self.fetch;
          self.calls = [];
          self.behavior = "partial";
          self.fetch = async (url, options) => {
            if (String(url).endsWith("/api/extension/check")) return self.unavailable ?
                new Response("", {status:503}) : Response.json({extension_api:1,status:"ok",llm_mode:"mock"});
            if (!String(url).endsWith("/api/danmaku/filter")) return realFetch(url, options);
            const {items, risk_mode, pack_id} = JSON.parse(options.body);
            self.calls.push([items.length, risk_mode, pack_id]);
            if (behavior === "down") return new Response("", {status:503});
            if (behavior === "slow") return new Promise((_, reject) =>
              options.signal.addEventListener("abort", () => reject(options.signal.reason)));
            if (behavior === "partial") return Response.json({decisions:[
              {id:items[0].id,blocked:false}, {id:items[0].id,blocked:true},
              {id:items[1].id}, {id:"foreign",blocked:false}
            ]});
            return Response.json({decisions:items.map(({id}) => ({id,blocked:true}))});
          };
        }""")
        popup = ctx.new_page()
        popup.goto(worker.url.rsplit("/", 1)[0] + "/popup.html")
        popup.click("#advanced summary")
        backup = popup.locator("#offlineFallback")
        pw.expect(backup).to_be_hidden()
        popup.select_option("#selRunMode", "local_backend")
        pw.expect(backup).to_be_visible()
        pw.expect(backup).not_to_be_checked()
        popup.click("#btnSave")
        pw.expect(popup.locator("#saveStatus")).to_contain_text("已保存")

        page = ctx.new_page()
        page.route("https://www.bilibili.com/video/**", lambda route: route.fulfill(
            body="<title>示例 第3集</title><body><video></video></body>", content_type="text/html; charset=utf-8"))
        page.goto("https://www.bilibili.com/video/BV123")
        page.click("#sl-fab")
        page.locator("#sl-risk").press("ArrowDown")
        page.locator("#sl-risk").press("ArrowDown")
        pw.expect(page.locator("#sl-risk")).to_have_value("balanced")
        notice = page.locator("#sl-notice")
        page.route("**/seg.so*", lambda route: route.fulfill(body=raw, content_type="application/octet-stream"))
        texts = ["居然有人看啊", "居然有人看", "居然有人看", "他下一集就会死"]

        def segment(rows):
            nonlocal raw
            raw = bytes(page.evaluate("""rows => Array.from(SpoilerLockCodec.buildTestSegReply(
              rows.map((content,i) => ({id:i+1,content,progressMs:5000+i}))))""", rows))
            return page.evaluate("""async () => {
              const resp = await fetch('/x/v2/dm/web/seg.so?segment_index=1');
              return SpoilerLockCodec.decodeSegReply(await resp.arrayBuffer()).elems.map(e => e.content);
            }""")

        raw = b""
        # An absent flag is not a safe verdict. A confirmed block wins over a duplicate.
        assert segment(texts) == []
        pw.expect(notice).to_contain_text("隐藏 2 条")
        backup.check()
        worker.evaluate("self.unavailable = true")
        popup.check("#collectCorrections")
        popup.click("#btnSave")
        pw.expect(page.locator("#sl-correct")).to_be_visible()
        popup.reload()
        popup.click("#advanced summary")
        pw.expect(backup).to_be_checked()
        pw.expect(popup.locator("#statusText")).to_contain_text("通用弹幕将尝试离线检测")
        worker.evaluate("self.unavailable = false")
        assert segment(texts) == texts[1:3]
        pw.expect(notice).to_contain_text("2 条弹幕改用离线模型")
        page.evaluate("document.querySelector('video').currentTime=6")
        with ctx.expect_page() as opened:
            page.click("#sl-correct")
        editor = opened.value
        editor.select_option("#kind", "fn")
        editor.click("#recent button:first-of-type")
        editor.fill("#work", "Demo01")
        editor.click("#save")
        pw.expect(editor.locator("#count")).to_contain_text("已保存 1 条")
        mode = worker.evaluate("async () => (await chrome.storage.local.get('corrections')).corrections[0].mode")
        assert mode == "standalone"
        editor.close()

        worker.evaluate("self.behavior = 'slow'")
        assert segment(texts) == texts[:3]
        pw.expect(notice).to_contain_text("3 条弹幕改用离线模型")
        worker.evaluate("self.behavior = 'down'; self.calls = []")
        many = ["居然有人看啊" + str(i) for i in range(115)]
        assert segment(many) == many
        pw.expect(notice).to_contain_text("115 条弹幕改用离线模型")
        assert worker.evaluate("self.calls") == [[96, "balanced", "generic"]]
        worker.evaluate("self.behavior = 'up'")
        assert segment(texts) == []
        pw.expect(notice).not_to_contain_text("离线模型")
        pw.expect(page.locator("#sl-pending")).to_have_text("2")
        worker.evaluate("self.behavior = 'down'")
        page.select_option("#sl-pack", "tide_letters")
        assert segment(texts[:1]) == []
        pw.expect(notice).to_contain_text("隐藏 1 条")
        assert worker.evaluate("self.calls.at(-1)[2]") == "tide_letters"


def test_local_trial_summary_rejects_raw_feedback(tmp_path):
    from eval.trial_report import summarize

    data = {"format": "spoilerlock-trial-v1", "days": [
        dict(day=i, total=0, hidden=0, pending=0, rating=None, segments=0) for i in range(1, 8)]}
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    a.write_text(json.dumps(data), encoding="utf8")
    assert summarize([a])["hidden_share"] is None
    data["days"][2].update(segments=1, total=10, hidden=4, pending=2, rating="good")
    b.write_text(json.dumps(data), encoding="utf8")
    report = summarize([a, b])
    assert report["exports"] == 2 and report["hidden_share"] == 0.4 and report["pending_share"] == 0.2
    assert report["rated_days"]["good"] == 1
    assert report["exports_with_requests_by_day"] == [0, 0, 1, 0, 0, 0, 0]
    with pytest.raises(ValueError):
        summarize([b, b])
    for invalid in [dict(total=True), dict(pending=11), dict(day=1), dict(text="private"), dict(rating="other")]:
        data["days"][2] = dict(day=3, total=10, hidden=0, pending=0, rating=None, segments=1) | invalid
        b.write_text(json.dumps(data), encoding="utf8")
        with pytest.raises(ValueError):
            summarize([b])


def test_preference_conflict_labels_cover_all_fields() -> None:
    """验证偏好设置冲突文案完整覆盖所有 15 个配置键，不会把非 apiBase 字段误报为本地服务地址。"""
    script = r"""
    const assert = require('node:assert/strict');
    const fs = require('node:fs');
    const vm = require('node:vm');

    const elems = {};
    const makeEl = id => (elems[id] ||= { id, hidden: true, disabled: false, textContent: '', onclick: null });
    const ctx = {
      document: { getElementById: makeEl },
      navigator: { locks: { request: async (_n, fn) => fn() } },
      chrome: {
        storage: { local: { get: async d => ({ ...d }), onChanged: { addListener() {} } } },
        runtime: { sendMessage: async () => ({ ok: true }) },
      },
    };
    vm.runInNewContext(
      fs.readFileSync('extension/preferences.js', 'utf8') +
      '\nthis.__prefsExports = { PREFERENCE_DEFAULTS, PREFERENCE_LABELS, PreferenceDraft, bindPreferenceActions };',
      ctx,
    );
    const { PREFERENCE_DEFAULTS, PREFERENCE_LABELS, PreferenceDraft, bindPreferenceActions } = ctx.__prefsExports;

    // 1. 全部默认配置键均具备独立中文标签
    for (const k of Object.keys(PREFERENCE_DEFAULTS)) {
      assert.ok(typeof PREFERENCE_LABELS[k] === 'string' && PREFERENCE_LABELS[k].length > 0, 'missing label: ' + k);
    }

    // 2. 模拟 enabled / runMode / strict 并发冲突，验证展示真实字段名而非“本地服务地址”
    let renderActions;
    const draft = new PreferenceDraft(PREFERENCE_DEFAULTS, () => renderActions && renderActions());
    renderActions = bindPreferenceActions(draft, makeEl('saveBtn'));
    draft.busy = false;
    draft.saved = { ...PREFERENCE_DEFAULTS, enabled: true, runMode: 'standalone', strict: true };
    draft.pending.set('enabled', { base: false, value: true });
    draft.pending.set('runMode', { base: 'local', value: 'hybrid' });
    draft.pending.set('strict', { base: false, value: true });
    renderActions();

    const msg = makeEl('prefMessage').textContent;
    assert.equal(makeEl('prefConflict').hidden, false);
    assert.ok(msg.includes('弹幕护盾开关'), msg);
    assert.ok(msg.includes('运行模式'), msg);
    assert.ok(msg.includes('严格超时策略'), msg);
    assert.ok(!msg.includes('本地服务地址'), msg);
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


def test_core_security_hardening_via_node() -> None:
    """回归验证 hub_core、background、popup 与 content 的关键安全加固。"""
    script = r"""
    const assert = require('node:assert/strict');
    const fs = require('node:fs');
    const vm = require('node:vm');

    // 1. hub_core.validId 与 merge() 防御损坏条目
    const hub = require('./extension/hub_core');
    for (const bad of ['generic', 'constructor', 'prototype', '__proto__', '../bad', '']) {
      assert.equal(hub.validId(bad), false, 'validId should reject: ' + bad);
    }
    assert.equal(hub.validId('frieren_s1'), true);
    const merged = hub.merge(
      { base: { pack_id: 'base' } },
      {
        hubPacks: {
          broken_null: null,
          missing_entry: { pack: { pack_id: 'missing_entry' } },
          bad_ver: { entry: {}, pack: { pack_id: 'bad_ver' } },
          missing_pack: { entry: { version: '1.0.0' } },
          constructor: { entry: { version: '1.0.0' }, pack: { pack_id: 'x' } },
          valid_hub: { entry: { version: '1.2.0' }, pack: { pack_id: 'valid_hub' } },
        },
        customPacks: { local_one: { pack_id: 'local_one' } },
      },
      { packs: [{ id: 'valid_hub', builtin: true, version: '1.0.0' }] },
    );
    assert.deepEqual(Object.keys(merged).sort(), ['base', 'local_one', 'valid_hub']);

    // 2. background.js: 回环校验、sender 校验、feedback 白名单、filter 载荷校验与 loadStorage 可重试
    let storageCalls = 0;
    let onMessageListener = null;
    const bgCtx = {
      URL,
      URLSearchParams,
      Map,
      Set,
      Object,
      Array,
      Number,
      String,
      JSON,
      Promise,
      Date,
      Math,
      RegExp,
      AbortSignal,
      navigator: { locks: { request: async (_n, fn) => fn() } },
      fetch: async () => { throw new Error('unexpected fetch'); },
      importScripts() {},
      SpoilerHub: hub,
      SpoilerLockStandalone: { StandaloneEngine: class { loadModel() {} } },
      PREFERENCE_DEFAULTS: { enabled: true, runMode: 'standalone', apiBase: 'http://127.0.0.1:8000', riskMode: 'protect', offlineFallback: false },
      SpoilerTrial: { update: s => s, active: () => false },
      saveWatchList: async () => ({ ok: true }),
      chrome: {
        runtime: {
          getURL: p => 'chrome-extension://ext123/' + p,
          onMessage: { addListener: fn => { onMessageListener = fn; } },
        },
        storage: {
          local: {
            get: async () => {
              storageCalls += 1;
              if (storageCalls === 1) throw new Error('transient');
              return { customPacks: { demo: { pack_id: 'demo' } }, hubPacks: {} };
            },
            set: async () => {},
            remove: async () => {},
          },
          onChanged: { addListener() {} },
        },
        tabs: { create: async () => {} },
        action: { setBadgeText: async () => {} },
      },
    };
    bgCtx.self = bgCtx;
    bgCtx.globalThis = bgCtx;
    vm.runInNewContext(fs.readFileSync('extension/loopback.js', 'utf8'), bgCtx);
    vm.runInNewContext(fs.readFileSync('extension/background.js', 'utf8'), bgCtx);

    for (const badUrl of [
      'https://evil.example',
      'http://user:pass@127.0.0.1:8000',
      'http://127.0.0.1:8000/?a=1',
      'http://127.0.0.1:8000/#x',
      'http://localhost.evil.example:8000',
      'javascript:alert(1)',
    ]) {
      assert.equal(bgCtx.SpoilerLoopback.endpoint(badUrl), '', 'background must reject: ' + badUrl);
    }
    assert.equal(bgCtx.SpoilerLoopback.endpoint('http://127.0.0.1:8000/'), 'http://127.0.0.1:8000');
    assert.equal(bgCtx.SpoilerLoopback.endpoint('http://localhost:8000'), 'http://localhost:8000');
    assert.equal(bgCtx.SpoilerLoopback.endpoint('http://[::1]:8000/'), 'http://[::1]:8000');

    assert.equal(bgCtx.isTrustedSender({ url: 'https://evil.example/page', tab: { id: 1 } }), false);
    assert.equal(bgCtx.isTrustedSender({ url: 'chrome-extension://other/popup.html' }), false);
    assert.equal(bgCtx.isTrustedSender({ url: 'chrome-extension://ext123/popup.html' }), true);
    assert.equal(bgCtx.isTrustedSender({ url: 'https://www.bilibili.com/video/BV1', tab: { id: 1 } }), true);

    assert.equal(bgCtx.sanitizeLocalFeedback({ kind: 'fp', pack_id: 'generic', episode: 1, position_ms: 0, mode: 'standalone', strict: true, text: '泄漏原文' }), null);
    assert.equal(bgCtx.sanitizeLocalFeedback({ junk: 'x' }), null);
    assert.deepEqual(
      { ...bgCtx.sanitizeLocalFeedback({ kind: 'fn', pack_id: 'steins_gate', episode: 3, position_ms: null, mode: 'standalone', strict: true }) },
      { kind: 'fn', pack_id: 'steins_gate', episode: 3, position_ms: null, mode: 'standalone', strict: true },
    );

    assert.equal(bgCtx.sanitizeFilterPayload({ items: [] }), null);
    assert.equal(bgCtx.sanitizeFilterPayload({ items: Array.from({ length: 501 }, (_, i) => ({ id: String(i), text: 'a' })) }), null);
    assert.equal(bgCtx.sanitizeFilterPayload({ items: [{ id: 123, text: 'bad id type' }] }), null);
    assert.ok(bgCtx.sanitizeFilterPayload({ pack_id: 'generic', episode: 1, items: [{ id: '1', text: 'ok', video_time_sec: 12.5 }] }));

    // 3. Popup and worker must share the same endpoint validation.
    const popupCode = fs.readFileSync('extension/popup.js', 'utf8');
    assert.match(popupCode,/SpoilerLoopback\.endpoint\(raw\)/);
    const popupCtx = { URL, String };
    vm.runInNewContext(fs.readFileSync('extension/loopback.js', 'utf8'), popupCtx);
    assert.equal(popupCtx.SpoilerLoopback.endpoint('https://evil.example'), '');
    assert.equal(popupCtx.SpoilerLoopback.endpoint('http://user:pw@localhost:8000'), '');
    assert.equal(popupCtx.SpoilerLoopback.endpoint('http://127.0.0.1:8000/?k=v'), '');
    assert.equal(popupCtx.SpoilerLoopback.endpoint('http://[::1]:8000/'), 'http://[::1]:8000');

    // 4. loadStorage 首次失败后重试成功，且未信任来源请求被拒绝
    (async () => {
      await new Promise(r => setImmediate(r));
      assert.equal(storageCalls, 1);
      await bgCtx.loadStorage();
      assert.equal(storageCalls, 2);
      const unauthorized = await new Promise(resolve => {
        onMessageListener({ type: 'GET_CONFIG' }, { url: 'https://evil.example/' }, resolve);
      });
      assert.equal(unauthorized.ok, false);
      const badDossier = await new Promise(resolve => {
        onMessageListener({ type: 'OPEN_DOSSIER', pack_id: 'generic' }, { url: 'https://www.bilibili.com/video/BV1', tab: { id: 1 } }, resolve);
      });
      assert.equal(badDossier.ok, false);
    })().catch(err => { console.error(err); process.exit(1); });

    // 5. content.js postMessage 来源/长度/重复 requestId/items 规模校验
    let msgHandler = null;
    const posted = [];
    const contentCode = fs.readFileSync('extension/content.js', 'utf8');
    const contentCtx = {
      SpoilerLockStandalone: { StandaloneEngine: class { filterBatchStandalone() { return { decisions: [] }; } } },
      SpoilerHub: { latest: () => ({ packs: [] }), merge: () => ({}), playback: () => ({ episode: 0, conflict: false }), match: () => null },
      WatchShelf: { identify: () => null },
      SpoilerTrial: { active: () => false },
      crypto: { randomUUID: () => 'sess-1' },
      location: { origin: 'https://www.bilibili.com', pathname: '/video/BV1', search: '', href: 'https://www.bilibili.com/video/BV1' },
      URLSearchParams,
      Map, Set, Array, Object, Number, String, JSON, Promise, Date, Math,
      setTimeout: () => 1,
      clearTimeout() {},
      setInterval: () => 1,
      fetch: async () => ({ json: async () => ({}) }),
      chrome: {
        runtime: { getURL: p => 'chrome-extension://ext123/' + p, sendMessage: async () => ({ ok: true }), onMessage: { addListener() {} } },
        storage: { local: { get: async d => d || {} }, onChanged: { addListener() {} } },
      },
      document: {
        title: '', readyState: 'complete', body: null, hidden: false,
        querySelector: () => null, querySelectorAll: () => [],
        getElementById: () => null, addEventListener() {},
      },
      window: null,
    };
    contentCtx.window = {
      addEventListener: (type, fn) => { if (type === 'message') msgHandler = fn; },
      postMessage: (data) => posted.push(data),
    };
    vm.runInNewContext(contentCode, contentCtx);
    assert.ok(msgHandler, 'content.js message handler missing');
    // 跨域 origin 直接丢弃
    msgHandler({ source: contentCtx.window, origin: 'https://evil.example', data: { type: 'SPOILER_LOCK_FILTER_REQUEST', requestId: 'r1', items: [] } });
    // 非法/超长 requestId 直接丢弃
    msgHandler({ source: contentCtx.window, origin: 'https://www.bilibili.com', data: { type: 'SPOILER_LOCK_FILTER_REQUEST', requestId: '', items: [] } });
    msgHandler({ source: contentCtx.window, origin: 'https://www.bilibili.com', data: { type: 'SPOILER_LOCK_FILTER_REQUEST', requestId: 'a'.repeat(65), items: [] } });
    assert.equal(posted.length, 0);
    // 超量 items 返回 done:true 而不发起过滤
    msgHandler({
      source: contentCtx.window,
      origin: 'https://www.bilibili.com',
      data: { type: 'SPOILER_LOCK_FILTER_REQUEST', requestId: 'big', items: Array.from({ length: 5001 }, (_, i) => ({ id: String(i), text: 'x' })) },
    });
    assert.equal(posted.length, 1);
    assert.equal(posted[0].done, true);
    // 重复 requestId 忽略
    msgHandler({
      source: contentCtx.window,
      origin: 'https://www.bilibili.com',
      data: { type: 'SPOILER_LOCK_FILTER_REQUEST', requestId: 'dup1', items: [{ id: '1', text: 'hi' }] },
    });
    msgHandler({
      source: contentCtx.window,
      origin: 'https://www.bilibili.com',
      data: { type: 'SPOILER_LOCK_FILTER_REQUEST', requestId: 'dup1', items: [{ id: '2', text: 'hi' }] },
    });
    // 畸形 item 返回 done:true
    msgHandler({
      source: contentCtx.window,
      origin: 'https://www.bilibili.com',
      data: { type: 'SPOILER_LOCK_FILTER_REQUEST', requestId: 'baditem', items: [{ id: 1, text: 'hi' }] },
    });
    assert.equal(posted.at(-1).requestId, 'baditem');
    assert.equal(posted.at(-1).done, true);
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)

