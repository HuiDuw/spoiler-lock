"""真实 Chromium + MV3，所有页面和 seg.so 响应均使用本地夹具。"""

import json
import statistics
import os
from pathlib import Path

import pytest

from spoiler_lock.config import PROJECT_ROOT


def test_mv3_player(tmp_path: Path, loopback_extension) -> None:
    playwright = pytest.importorskip("playwright.sync_api")
    extension = loopback_extension
    with playwright.sync_playwright() as pw:
        with pw.chromium.launch_persistent_context(
            str(tmp_path / "profile"),
            channel="chromium",
            headless=True,
            args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
        ) as context:
            context.set_default_timeout(6000)
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            body = b""

            def respond(route):
                if "/x/v2/dm/web/seg.so" in route.request.url:
                    route.fulfill(body=body, content_type="application/octet-stream")
                elif "/bangumi/play/" in route.request.url:
                    route.fulfill(body="<title>魔法少女小圆 第2话</title><body></body>", content_type="text/html; charset=utf-8")
                else:
                    route.abort()

            context.route("https://**/*", respond)
            page.goto("https://www.bilibili.com/bangumi/play/ep111")
            page.locator("#sl-fab").click()
            assert "魔法少女小圆" in page.title()
            page.wait_for_function("document.querySelector('#sl-mode').textContent.includes('正在播放')")
            page.wait_for_function("document.querySelector('#sl-episode').value === '1'")
            worker = context.service_workers[0] if context.service_workers else context.wait_for_event("serviceworker")

            def settings(**kwargs):
                worker.evaluate("v => chrome.storage.local.set(v)", kwargs)

            def segment(texts, xhr=False, times=None):
                nonlocal body
                body = bytes(page.evaluate("""([texts,times]) => Array.from(SpoilerLockCodec.buildTestSegReply(
                    texts.map((content, i) => ({id: i+1, progressMs:times?.[i] ?? i*100, content}))))""", [texts,times]))
                return page.evaluate("""async xhr => {
                  const url = '/x/v2/dm/web/seg.so?segment_index=1';
                  const decode = bytes => SpoilerLockCodec.decodeSegReply(bytes).elems.map(e => e.content);
                  if (!xhr) return decode(await (await fetch(new URL(url, location.href))).arrayBuffer());
                  return new Promise((resolve, reject) => {
                    const req = new XMLHttpRequest(), events = [];
                    req.onreadystatechange = () => { if (req.readyState === 4) events.push(decode(req.response)); };
                    req.open('GET', url);
                    req.responseType = 'arraybuffer';
                    req.addEventListener('load', () => events.push(decode(req.response)));
                    req.onloadend = () => { events.push(decode(req.response)); resolve(events); };
                    req.onerror = reject;
                    req.send();
                  });
                }""", xhr)

            def benchmark(name, texts, expected):
                # Pre-encode once. Neither Playwright's byte-array marshalling nor
                # assertion decoding belongs in the player's response latency.
                assert segment(texts) == expected
                samples = page.evaluate("""async expected => {
                  const samples = [];
                  for (let i=0; i<20; i++) {
                    const start = performance.now();
                    const response = await fetch('/x/v2/dm/web/seg.so?segment_index=1');
                    const bytes = await response.arrayBuffer();
                    samples.push(performance.now() - start);
                    const kept = SpoilerLockCodec.decodeSegReply(bytes).elems.map(e => e.content);
                    if (kept.length !== expected.length || kept.some((v,i) => v !== expected[i])) {
                      throw new Error('Filtered output changed during benchmark');
                    }
                  }
                  return samples;
                }""", expected)
                print(f"{name} MV3 {len(texts)} 条 20 次 p50={statistics.median(samples):.1f}ms "
                      f"p95={sorted(samples)[18]:.1f}ms")

            assert segment(["圆神", "哈哈哈", "圆神"]) == ["哈哈哈"]
            assert segment(["圆神", "哈哈哈"], xhr=True) == [["哈哈哈"]] * 3
            assert "圆神" not in page.locator("#sl-drawer").inner_text()
            page.locator("#sl-episode").fill("12")
            page.locator("#sl-episode").press("Tab")
            assert segment(["圆神"]) == ["圆神"]
            page.evaluate("history.pushState({}, '', '/bangumi/play/ep123'); document.title='魔法少女小圆'")
            assert segment(["圆神"]) == []
            page.wait_for_function("document.querySelector('#sl-episode').value === '0'")
            assert not page.locator("#sl-qa").is_visible()

            page.evaluate("""() => {
                const v = document.body.appendChild(document.createElement("video"));
                v.playbackRate = 2; v.currentTime = 70;
                document.title = "潮汐来信 第2集";
            }""")
            page.wait_for_function("document.querySelector('#sl-clock').textContent.includes('70 秒')")
            assert segment(["海图"] * 3, times=[64999,65000,65001]) == ["海图"] * 2
            assert segment(["那封信来自灯塔"] * 2, times=[16799,16800]) == ["那封信来自灯塔"]
            assert segment(["海·图"] * 2, times=[64999,65000], xhr=True) == [["海·图"]] * 3
            page.click("#sl-fn")
            page.wait_for_function("document.querySelector('#sl-feedback').textContent.includes('已记录')")
            rows = worker.evaluate("async () => (await chrome.storage.local.get('feedback')).feedback")
            assert rows == [dict(kind="fn", pack_id="tide_letters", episode=2, position_ms=70000,
                                 mode="standalone", strict=True)]
            page.fill("#sl-query", "海图")
            page.evaluate("""() => {
                const v = document.querySelector('video'); v.currentTime = 2;
                v.dispatchEvent(new Event('seeking'));
            }""")
            assert not page.input_value("#sl-query")
            assert segment(["海图"] * 2, times=[64000,65000], xhr=True) == [["海图"]] * 3
            page.evaluate("document.title='潮汐来信 第二季 第2话'")
            assert segment(["海图"]) == ["海图"]
            page.evaluate("document.title='命运石之门 第6话'")
            page.wait_for_function("document.querySelector('#sl-episode').value === '5'")
            examples = json.loads((PROJECT_ROOT / "eval/danmaku_cases.json").read_text(encoding="utf-8"))
            dense = [examples[i % len(examples)]["text"] for i in range(500)]
            assert len(segment(dense)) == 188
            if os.getenv("SPOILER_BENCH"):
                expected = segment(dense)
                for size in (500, 2000):
                    benchmark("Pack", dense * (size // 500), expected * (size // 500))
            page.evaluate("document.title='Re:从零开始的异世界生活 第2话'")
            page.wait_for_function("document.querySelector('#sl-mode').textContent.includes('异世界')")
            assert segment(["鬼族", "哈哈哈"]) == ["哈哈哈"]
            page.evaluate("document.title='新番示例 第3话'")
            page.wait_for_function("document.querySelector('#sl-mode').textContent.includes('通用')")
            page.locator("#sl-pack").select_option("madoka_magica")
            assert segment(["圆神"]) == []
            page.locator("#sl-pack").select_option("")
            assert segment(["哈哈哈", "原作党笑而不语", "他下一集就会死", "圆神"]) == ["哈哈哈", "圆神"]
            assert segment(["下寄小白会亖", "划重点，这支笔能救主角一命", "下集几点更新呀"]) == ["下集几点更新呀"]
            assert segment(["三刷才明白这里的用意", "哈哈哈"] * 250) == ["哈哈哈"] * 250
            # The same phrases are often sent at different timestamps. Generic
            # episode-only filtering may reuse decisions, but must keep all copies.
            repeated = ["这段翻译怪怪的", "这集好燃", "第八集队长退场", "哈哈哈"]
            assert segment(repeated * 8) == ["这集好燃", "哈哈哈"] * 8
            if os.getenv("SPOILER_BENCH"):
                for size in (500, 2000):
                    benchmark("Generic", repeated * (size // 4), ["这集好燃", "哈哈哈"] * (size // 4))
            # Verify popup persistence and both the L1 and worker review paths.
            popup = context.new_page()
            popup.goto(worker.url.rsplit("/", 1)[0] + "/popup.html")
            playwright.expect(popup.locator("#riskMode")).to_have_value("protect")
            probe = ["记住雨伞", "记住这扇窗", "这段翻译怪怪的", "他下一集就会死"]
            assert segment(probe) == []
            for mode, kept in [("balanced", [probe[2]]), ("off", probe[:2]), ("protect", [])]:
                popup.select_option("#riskMode", mode)
                popup.click("#btnSave")
                playwright.expect(popup.locator("#saveStatus")).to_contain_text("已保存")
                assert worker.evaluate("async () => (await chrome.storage.local.get('riskMode')).riskMode") == mode
                popup.reload()
                playwright.expect(popup.locator("#riskMode")).to_have_value(mode)
                assert segment(probe) == kept
            # One prefetched segment, deliberately out of chronological order.
            texts = ["他回来了", "下一集", "他回来了", "第八集队长退场"]
            times = [15000, 12000, 11000, 23000]
            assert segment(texts, times=times).count("他回来了") == 2
            assert "第八集队长退场" not in segment(texts, times=times)
            popup.check("#useHistory")
            popup.click("#btnSave")
            playwright.expect(popup.locator("#saveStatus")).to_contain_text("已保存")
            assert worker.evaluate("async () => (await chrome.storage.local.get('useHistory')).useHistory === true")
            assert segment(texts, times=times).count("他回来了") == 1
            assert "第八集队长退场" not in segment(texts, times=times)
            popup.uncheck("#useContext")
            playwright.expect(popup.locator("#useHistory")).to_be_disabled()
            popup.click("#btnSave")
            playwright.expect(popup.locator("#saveStatus")).to_contain_text("已保存")
            assert worker.evaluate("async () => (await chrome.storage.local.get('useContext')).useContext === false")
            assert segment(texts, times=times).count("他回来了") == 2
            assert "第八集队长退场" in segment(texts, times=times)
            # No capture before opt-in. Only reviewed, already played rows leave tab memory.
            assert not page.is_visible("#sl-correct")
            popup.check("#collectCorrections")
            popup.click("#btnSave")
            page.wait_for_selector("#sl-correct")
            page.evaluate("document.querySelector('video').currentTime = 60")
            # Reuse the generic model verdict, never the first copy's time.
            assert segment(["记住雨伞", "记住雨伞", "哈哈哈", "他下一集就会死", "记住这扇窗"],
                           times=[10000, 54000, 57000, 60001, 29999]) == ["哈哈哈"]
            with context.expect_page() as opened:
                page.click("#sl-correct")
            editor = opened.value
            playwright.expect(editor.locator("#recent button")).to_have_count(1)
            assert "记住雨伞" not in editor.content()
            editor.click("#recent button")
            playwright.expect(editor.locator("#text")).to_contain_text("记住雨伞")
            assert worker.evaluate("async () => !(await chrome.storage.local.get('corrections')).corrections")
            editor.fill("#work", "Demo01")
            editor.click("#save")
            playwright.expect(editor.locator("#count")).to_contain_text("已保存 1 条")
            editor.select_option("#kind", "fn")
            editor.click("#recent button")
            playwright.expect(editor.locator("#text")).to_contain_text("哈哈哈")
            editor.click("#save")
            playwright.expect(editor.locator("#count")).to_contain_text("已保存 2 条")
            editor.on("dialog", lambda d: d.accept())
            with editor.expect_download() as download:
                editor.click("#export")
            exported = json.loads(download.value.path().read_bytes())
            assert exported["format"] == "spoilerlock-corrections-v1"
            assert exported["rows"] == [dict(kind=k, text=t, work="Demo01", episode=3,
                                            position_ms=at, mode="standalone", risk_mode="protect")
                                        for k, t, at in [("fp", "记住雨伞", 54000), ("fn", "哈哈哈", 57000)]]
            editor.locator("#saved .remove").first.click()
            playwright.expect(editor.locator("#count")).to_contain_text("已保存 1 条")
            editor.click("#clear")
            playwright.expect(editor.locator("#count")).to_contain_text("已保存 0 条")
            page.evaluate("document.querySelector('video').currentTime = 1")
            editor.click("#refresh")
            playwright.expect(editor.locator("#recent button")).to_have_count(0)
            editor.close()
            settings(collectCorrections=False)
            popup.close()
            # Simulate an unresponsive inference worker after the synchronous policy pass.
            worker.evaluate("""() => {
              const realFetch = self.fetch;
              self.fetch = (url, ...args) => String(url).endsWith('/api/extension/check')
                ? Promise.resolve(Response.json({extension_api:1,status:'ok',llm_mode:'mock'}))
                : String(url).endsWith('/api/danmaku/filter')
                ? new Promise(resolve => setTimeout(() => resolve(Response.json({decisions:[]})), 1600))
                : realFetch(url, ...args);
            }""")
            settings(runMode="local_backend")
            mixed = ["原作党笑而不语", "哈哈哈", "三刷才明白这里的用意"]
            assert segment(mixed) == ["哈哈哈"]
            page.wait_for_function("document.querySelector('#sl-notice').textContent.includes('未完成')")
            settings(strict=False)
            assert segment(mixed) == mixed[1:]
            settings(enabled=False)
            page.wait_for_function("document.querySelector('#sl-fab').textContent.includes('关闭')")
            assert segment(mixed) == mixed
            assert not errors


def test_dashboard_without_packs(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from spoiler_lock.config import Settings
    from spoiler_lock.server.app import create_app

    playwright = pytest.importorskip("playwright.sync_api")
    cfg = Settings(db_path=str(tmp_path / "dashboard.db"), packs_dir=str(tmp_path / "no-packs"))
    with TestClient(create_app(cfg)) as client, playwright.sync_playwright() as pw:
        with pw.chromium.launch(channel="chromium", headless=True) as browser:
            page = browser.new_page()
            page.set_default_timeout(6000)
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))

            def respond(route):
                request = route.request
                if not request.url.startswith("http://testserver/"):
                    return route.abort()
                response = client.request(request.method, request.url, content=request.post_data_buffer,
                                          headers={"Content-Type": "application/json"})
                route.fulfill(status=response.status_code, body=response.content,
                              content_type=response.headers.get("content-type", "text/plain"))

            page.route("**/*", respond)
            page.goto("http://testserver/")
            page.wait_for_function("document.querySelector('#stTotal').textContent === '3'")
            assert page.locator("#packSelect").input_value() == "generic"
            assert page.locator("#rightTabQa").is_disabled()
            page.locator("#dmCustomInput").fill("原作党笑而不语")
            page.locator("#btnAddDm").click()
            page.wait_for_function("document.querySelector('#stTotal').textContent === '4'")
            assert "原作党笑而不语" not in page.locator("#dmList").inner_text()
            assert "内容已隐藏" in page.locator("#dmList").inner_text()
            assert not errors


def test_player_drawer_qa_recap_episode_rollback_guard_and_copy(tmp_path: Path, loopback_extension) -> None:
    """验证播放页抽屉一键复制无剧透前情提要，以及在途 QA 请求跨集回退丢弃防剧透守卫。"""
    playwright = pytest.importorskip("playwright.sync_api")
    extension = loopback_extension
    with playwright.sync_playwright() as pw, pw.chromium.launch_persistent_context(
        str(tmp_path / "qa_copy_profile"),
        channel="chromium",
        headless=True,
        args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
    ) as context:
        context.set_default_timeout(7000)
        context.grant_permissions(["clipboard-read", "clipboard-write"], origin="https://www.bilibili.com")
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.route(
            "https://www.bilibili.com/**",
            lambda route: route.fulfill(body="<title>命运石之门 第6话</title><body></body>", content_type="text/html; charset=utf-8")
            if "/bangumi/play/" in route.request.url
            else route.abort(),
        )
        page.goto("https://www.bilibili.com/bangumi/play/ep601")
        page.locator("#sl-fab").click()
        page.wait_for_function("document.querySelector('#sl-episode').value === '5'")

        # 1. 纯离线生成 EP05 前情提要并验证 #sl-copy-answer 复制结果与无剧透约束
        page.click("#sl-recap")
        playwright.expect(page.locator("#sl-answer")).to_contain_text("命运石之门")
        playwright.expect(page.locator("#sl-copy-answer")).to_be_visible()
        page.click("#sl-copy-answer")
        playwright.expect(page.locator("#sl-copy-answer")).to_have_text("已复制 ✓")
        copied = page.evaluate("() => navigator.clipboard.readText()")
        assert "命运石之门" in copied and "Rounder" not in copied and "桶子的女儿" not in copied

        # 2. 切到本地后端慢响应，并在请求在途时把集数回退到 EP01，验证高集数延迟响应被静默丢弃
        worker = context.service_workers[0] if context.service_workers else context.wait_for_event("serviceworker")
        worker.evaluate("""() => {
          const realFetch = self.fetch;
          self.fetch = (url, ...args) => String(url).endsWith('/api/extension/check')
            ? Promise.resolve(Response.json({extension_api:1,status:'ok',llm_mode:'mock'}))
            : String(url).endsWith('/api/qa')
            ? new Promise(resolve => setTimeout(() => resolve(Response.json({ answer: 'STALE_EP5_SECRET_SHOULD_DROP' })), 450))
            : realFetch(url, ...args);
        }""")
        worker.evaluate("() => chrome.storage.local.set({ runMode: 'local_backend', apiBase: 'http://127.0.0.1:8000' })")
        page.wait_for_timeout(150)

        page.fill("#sl-query", "第5集是谁的线索")
        page.click("#sl-ask")
        # 立即回退进度到 EP01，使在途的 EP05 QA 响应过期
        page.locator("#sl-episode").fill("1")
        page.locator("#sl-episode").press("Tab")
        page.wait_for_timeout(700)
        assert "STALE_EP5_SECRET_SHOULD_DROP" not in page.locator("#sl-answer").inner_text()
        assert page.locator("#sl-answer-tools").is_hidden()
        assert not errors

