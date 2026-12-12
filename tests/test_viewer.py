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


def test_guide_and_tab_preferences(tmp_path: Path):
    pw = pytest.importorskip("playwright.sync_api")
    extension = PROJECT_ROOT / "extension"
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
        pw.expect(popup.locator("#saveStatus")).to_contain_text("保存")
        with ctx.expect_page() as opened:
            popup.click("#firstRun")
        guide = opened.value
        pw.expect(guide.locator("#summary")).to_contain_text("2 / 3")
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
