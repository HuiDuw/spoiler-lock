"""Exercise catalog validation, offline activation and atomic updates in Chromium MV3."""
import hashlib
import json
import subprocess

import pytest

from spoiler_lock.config import PROJECT_ROOT

EXT = PROJECT_ROOT / "extension"
REGISTRY = EXT / "assets/registry.json"
REMOTE = "https://raw.githubusercontent.com/HuiDuw/spoiler-lock/main/"


def test_registry_artifacts():
    import sys
    subprocess.run([sys.executable, "scripts/build_hub.py", "--check"], cwd=PROJECT_ROOT, check=True)
    subprocess.run(["node", "-e", """
    const assert = require('node:assert/strict');
    const hub = require('./extension/hub_core');
    const r = require('./extension/assets/registry.json');
    for (const change of [
      r => r.packs.push(r.packs[0]), r => r.packs[0].url='https://example.org', r => r.packs[0].id = '../bad',
      r => r.packs[0].version='01.2.3', r => r.format=2, r => r.packs[0].schema=3,
      r => r.packs[0].bytes = 99999999, r => r.packs[0].sha256='forged',
      r => r.packs[0].version='0.9.9', r => r.packs[0].sha256='0'.repeat(64)
    ]) {
      const next=structuredClone(r); next.revision++; change(next);
      assert.throws(() => hub.advance(r,next));
    }
    hub.advance(r,Object.fromEntries(Object.entries(r).reverse()));
    assert(hub.compare('1.10.0','1.9.0')>0);
    assert.equal(hub.match('葬送的芙莉莲 第一季 第5集',r.packs).id,'frieren_s1');
    assert.equal(hub.match('葬送的芙莉莲 第二季 第1话',r.packs),null);
    assert.equal(hub.match('葬送的芙莉莲 第5话', [r.packs[0],{...r.packs[0],id:'other'}]),null);
    """], cwd=PROJECT_ROOT, check=True)


def test_release_requires_a_new_version():
    from scripts.build_hub import check_versions
    old = json.loads(REGISTRY.read_bytes())
    changed = json.loads(REGISTRY.read_bytes())
    changed["packs"][0]["sha256"] = "a" * 64
    with pytest.raises(ValueError, match="revision"):
        check_versions(old, changed)
    changed["revision"] += 1
    with pytest.raises(ValueError, match="版本"):
        check_versions(old, changed)
    changed["packs"][0]["version"] = "2.0.0"
    check_versions(old, changed)


def test_hub_in_chromium(tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    raw = json.loads(REGISTRY.read_bytes())
    entry = next(p for p in raw["packs"] if p["id"] == "frieren_s1")
    original = json.loads((EXT / "assets/hub_seed.json").read_bytes())
    changed = {**original, "description": "revision two"}
    body = json.dumps(changed, ensure_ascii=False).encode()
    raw["revision"] += 1
    entry.update(version="1.1.0", bytes=len(body), sha256=hashlib.sha256(body).hexdigest())
    requests, errors = [], []
    response = {"pack": body[:-1] + b"!", "registry": json.dumps(raw).encode()}

    def serve(route):
        req = route.request
        if req.url.startswith(REMOTE):
            requests.append(req.url)
            if req.url == REMOTE + "extension/assets/registry.json":
                return route.fulfill(body=response["registry"], content_type="application/json")
            if req.url == REMOTE + "hub/packs/frieren_s1.json":
                return route.fulfill(body=response["pack"], content_type="application/json")
        if "/x/v2/dm/web/seg.so" in req.url:
            return route.fulfill(body=segment, content_type="application/octet-stream")
        if req.url.startswith("https://www.bilibili.com/bangumi/play/"):
            return route.fulfill(body="<title>葬送的芙莉莲 第3话</title><body></body>", content_type="text/html; charset=utf-8")
        route.abort()

    with pw.sync_playwright() as p, p.chromium.launch_persistent_context(
        str(tmp_path / "profile"), headless=True, channel="chromium",
        args=[f"--disable-extensions-except={EXT}", f"--load-extension={EXT}"],
    ) as context:
        context.set_default_timeout(8000)
        context.route("https://**/*", serve)
        worker = context.service_workers[0] if context.service_workers else context.wait_for_event("serviceworker")
        player = context.new_page()
        player.on("pageerror", lambda exc: errors.append(str(exc)))
        player.goto("https://www.bilibili.com/bangumi/play/ep333")
        player.click("#sl-fab")
        pw.expect(player.locator("#sl-hub")).to_be_visible()
        with context.expect_page() as opened:
            player.click("#sl-hub")
        page = opened.value
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.set_viewport_size({"width":1280,"height":960})
        card = page.locator('[data-id="frieren_s1"]')
        pw.expect(card).to_be_visible()
        assert "阿乌拉" not in page.locator("body").inner_text()
        page.screenshot(path=tmp_path / "hub.png", full_page=True)
        page.fill("#query","フリーレン")
        pw.expect(page.locator("article")).to_have_count(1)
        page.fill("#query","")
        card.locator(".primary").click()
        pw.expect(page.locator("#status")).to_contain_text("已校验并启用")
        pw.expect(player.locator("#sl-mode")).to_contain_text("葬送的芙莉莲")
        pw.expect(player.locator("#sl-hub")).to_be_hidden()
        assert not requests
        # The active tab must start protecting immediately, even before reloading.
        segment = bytes(player.evaluate("""() => Array.from(SpoilerLockCodec.buildTestSegReply([
          {id:1,progressMs:1000,content:'赞因'}, {id:2,progressMs:2000,content:'哈哈哈'}]))"""))
        filtered = player.evaluate("""async () => {
          const response = await fetch('/x/v2/dm/web/seg.so?segment_index=1');
          return SpoilerLockCodec.decodeSegReply(await response.arrayBuffer()).elems.map(e => e.content);
        }""")
        assert filtered == ["哈哈哈"]

        def installed():
            return worker.evaluate("async () => (await chrome.storage.local.get('hubPacks')).hubPacks.frieren_s1")

        assert installed()["pack"]["pack_id"] == "frieren_s1"
        worker.evaluate("() => chrome.storage.local.set({runMode:'local_backend'})")
        player.fill("#sl-query","芙莉莲")
        player.click("#sl-ask")
        pw.expect(player.locator("#sl-answer")).to_contain_text("纯浏览器离线模式")
        page.click("#refresh")
        pw.expect(page.locator("#status")).to_contain_text("发现 1 个")
        page.click('[data-filter="updates"]')
        pw.expect(page.locator("article")).to_have_count(1)
        card.locator(".primary").click()
        pw.expect(page.locator("#status")).to_contain_text("SHA-256 校验失败")
        assert installed()["entry"]["version"] == "1.0.0"
        response["pack"] = body
        card.locator(".primary").click()
        pw.expect(page.locator("#status")).to_contain_text("v1.1.0 已校验")
        assert installed()["pack"]["description"] == "revision two"
        page.click("#refresh")
        pw.expect(page.locator("#status")).to_contain_text("已核对 GitHub 目录")
        response["registry"] = REGISTRY.read_bytes()
        page.click("#refresh")
        pw.expect(page.locator("#status")).to_contain_text("目录版本过旧")
        assert installed()["entry"]["version"] == "1.1.0"
        page.reload()
        pw.expect(card).to_contain_text("已安装")
        page.set_viewport_size({"width":390,"height":844})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        worker.evaluate("pack => chrome.storage.local.set({customPacks:{frieren_s1:pack}})", original)
        pw.expect(card).to_contain_text("手动导入优先")
        page.once("dialog",lambda dialog: dialog.accept())
        card.locator(".secondary").click()
        pw.expect(page.locator("#status")).to_contain_text("已移除")
        assert installed() is None
        assert worker.evaluate("async () => (await chrome.storage.local.get('customPacks')).customPacks.frieren_s1") == original
        worker.evaluate("() => chrome.storage.local.remove('customPacks')")
        pw.expect(player.locator("#sl-mode")).to_contain_text("通用模式")
        pw.expect(player.locator("#sl-hub")).to_be_visible()
        assert not errors
