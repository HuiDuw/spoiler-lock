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
        pw.expect(card.locator(".factCount")).to_have_text("剧情事实 28/28 集")
        monster = json.loads((PROJECT_ROOT / "hub/packs/monster.json").read_text(encoding="utf-8"))
        covered = len({fact["revealed_at_ep"] for fact in monster["facts"]})
        pw.expect(page.locator('[data-id="monster"] .factCount')).to_have_text(
            f'剧情事实 {covered}/{monster["total_episodes"]} 集'
        )
        assert "阿乌拉" not in page.locator("body").inner_text()
        page.screenshot(path=tmp_path / "hub.png", full_page=True)
        page.fill("#query","フリーレン")
        pw.expect(page.locator("article")).to_have_count(1)
        page.fill("#query","")
        page.select_option("#sortOrder", "episodes_desc")
        # 当前播放页推荐的 frieren_s1 保持置顶，紧随其后应为集数最多的 monster (74集)
        assert page.locator("#list article").nth(0).get_attribute("data-id") == "frieren_s1"
        assert page.locator("#list article").nth(1).get_attribute("data-id") == "monster"
        page.select_option("#sortOrder", "episodes_asc")
        assert page.locator("#list article").nth(1).get_attribute("data-id") == "tide_letters"
        page.select_option("#sortOrder", "default")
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
        # The new digest has no bundled coverage. Never reuse the old version's counts.
        pw.expect(card.locator(".factCount")).to_have_count(0)
        card.locator(".primary").click()
        pw.expect(page.locator("#status")).to_contain_text("SHA-256 校验失败")
        assert installed()["entry"]["version"] == "1.0.0"
        response["pack"] = body
        card.locator(".primary").click()
        pw.expect(page.locator("#status")).to_contain_text("v1.1.0 已校验")
        assert installed()["pack"]["description"] == "revision two"
        page.click('[data-filter="installed"]')
        pw.expect(card.locator(".factCount")).to_have_text("剧情事实 28/28 集")
        page.click('[data-filter="updates"]')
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


def test_new_popular_hub_packs_match_and_protect():
    script = r"""
    const fs = require('node:fs');
    const assert = require('node:assert/strict');
    const hub = require('./extension/hub_core');
    const validate = require('./extension/pack_validation');
    const { StandaloneEngine } = require('./extension/textcnn_runtime');
    const registry = hub.catalog(require('./extension/assets/registry.json'));

    // 1. 标题与别名匹配（严格避开第二季等误匹配）
    assert.equal(hub.match('时光代理人 第一季 第3集', registry.packs).id, 'link_click_s1');
    assert.equal(hub.match('LINK CLICK 第10集', registry.packs).id, 'link_click_s1');
    assert.equal(hub.match('时光代理人 第二季 第1集', registry.packs), null);
    assert.equal(hub.match('夏日重现 第8集', registry.packs).id, 'summertime_render');
    assert.equal(hub.match("BanG Dream! It's MyGO!!!!! 第5集", registry.packs).id, 'mygo_s1');
    assert.equal(hub.match('MyGO 第7集', registry.packs).id, 'mygo_s1');

    // 2. 加载三个新增知识包验证早期集数拦剧透、揭晓集数后放行
    const packs = {};
    for (const id of ['link_click_s1', 'summertime_render', 'mygo_s1']) {
      packs[id] = validate(JSON.parse(fs.readFileSync(`./hub/packs/${id}.json`, 'utf8')));
    }
    const engine = new StandaloneEngine();
    const binBuf = fs.readFileSync('./extension/assets/textcnn_int8.bin');
    const meta = JSON.parse(fs.readFileSync('./extension/assets/textcnn_meta.json', 'utf8'));
    engine.loadModel(binBuf.buffer.slice(binBuf.byteOffset, binBuf.byteOffset + binBuf.byteLength), meta);

    // 《时光代理人》：EP5 拦截 EP11 乔苓被附身事件，EP11 解锁放行
    const lcEarly = engine.filterBatchStandalone('link_click_s1', 5, [{ id: '1', text: '乔苓被红眼附身捅了陆光' }], packs);
    const lcDone = engine.filterBatchStandalone('link_click_s1', 11, [{ id: '1', text: '乔苓被红眼附身捅了陆光' }], packs);
    assert.equal(lcEarly.decisions[0].blocked, true);
    assert.equal(lcDone.decisions[0].blocked, false);

    // 《夏日重现》：EP2 拦截四手真相与“影子潮”，EP16 解锁放行
    const srEarly = engine.filterBatchStandalone('summertime_render', 2, [{ id: '1', text: '四手的真身其实是菱形祖先' }], packs);
    const srDone = engine.filterBatchStandalone('summertime_render', 16, [{ id: '1', text: '四手的真身其实是菱形祖先' }], packs);
    assert.equal(srEarly.decisions[0].blocked, true);
    assert.equal(srDone.decisions[0].blocked, false);

    // 《MyGO》：EP3 拦截 EP7 春日影名场面（含事件与词条触发），EP7 后已揭晓内容放行
    const mgEarly = engine.filterBatchStandalone('mygo_s1', 3, [{ id: '1', text: '春日影演奏时爽世崩溃了' }], packs);
    const mgDone = engine.filterBatchStandalone('mygo_s1', 7, [{ id: '1', text: '春日影演奏时爽世崩溃了' }], packs);
    assert.equal(mgEarly.decisions[0].blocked, true);
    assert.equal(mgEarly.decisions[0].reason.includes('mg_ev_haruhikage'), true);
    assert.equal(mgDone.decisions[0].blocked, false);
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


def test_v019_four_popular_hub_packs_match_and_protect():
    script = r"""
    const fs = require('node:fs');
    const assert = require('node:assert/strict');
    const hub = require('./extension/hub_core');
    const validate = require('./extension/pack_validation');
    const { StandaloneEngine } = require('./extension/textcnn_runtime');
    const registry = hub.catalog(require('./extension/assets/registry.json'));

    assert.ok(registry.packs.length >= 12);
    assert.equal(hub.match('奇巧计程车 第3集', registry.packs).id, 'odd_taxi');
    assert.equal(hub.match('Code Geass 反叛的鲁路修 第一季 第5集', registry.packs).id, 'code_geass_s1');
    assert.equal(hub.match('赛博朋克：边缘行者 第2集', registry.packs).id, 'cyberpunk_edgerunners');
    assert.equal(hub.match('孤独摇滚！ 第4集', registry.packs).id, 'bocchi_the_rock');

    const packs = {};
    for (const id of ['odd_taxi', 'code_geass_s1', 'cyberpunk_edgerunners', 'bocchi_the_rock']) {
      packs[id] = validate(JSON.parse(fs.readFileSync(`./hub/packs/${id}.json`, 'utf8')));
    }
    const engine = new StandaloneEngine();
    const binBuf = fs.readFileSync('./extension/assets/textcnn_int8.bin');
    const meta = JSON.parse(fs.readFileSync('./extension/assets/textcnn_meta.json', 'utf8'));
    engine.loadModel(binBuf.buffer.slice(binBuf.byteOffset, binBuf.byteOffset + binBuf.byteLength), meta);

    // Odd Taxi: EP4 拦截人类视觉障碍真相，EP13 解锁放行
    assert.equal(engine.filterBatchStandalone('odd_taxi', 4, [{ id: '1', text: '小户川其实是视觉障碍' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('odd_taxi', 13, [{ id: '1', text: '小户川其实是视觉障碍' }], packs).decisions[0].blocked, false);

    // Code Geass: EP10 拦截神根岛掉面具，EP25 解锁放行
    assert.equal(engine.filterBatchStandalone('code_geass_s1', 10, [{ id: '1', text: '神根岛掉面具了' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('code_geass_s1', 25, [{ id: '1', text: '神根岛掉面具了' }], packs).decisions[0].blocked, false);

    // Edgerunners: EP4 拦截曼恩精神病，EP6 解锁放行
    assert.equal(engine.filterBatchStandalone('cyberpunk_edgerunners', 4, [{ id: '1', text: '曼恩精神病' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('cyberpunk_edgerunners', 6, [{ id: '1', text: '曼恩精神病' }], packs).decisions[0].blocked, false);

    // Bocchi the Rock: EP5 拦截第12集滑棒演奏，EP12 解锁放行
    assert.equal(engine.filterBatchStandalone('bocchi_the_rock', 5, [{ id: '1', text: '波奇用了滑棒演奏' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('bocchi_the_rock', 12, [{ id: '1', text: '波奇用了滑棒演奏' }], packs).decisions[0].blocked, false);
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


def test_v022_four_more_hub_packs_match_and_protect():
    script = r"""
    const fs = require('node:fs');
    const assert = require('node:assert/strict');
    const hub = require('./extension/hub_core');
    const validate = require('./extension/pack_validation');
    const { StandaloneEngine } = require('./extension/textcnn_runtime');
    const registry = hub.catalog(require('./extension/assets/registry.json'));

    assert.ok(registry.packs.length >= 16);
    assert.equal(hub.match('只有我不存在的城市 第3集', registry.packs).id, 'erased');
    assert.equal(hub.match('约定的梦幻岛 第一季 第4集', registry.packs).id, 'promised_neverland_s1');
    assert.equal(hub.match('四月是你的谎言 第8集', registry.packs).id, 'your_lie_in_april');
    assert.equal(hub.match('Angel Beats! 第5集', registry.packs).id, 'angel_beats');

    const packs = {};
    for (const id of ['erased', 'promised_neverland_s1', 'your_lie_in_april', 'angel_beats']) {
      packs[id] = validate(JSON.parse(fs.readFileSync(`./hub/packs/${id}.json`, 'utf8')));
    }
    const engine = new StandaloneEngine();
    const binBuf = fs.readFileSync('./extension/assets/textcnn_int8.bin');
    const meta = JSON.parse(fs.readFileSync('./extension/assets/textcnn_meta.json', 'utf8'));
    engine.loadModel(binBuf.buffer.slice(binBuf.byteOffset, binBuf.byteOffset + binBuf.byteLength), meta);

    // ERASED: EP3 拦截八代真凶与雏月婚姻反转，EP10/EP11 解锁放行
    assert.equal(engine.filterBatchStandalone('erased', 3, [{ id: '1', text: '八代是凶手' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('erased', 10, [{ id: '1', text: '八代是凶手' }], packs).decisions[0].blocked, false);
    assert.equal(engine.filterBatchStandalone('erased', 3, [{ id: '1', text: '加代嫁给广美' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('erased', 11, [{ id: '1', text: '加代嫁给广美' }], packs).decisions[0].blocked, false);

    // 约定的梦幻岛 第一季：EP3 拦截母子身份真相，EP11 解锁放行
    assert.equal(engine.filterBatchStandalone('promised_neverland_s1', 3, [{ id: '1', text: '妈妈和雷是亲母子' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('promised_neverland_s1', 11, [{ id: '1', text: '妈妈和雷是亲母子' }], packs).decisions[0].blocked, false);

    // 四月是你的谎言：EP8 拦截宫园薰离世真相，EP22 解锁放行
    assert.equal(engine.filterBatchStandalone('your_lie_in_april', 8, [{ id: '1', text: '宫园薰离世' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('your_lie_in_april', 22, [{ id: '1', text: '宫园薰离世' }], packs).decisions[0].blocked, false);

    // Angel Beats!: EP4 拦截心脏捐献反转，EP13 解锁放行
    assert.equal(engine.filterBatchStandalone('angel_beats', 4, [{ id: '1', text: '立华奏当年移植了音无心脏' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('angel_beats', 13, [{ id: '1', text: '立华奏当年移植了音无心脏' }], packs).decisions[0].blocked, false);
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


def test_v025_four_classic_hub_packs_match_and_protect():
    script = r"""
    const fs = require('node:fs');
    const assert = require('node:assert/strict');
    const hub = require('./extension/hub_core');
    const validate = require('./extension/pack_validation');
    const { StandaloneEngine } = require('./extension/textcnn_runtime');
    const registry = hub.catalog(require('./extension/assets/registry.json'));

    assert.ok(registry.packs.length >= 20);
    assert.equal(hub.match('怪物 MONSTER 第12集', registry.packs).id, 'monster');
    assert.equal(hub.match('PSYCHO-PASS 第一季 第8集', registry.packs).id, 'psycho_pass_s1');
    assert.equal(hub.match('CLANNAD ～AFTER STORY～ 第16集', registry.packs).id, 'clannad_after_story');
    assert.equal(hub.match('来自新世界 第14集', registry.packs).id, 'shinsekai_yori');

    const packs = {};
    for (const id of ['monster', 'psycho_pass_s1', 'clannad_after_story', 'shinsekai_yori']) {
      packs[id] = validate(JSON.parse(fs.readFileSync(`./hub/packs/${id}.json`, 'utf8')));
    }
    const engine = new StandaloneEngine();
    const binBuf = fs.readFileSync('./extension/assets/textcnn_int8.bin');
    const meta = JSON.parse(fs.readFileSync('./extension/assets/textcnn_meta.json', 'utf8'));
    engine.loadModel(binBuf.buffer.slice(binBuf.byteOffset, binBuf.byteOffset + binBuf.byteLength), meta);

    // MONSTER: EP20 拦截，EP73 解锁放行
    assert.equal(engine.filterBatchStandalone('monster', 20, [{ id: '1', text: '天马再次救活约翰' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('monster', 73, [{ id: '1', text: '天马再次救活约翰' }], packs).decisions[0].blocked, false);

    // PSYCHO-PASS S1: EP5 拦截西比拉真相，EP17 解锁放行
    assert.equal(engine.filterBatchStandalone('psycho_pass_s1', 5, [{ id: '1', text: '西比拉系统是活人大脑' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('psycho_pass_s1', 17, [{ id: '1', text: '西比拉系统是活人大脑' }], packs).decisions[0].blocked, false);

    // CLANNAD AS: EP10 拦截机械人身份，EP22 解锁放行
    assert.equal(engine.filterBatchStandalone('clannad_after_story', 10, [{ id: '1', text: '机械人是朋也' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('clannad_after_story', 22, [{ id: '1', text: '机械人是朋也' }], packs).decisions[0].blocked, false);

    // 来自新世界: EP10 拦截化鼠起源真相，EP25 解锁放行
    assert.equal(engine.filterBatchStandalone('shinsekai_yori', 10, [{ id: '1', text: '化鼠其实是普通人类' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('shinsekai_yori', 25, [{ id: '1', text: '化鼠其实是普通人类' }], packs).decisions[0].blocked, false);
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


def test_v029_four_more_classic_hub_packs_match_and_protect():
    script = r"""
    const fs = require('node:fs');
    const assert = require('node:assert/strict');
    const hub = require('./extension/hub_core');
    const validate = require('./extension/pack_validation');
    const { StandaloneEngine } = require('./extension/textcnn_runtime');
    const registry = hub.catalog(require('./extension/assets/registry.json'));

    assert.ok(registry.packs.length >= 24);
    assert.equal(hub.match('钢之炼金术师 FA 第12集', registry.packs).id, 'fullmetal_alchemist_brotherhood');
    assert.equal(hub.match('死亡笔记 第10集', registry.packs).id, 'death_note');
    assert.equal(hub.match('DEATH NOTE 第10集', registry.packs).id, 'death_note');
    assert.equal(hub.match('来自深渊 第一季 第6集', registry.packs).id, 'made_in_abyss_s1');
    assert.equal(hub.match('冥王 PLUTO 第4集', registry.packs).id, 'pluto');

    const packs = {};
    for (const id of ['fullmetal_alchemist_brotherhood', 'death_note', 'made_in_abyss_s1', 'pluto']) {
      packs[id] = validate(JSON.parse(fs.readFileSync(`./hub/packs/${id}.json`, 'utf8')));
    }
    const engine = new StandaloneEngine();
    const binBuf = fs.readFileSync('./extension/assets/textcnn_int8.bin');
    const meta = JSON.parse(fs.readFileSync('./extension/assets/textcnn_meta.json', 'utf8'));
    engine.loadModel(binBuf.buffer.slice(binBuf.byteOffset, binBuf.byteOffset + binBuf.byteLength), meta);

    // 钢炼 FA: EP5 拦截大总统身份与国土炼成阵，EP14/EP26 解锁放行
    assert.equal(engine.filterBatchStandalone('fullmetal_alchemist_brotherhood', 5, [{ id: '1', text: '大总统是人造人' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('fullmetal_alchemist_brotherhood', 14, [{ id: '1', text: '大总统是人造人' }], packs).decisions[0].blocked, false);
    assert.equal(engine.filterBatchStandalone('fullmetal_alchemist_brotherhood', 5, [{ id: '1', text: '全国是国土炼成阵' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('fullmetal_alchemist_brotherhood', 34, [{ id: '1', text: '全国是国土炼成阵' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('fullmetal_alchemist_brotherhood', 35, [{ id: '1', text: '全国是国土炼成阵' }], packs).decisions[0].blocked, false);

    // 死亡笔记: EP10 拦截雷姆杀L反转，EP25 解锁放行
    assert.equal(engine.filterBatchStandalone('death_note', 10, [{ id: '1', text: '雷姆杀了L' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('death_note', 25, [{ id: '1', text: '雷姆杀了L' }], packs).decisions[0].blocked, false);

    // 来自深渊 S1: EP3 拦截火葬炮超度米蒂，EP13 解锁放行
    assert.equal(engine.filterBatchStandalone('made_in_abyss_s1', 3, [{ id: '1', text: '火葬炮超度米蒂' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('made_in_abyss_s1', 13, [{ id: '1', text: '火葬炮超度米蒂' }], packs).decisions[0].blocked, false);

    // 冥王 PLUTO: EP3 拦截佐治本体与最终幕后，EP7/EP8 解锁放行
    assert.equal(engine.filterBatchStandalone('pluto', 3, [{ id: '1', text: '佐治就是冥王' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('pluto', 7, [{ id: '1', text: '佐治就是冥王' }], packs).decisions[0].blocked, false);
    assert.equal(engine.filterBatchStandalone('pluto', 3, [{ id: '1', text: '幕后黑手是泰迪博士' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('pluto', 8, [{ id: '1', text: '幕后黑手是泰迪博士' }], packs).decisions[0].blocked, false);
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


def test_watch_list_hub_matching_unit():
    script = r"""
    const assert = require('node:assert/strict');
    const hub = require('./extension/hub_core');
    const registry = hub.catalog(require('./extension/assets/registry.json'));

    const watchList = [
      { key: 'b1', title: '葬送的芙莉莲', episodes: [{ number: 1 }, { number: 3 }] },
      { key: 'b2', title: 'Frieren: Beyond Journey’s End', episodes: [{ number: 7 }] },
      { key: 'b3', title: '命运石之门', episodes: [{ number: 5 }] },
      { key: 'b4', title: '命运石之门0', episodes: [{ number: 10 }] },
      { key: 'b5', title: '未知自定义条', episodes: [{ number: 2 }] },
    ];
    const sources = {
      b5: { title: 'MyGO 第1集' },
    };
    const matched = hub.matchWatchList(watchList, registry.packs, sources);
    const byId = Object.fromEntries(matched.map(m => [m.entry.id, m]));
    assert.equal(matched.length, 3);
    assert.equal(byId.frieren_s1.highestEp, 7);
    assert.equal(byId.steins_gate.highestEp, 5);
    assert.equal(byId.mygo_s1.highestEp, 2);
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


def test_hub_watch_banner_and_dossier_link_in_chromium(tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    with pw.sync_playwright() as p, p.chromium.launch_persistent_context(
        str(tmp_path / "hub_watch_profile"), headless=True, channel="chromium",
        args=[f"--disable-extensions-except={EXT}", f"--load-extension={EXT}"],
    ) as context:
        context.set_default_timeout(8000)
        worker = context.service_workers[0] if context.service_workers else context.wait_for_event("serviceworker")
        ext_id = worker.url.split("/")[2]
        worker.evaluate("""async () => {
          await chrome.storage.local.set({
            watchList: [
              { key: 'ss1', title: '葬送的芙莉莲 第一季', episodes: [{ number: 4 }] },
              { key: 'ss2', title: '命运石之门', episodes: [{ number: 5 }] },
            ],
            watchSources: {},
          });
        }""")

        page = context.new_page()
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"chrome-extension://{ext_id}/hub.html", wait_until="domcontentloaded")
        page.set_viewport_size({"width": 1280, "height": 960})

        pw.expect(page.locator("#watchMatches")).to_be_visible()
        pw.expect(page.locator("#watchMatchText")).to_contain_text("葬送的芙莉莲")

        steins_dossier = page.locator('[data-id="steins_gate"] a.dossier-link')
        pw.expect(steins_dossier).to_be_visible()
        pw.expect(steins_dossier).to_have_attribute("href", "dossier.html?pack=steins_gate")
        steins_dossier.click()
        pw.expect(page.locator("#lockBadge")).to_contain_text("起点保护")
        pw.expect(page.locator("#factCount")).to_have_text("0")
        page.go_back()

        # 点击一键安装后应离线完成校验安装（frieren_s1 自带 hub_seed.json 离线包）
        page.click("#installMatched")
        pw.expect(page.locator("#status")).to_contain_text("已安装并校验 1 部知识包")
        pw.expect(page.locator("#watchMatches")).to_be_hidden()
        pw.expect(page.locator('[data-id="frieren_s1"]')).to_contain_text("已安装")
        pw.expect(page.locator('[data-id="frieren_s1"] a.dossier-link')).to_be_visible()
        assert not errors


def test_v034_four_classic_hub_packs_match_and_protect():
    script = r"""
    const fs = require('node:fs');
    const assert = require('node:assert/strict');
    const hub = require('./extension/hub_core');
    const validate = require('./extension/pack_validation');
    const { StandaloneEngine } = require('./extension/textcnn_runtime');
    const registry = hub.catalog(require('./extension/assets/registry.json'));

    assert.ok(registry.packs.length >= 28);
    assert.equal(hub.match('弹丸论破 第4集', registry.packs).id, 'danganronpa_s1');
    assert.equal(hub.match('Danganronpa EP04', registry.packs).id, 'danganronpa_s1');
    assert.equal(hub.match('冰海战记 第一季 第10集', registry.packs).id, 'vinland_saga_s1');
    assert.equal(hub.match('寄生兽 生命的准则 第5集', registry.packs).id, 'parasyte');
    assert.equal(hub.match('灵能百分百 第一季 第6集', registry.packs).id, 'mob_psycho_100_s1');

    const packs = {};
    for (const id of ['danganronpa_s1', 'vinland_saga_s1', 'parasyte', 'mob_psycho_100_s1']) {
      packs[id] = validate(JSON.parse(fs.readFileSync(`./hub/packs/${id}.json`, 'utf8')));
    }
    const engine = new StandaloneEngine();
    const binBuf = fs.readFileSync('./extension/assets/textcnn_int8.bin');
    const meta = JSON.parse(fs.readFileSync('./extension/assets/textcnn_meta.json', 'utf8'));
    engine.loadModel(binBuf.buffer.slice(binBuf.byteOffset, binBuf.byteOffset + binBuf.byteLength), meta);

    // 弹丸论破 S1: EP5 拦截战刃骸与盾子黑幕姐妹真相，EP11/EP12 解锁放行
    assert.equal(engine.filterBatchStandalone('danganronpa_s1', 5, [{ id: '1', text: '战刃骸' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('danganronpa_s1', 11, [{ id: '1', text: '战刃骸' }], packs).decisions[0].blocked, false);
    assert.equal(engine.filterBatchStandalone('danganronpa_s1', 5, [{ id: '1', text: '江之岛盾子和战刃骸是姐妹' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('danganronpa_s1', 12, [{ id: '1', text: '江之岛盾子和战刃骸是姐妹' }], packs).decisions[0].blocked, false);

    // 冰海战记 S1: EP10 拦截阿谢拉特威尔士血统事件与斩杀斯韦恩王，EP22/EP24 解锁放行
    assert.equal(engine.filterBatchStandalone('vinland_saga_s1', 10, [{ id: '1', text: '阿谢拉特有着威尔士血统' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('vinland_saga_s1', 22, [{ id: '1', text: '阿谢拉特有着威尔士血统' }], packs).decisions[0].blocked, false);
    assert.equal(engine.filterBatchStandalone('vinland_saga_s1', 10, [{ id: '1', text: '阿谢拉特斩杀斯韦恩王' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('vinland_saga_s1', 24, [{ id: '1', text: '阿谢拉特斩杀斯韦恩王' }], packs).decisions[0].blocked, false);

    // 寄生兽: EP10 拦截田宫良子舍身护子，EP18 解锁放行
    assert.equal(engine.filterBatchStandalone('parasyte', 10, [{ id: '1', text: '田宫良子舍身护子' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('parasyte', 18, [{ id: '1', text: '田宫良子舍身护子' }], packs).decisions[0].blocked, false);

    // 灵能百分百 S1: EP5 拦截影山律觉醒超能力与灵幻击败第七支部干部，EP8/EP12 解锁放行
    assert.equal(engine.filterBatchStandalone('mob_psycho_100_s1', 5, [{ id: '1', text: '影山律觉醒超能力' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('mob_psycho_100_s1', 8, [{ id: '1', text: '影山律觉醒超能力' }], packs).decisions[0].blocked, false);
    assert.equal(engine.filterBatchStandalone('mob_psycho_100_s1', 5, [{ id: '1', text: '灵幻击败第七支部干部' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('mob_psycho_100_s1', 12, [{ id: '1', text: '灵幻击败第七支部干部' }], packs).decisions[0].blocked, false);
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


def test_v037_four_hub_packs_match_and_protect(tmp_path):
    import asyncio
    from spoiler_lock.danmaku.shield import DanmakuShield
    from spoiler_lock.schemas import DanmakuFilterRequest, DanmakuItem
    from spoiler_lock.store.temporal_store import TemporalStore

    script = r"""
    const fs = require('node:fs');
    const assert = require('node:assert/strict');
    const hub = require('./extension/hub_core');
    const validate = require('./extension/pack_validation');
    const { StandaloneEngine } = require('./extension/textcnn_runtime');
    const registry = hub.catalog(require('./extension/assets/registry.json'));

    assert.ok(registry.revision >= 9);
    assert.ok(registry.packs.length >= 32);
    assert.equal(hub.match('我推的孩子 第1集', registry.packs).id, 'oshinoko_s1');
    assert.equal(hub.match('【我推的孩子】 第6集', registry.packs).id, 'oshinoko_s1');
    assert.equal(hub.match('天国大魔境 第4集', registry.packs).id, 'heavenly_delusion');
    assert.equal(hub.match('电锯人 第3集', registry.packs).id, 'chainsaw_man_s1');
    assert.equal(hub.match('紫罗兰永恒花园 第7集', registry.packs).id, 'violet_evergarden');

    const packs = {};
    for (const id of ['oshinoko_s1', 'heavenly_delusion', 'chainsaw_man_s1', 'violet_evergarden']) {
      packs[id] = validate(JSON.parse(fs.readFileSync(`./hub/packs/${id}.json`, 'utf8')));
    }
    const engine = new StandaloneEngine();
    const binBuf = fs.readFileSync('./extension/assets/textcnn_int8.bin');
    const meta = JSON.parse(fs.readFileSync('./extension/assets/textcnn_meta.json', 'utf8'));
    engine.loadModel(binBuf.buffer.slice(binBuf.byteOffset, binBuf.byteOffset + binBuf.byteLength), meta);

    // 我推的孩子 S1
    assert.equal(engine.filterBatchStandalone('oshinoko_s1', 3, [{ id: '1', text: '神木光' }], packs).decisions[0].blocked, true);
    // This identity is never disclosed in the first season, including the finale.
    assert.equal(engine.filterBatchStandalone('oshinoko_s1', 11, [{ id: '1', text: '神木光' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('oshinoko_s1', 3, [{ id: '1', text: '黑川茜侧写还原星野爱' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('oshinoko_s1', 6, [{ id: '1', text: '黑川茜侧写还原星野爱' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('oshinoko_s1', 7, [{ id: '1', text: '黑川茜侧写还原星野爱' }], packs).decisions[0].blocked, false);

    // 天国大魔境
    assert.equal(engine.filterBatchStandalone('heavenly_delusion', 3, [{ id: '1', text: '竹早春希' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('heavenly_delusion', 8, [{ id: '1', text: '竹早春希' }], packs).decisions[0].blocked, false);
    assert.equal(engine.filterBatchStandalone('heavenly_delusion', 3, [{ id: '1', text: '蛭子病变体' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('heavenly_delusion', 11, [{ id: '1', text: '蛭子病变体' }], packs).decisions[0].blocked, false);

    // 电锯人 S1
    assert.equal(engine.filterBatchStandalone('chainsaw_man_s1', 3, [{ id: '1', text: '未来恶魔' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('chainsaw_man_s1', 10, [{ id: '1', text: '未来恶魔' }], packs).decisions[0].blocked, false);
    assert.equal(engine.filterBatchStandalone('chainsaw_man_s1', 11, [{ id: '1', text: '未来恶魔' }], packs).decisions[0].blocked, false);
    assert.equal(engine.filterBatchStandalone('chainsaw_man_s1', 3, [{ id: '1', text: '玛奇玛中枪复活' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('chainsaw_man_s1', 9, [{ id: '1', text: '玛奇玛中枪复活' }], packs).decisions[0].blocked, false);

    // 紫罗兰永恒花园
    assert.equal(engine.filterBatchStandalone('violet_evergarden', 3, [{ id: '1', text: '安的母亲' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('violet_evergarden', 10, [{ id: '1', text: '安的母亲' }], packs).decisions[0].blocked, false);
    assert.equal(engine.filterBatchStandalone('violet_evergarden', 3, [{ id: '1', text: '基尔伯特战死' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('violet_evergarden', 8, [{ id: '1', text: '基尔伯特战死' }], packs).decisions[0].blocked, false);
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)

    # 校验 Python 端 DanmakuShield 与浏览器端同步拦截与解锁
    store = TemporalStore(tmp_path / "v037_hub.db")
    store.ingest_from_dir(PROJECT_ROOT / "data/packs")
    store.ingest_from_dir(PROJECT_ROOT / "hub/packs")
    shield = DanmakuShield(store=store)
    cases = [
        ("oshinoko_s1", 6, 7, "黑川茜侧写还原星野爱"),
        ("heavenly_delusion", 3, 8, "竹早春希"),
        ("chainsaw_man_s1", 9, 10, "未来恶魔"),
        ("violet_evergarden", 3, 10, "安的母亲"),
    ]
    for pid, ep_early, ep_done, text in cases:
        res_early = asyncio.run(shield.filter_batch(DanmakuFilterRequest(pack_id=pid, episode=ep_early, items=[DanmakuItem(id="1", text=text)])))
        res_done = asyncio.run(shield.filter_batch(DanmakuFilterRequest(pack_id=pid, episode=ep_done, items=[DanmakuItem(id="1", text=text)])))
        assert res_early.decisions[0].blocked is True, f"{pid} EP{ep_early} should block {text}"
        assert res_done.decisions[0].blocked is False, f"{pid} EP{ep_done} should unlock {text}"


def test_v040_four_hub_packs_match_and_protect(tmp_path):
    import asyncio
    from spoiler_lock.danmaku.shield import DanmakuShield
    from spoiler_lock.schemas import DanmakuFilterRequest, DanmakuItem
    from spoiler_lock.store.temporal_store import TemporalStore

    script = r"""
    const fs = require('node:fs');
    const assert = require('node:assert/strict');
    const hub = require('./extension/hub_core');
    const validate = require('./extension/pack_validation');
    const { StandaloneEngine } = require('./extension/textcnn_runtime');
    const registry = hub.catalog(require('./extension/assets/registry.json'));

    assert.equal(registry.revision, require('./hub/catalog.json').revision);
    assert.ok(registry.revision >= 10);
    assert.equal(registry.packs.length, 36);
    assert.equal(hub.match('咒术回战 第二季 第9集', registry.packs).id, 'jujutsu_kaisen_s2');
    assert.equal(hub.match('86 -不存在的战区- 第22集', registry.packs).id, 'eighty_six_s1');
    assert.equal(hub.match('无职转生 第一季 第21集', registry.packs).id, 'mushoku_tensei_s1');
    assert.equal(hub.match('辉夜大小姐想让我告白 第三季 第12集', registry.packs).id, 'kaguya_sama_s3');
    assert.equal(hub.match('咒术回战 第一季 第9集', registry.packs), null);
    assert.equal(hub.match('咒术回战 第三季 第1集', registry.packs), null);
    assert.equal(hub.match('辉夜大小姐想让我告白 第一季 第12集', registry.packs), null);

    const packs = {};
    for (const id of ['jujutsu_kaisen_s2', 'eighty_six_s1', 'mushoku_tensei_s1', 'kaguya_sama_s3']) {
      packs[id] = validate(JSON.parse(fs.readFileSync(`./hub/packs/${id}.json`, 'utf8')));
    }
    const engine = new StandaloneEngine();
    const binBuf = fs.readFileSync('./extension/assets/textcnn_int8.bin');
    const meta = JSON.parse(fs.readFileSync('./extension/assets/textcnn_meta.json', 'utf8'));
    engine.loadModel(binBuf.buffer.slice(binBuf.byteOffset, binBuf.byteOffset + binBuf.byteLength), meta);

    // 咒术回战 S2
    assert.equal(engine.filterBatchStandalone('jujutsu_kaisen_s2', 3, [{ id: '1', text: '狱门疆' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('jujutsu_kaisen_s2', 9, [{ id: '1', text: '狱门疆' }], packs).decisions[0].blocked, false);
    assert.equal(engine.filterBatchStandalone('jujutsu_kaisen_s2', 3, [{ id: '1', text: '脑花' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('jujutsu_kaisen_s2', 10, [{ id: '1', text: '脑花' }], packs).decisions[0].blocked, false);

    // 86 -不存在的战区-
    assert.equal(engine.filterBatchStandalone('eighty_six_s1', 2, [{ id: '1', text: '黑羊是人类大脑' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('eighty_six_s1', 3, [{ id: '1', text: '黑羊是人类大脑' }], packs).decisions[0].blocked, false);
    assert.equal(engine.filterBatchStandalone('eighty_six_s1', 3, [{ id: '1', text: '花田重逢' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('eighty_six_s1', 22, [{ id: '1', text: '花田重逢' }], packs).decisions[0].blocked, false);

    // 无职转生 S1
    assert.equal(engine.filterBatchStandalone('mushoku_tensei_s1', 3, [{ id: '1', text: '奥尔斯蒂德' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('mushoku_tensei_s1', 21, [{ id: '1', text: '奥尔斯蒂德' }], packs).decisions[0].blocked, false);
    assert.equal(engine.filterBatchStandalone('mushoku_tensei_s1', 3, [{ id: '1', text: '父子在米里斯和解' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('mushoku_tensei_s1', 17, [{ id: '1', text: '父子在米里斯和解' }], packs).decisions[0].blocked, false);

    // 辉夜大小姐 S3
    assert.equal(engine.filterBatchStandalone('kaguya_sama_s3', 3, [{ id: '1', text: '钟楼初吻' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('kaguya_sama_s3', 12, [{ id: '1', text: '钟楼初吻' }], packs).decisions[0].blocked, false);
    assert.equal(engine.filterBatchStandalone('kaguya_sama_s3', 3, [{ id: '1', text: '怪盗亚森是白银' }], packs).decisions[0].blocked, true);
    assert.equal(engine.filterBatchStandalone('kaguya_sama_s3', 12, [{ id: '1', text: '怪盗亚森是白银' }], packs).decisions[0].blocked, false);
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)

    store = TemporalStore(tmp_path / "v040_hub.db")
    store.ingest_from_dir(PROJECT_ROOT / "data/packs")
    store.ingest_from_dir(PROJECT_ROOT / "hub/packs")
    shield = DanmakuShield(store=store)
    cases = [
        ("jujutsu_kaisen_s2", 3, 9, "狱门疆"),
        ("eighty_six_s1", 3, 22, "花田重逢"),
        ("mushoku_tensei_s1", 3, 21, "奥尔斯蒂德"),
        ("kaguya_sama_s3", 3, 12, "钟楼初吻"),
    ]
    for pid, ep_early, ep_done, text in cases:
        res_early = asyncio.run(shield.filter_batch(DanmakuFilterRequest(pack_id=pid, episode=ep_early, items=[DanmakuItem(id="1", text=text)])))
        res_done = asyncio.run(shield.filter_batch(DanmakuFilterRequest(pack_id=pid, episode=ep_done, items=[DanmakuItem(id="1", text=text)])))
        assert res_early.decisions[0].blocked is True, f"{pid} EP{ep_early} should block {text}"
        assert res_done.decisions[0].blocked is False, f"{pid} EP{ep_done} should unlock {text}"


def test_hub_download_content_length_and_worker_safety(tmp_path):
    """验证 Hub 下载对 chunked/异常 Content-Length 的处理、弃番过滤与 Service Worker 安全边界。"""
    # 1. Node 端验证 hub_core.download() 对 chunked（无 Content-Length）与非法/超限头的处理
    script = r"""
    const assert = require('node:assert/strict');
    const hub = require('./extension/hub_core');
    const payload = new TextEncoder().encode('{"ok":true}');
    const entry = { id: 'frieren_s1', builtin: false, bytes: 2048 };

    function makeResponse(bytes, headersObj) {
      let readDone = false;
      return {
        ok: true,
        status: 200,
        url: '',
        headers: { get: k => headersObj[k] ?? headersObj[k.toLowerCase()] ?? null },
        body: {
          getReader() {
            return {
              async read() {
                if (readDone) return { done: true };
                readDone = true;
                return { done: false, value: bytes };
              },
              async cancel() {},
            };
          },
        },
      };
    }

    (async () => {
      // 无 Content-Length（chunked 传输）应放行并由字节流累积长度严格校验
      globalThis.fetch = async () => makeResponse(payload, {});
      const data = await hub.fetchPack(entry);
      assert.equal(data.byteLength, payload.byteLength);

      // 声明超过 limit 的 Content-Length 或非数字头应立即拒绝
      globalThis.fetch = async () => makeResponse(payload, { 'Content-Length': '9999999' });
      await assert.rejects(() => hub.fetchPack(entry), /大小上限/);
      globalThis.fetch = async () => makeResponse(payload, { 'Content-Length': 'abc' });
      await assert.rejects(() => hub.fetchPack(entry), /大小上限/);
      console.log('HUB_DOWNLOAD_CHECK_OK');
    })();
    """
    proc = subprocess.run(
        ["node", "-e", script],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    assert "HUB_DOWNLOAD_CHECK_OK" in proc.stdout

    # 2. Chromium 端验证 hub.html 过滤已弃番推荐横幅 + Service Worker URL 校验/Badge 封顶/Feedback 体积限制
    pw = pytest.importorskip("playwright.sync_api")
    with pw.sync_playwright() as driver, driver.chromium.launch_persistent_context(
        str(tmp_path / "hub_worker_safety"), channel="chromium", headless=True,
        args=[f"--disable-extensions-except={EXT}", f"--load-extension={EXT}"],
    ) as ctx:
        ctx.set_default_timeout(7000)
        errors = []
        worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        base = worker.url.rsplit("/", 1)[0]
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))

        # 预设追番作品为 dropped：#watchMatches 不应展示
        worker.evaluate("""() => chrome.storage.local.set({
          watchList: [{
            key: 'title:葬送的芙莉莲', title: '葬送的芙莉莲', total: 28, policy: '', active: false, latest: 2,
            episodes: [{ number: 2, path: '/bangumi/play/ep1', at: 10, peak: 10, done: false }],
          }],
          watchStatuses: { 'title:葬送的芙莉莲': 'dropped' },
        })""")
        page.goto(base + "/hub.html")
        pw.expect(page.locator("#watchMatches")).to_be_hidden()

        # 恢复为在追状态：#watchMatches 应立即展示《葬送的芙莉莲》
        worker.evaluate("""() => chrome.storage.local.set({ watchStatuses: {} })""")
        pw.expect(page.locator("#watchMatches")).to_be_visible()
        pw.expect(page.locator("#watchMatchText")).to_contain_text("葬送的芙莉莲")

        # 测试 Service Worker 非法 apiBase 拦截、SET_BADGE 999+ 上限及 LOCAL_FEEDBACK 体积限制
        worker.evaluate("""() => chrome.storage.local.set({
          runMode: 'local_backend',
          apiBase: 'javascript:alert(1)',
        })""")
        health_res = page.evaluate("() => chrome.runtime.sendMessage({ type: 'HEALTH_CHECK' })")
        assert health_res["ok"] is False and "无效" in health_res["error"]

        qa_res = page.evaluate("""() => chrome.runtime.sendMessage({
          type: 'ASK_QA',
          payload: { pack_id: 'steins_gate', episode: 3, query: '谁是凶真' },
        })""")
        assert qa_res["ok"] is False and "无效" in qa_res["error"]

        badge_res = page.evaluate("() => chrome.runtime.sendMessage({ type: 'SET_BADGE', payload: { count: 1500 } })")
        assert badge_res["ok"] is True
        badge_text = page.evaluate("""async () => {
          const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
          return await chrome.action.getBadgeText({ tabId: tabs[0].id });
        }""")
        assert badge_text == "999+"

        bad_fb = page.evaluate("""() => chrome.runtime.sendMessage({
          type: 'LOCAL_FEEDBACK',
          payload: { junk: 'x'.repeat(5000) },
        })""")
        assert bad_fb["ok"] is False

        # 越界集号不能把档案解锁至大结局。
        worker.evaluate("""() => chrome.storage.local.set({
          watchList: [{
            key: 'pack:steins_gate', title: '命运石之门', total: 24, policy: '', active: true, latest: 99,
            episodes: [{ number: 99, path: '/bangumi/play/ep1', at: 10, peak: 10, done: false }],
          }],
        })""")
        sg_link = page.locator('.entry[data-id="steins_gate"] a.dossier-link')
        pw.expect(sg_link).to_have_attribute("href", "dossier.html?pack=steins_gate")
        sg_link.click()
        pw.expect(page.locator("#lockBadge")).to_contain_text("EP01")
        pw.expect(page.locator("#msLabel")).to_contain_text("0.0 秒")
        pw.expect(page.locator("#factCount")).to_have_text("0")
        page.go_back()

        # 验证本地后端不可达时，开启 offlineFallback 会将 ASK_QA 与 GET_RECAP 安全兜底至离线防剧透引擎
        worker.evaluate("""() => chrome.storage.local.set({
          runMode: 'local_backend',
          apiBase: 'http://127.0.0.1:59999',
          offlineFallback: true,
        })""")
        fb_qa = page.evaluate("""() => chrome.runtime.sendMessage({
          type: 'ASK_QA',
          payload: { pack_id: 'steins_gate', episode: 3, query: '谁是凶真' },
        })""")
        assert fb_qa["ok"] is True and fb_qa.get("fallback") is True
        assert fb_qa["data"]["answer"] and "Rounder" not in fb_qa["data"]["answer"]

        fb_recap = page.evaluate("""() => chrome.runtime.sendMessage({
          type: 'GET_RECAP',
          payload: { pack_id: 'steins_gate', from_ep: 1, to_ep: 5 },
        })""")
        assert fb_recap["ok"] is True and fb_recap.get("fallback") is True
        assert "命运石之门" in fb_recap["data"]["summary"]
        assert "Rounder" not in fb_recap["data"]["summary"] and "亲生女儿" not in fb_recap["data"]["summary"]

        worker.evaluate("""() => chrome.storage.local.set({ offlineFallback: false })""")
        no_fb_qa = page.evaluate("""() => chrome.runtime.sendMessage({
          type: 'ASK_QA',
          payload: { pack_id: 'steins_gate', episode: 3, query: '谁是凶真' },
        })""")
        assert no_fb_qa["ok"] is False
        assert not errors


def test_corrections_sanitization_and_export_safety(tmp_path):
    """验证纠错页脱敏过滤、统计 PII 遮罩与导出白名单安全性。"""
    script = r"""
    const assert = require('node:assert/strict');
    const { formatAnonymizedStats, sensitive, sanitizeExportRows } = require('./extension/corrections');

    // 1. 敏感信息识别（覆盖变形手机号、QQ/微信、外链、BiDi/零宽字符）
    for (const bad of [
      '138-1234-5678', '138 1234 5678', 'qq: 12345', 'vx: myid99',
      'wx：hello_1', 'mailto:test@example.com', 'tel:123456', 't.me/spoiler',
      '加v信联系', '企鹅群走起', 'abc\u202edef', '正常\u200b文字',
    ]) {
      assert.equal(sensitive(bad), true, `should flag sensitive: ${JSON.stringify(bad)}`);
    }
    // 普通弹幕不应误判
    for (const good of ['这集好燃', '2024-10-01', 'EP12作画神了', '01:23:45', '100%还原', 'v1.0']) {
      assert.equal(sensitive(good), false, `should not flag normal: ${JSON.stringify(good)}`);
    }

    // 2. 脱敏统计遮罩异常作品代号与标题，剔除非法 kind/非对象，保持总计一致
    const stats = formatAnonymizedStats([
      { work: 'A01', kind: 'fp', text: 'secret' },
      { work: 'user@example.com', kind: 'fn', text: 'secret2' },
      { work: 'B\n02\u202e', kind: 'fp', text: 'secret3' },
      { work: 'A01', kind: 'maybe', text: 'invalid' },
      null,
    ], '作品 13800138000 · 全部类型');
    assert.equal(stats.includes('user@example.com'), false);
    assert.equal(stats.includes('13800138000'), false);
    assert.equal(stats.includes('\u202e'), false);
    assert.equal(stats.includes('secret'), false);
    assert.equal(stats.includes('总计：3 条（误拦 2 条 · 漏拦 1 条）'), true);
    assert.equal(stats.includes('已脱敏'), true);
    assert.equal(formatAnonymizedStats(null).includes('总计：0 条'), true);

    // 3. 导出白名单字段剥离与敏感/畸形记录过滤
    const cleaned = sanitizeExportRows([
      { work: 'Demo', kind: 'fp', text: '普通吐槽', episode: 3, position_ms: 1200, risk_mode: 'protect', mode: 'generic', url: 'https://evil', token: 'abc' },
      { work: 'Demo', kind: 'fn', text: '加我138-1234-5678', episode: 3, position_ms: 1300 },
      { work: '123456', kind: 'fp', text: '正常文本', episode: 3, position_ms: 1400 },
      { work: 'Demo', kind: 'fp', text: '长'.repeat(97), episode: 3, position_ms: 1500 },
      { work: 'Demo', kind: 'fp', text: '负数时间', episode: 3, position_ms: -1 },
      { work: 'Demo', kind: 'invalid', text: '非法类型', episode: 3, position_ms: 100 },
    ]);
    assert.equal(cleaned.skipped, 5);
    assert.equal(cleaned.rows.length, 1);
    assert.equal('url' in cleaned.rows[0], false);
    assert.equal('token' in cleaned.rows[0], false);
    assert.equal(cleaned.rows[0].text, '普通吐槽');
    console.log('CORRECTIONS_SAFETY_OK');
    """
    proc = subprocess.run(
        ["node", "-e", script],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    assert "CORRECTIONS_SAFETY_OK" in proc.stdout

    # Chromium E2E：验证全敏感记录导出会被安全取消、混合记录只导出脱敏安全行且剥离多余字段
    pw = pytest.importorskip("playwright.sync_api")
    with pw.sync_playwright() as driver, driver.chromium.launch_persistent_context(
        str(tmp_path / "corr_safety"), channel="chromium", headless=True,
        args=[f"--disable-extensions-except={EXT}", f"--load-extension={EXT}"],
    ) as ctx:
        ctx.set_default_timeout(7000)
        errors = []
        worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        base = worker.url.rsplit("/", 1)[0]
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("dialog", lambda d: d.accept())

        poisoned = [
            {"work": "Demo", "kind": "fp", "text": "联系138-1234-5678", "episode": 1, "position_ms": 1000, "risk_mode": "protect", "mode": "generic"},
        ]
        worker.evaluate("corrections => chrome.storage.local.set({corrections})", poisoned)
        page.goto(base + "/corrections.html")
        pw.expect(page.locator("#export")).to_be_enabled()
        page.click("#export")
        pw.expect(page.locator("#savedStatus")).to_contain_text("已取消导出")

        mixed = poisoned + [
            {"work": "Demo", "kind": "fn", "text": "合法记录", "episode": 2, "position_ms": 2000, "risk_mode": "protect", "mode": "generic", "url": "https://leak"},
        ]
        worker.evaluate("corrections => chrome.storage.local.set({corrections})", mixed)
        pw.expect(page.locator("#saved .entry")).to_have_count(2)
        with page.expect_download() as dl:
            page.click("#export")
        exported = json.loads(dl.value.path().read_bytes())
        assert len(exported["rows"]) == 1
        assert exported["rows"][0]["text"] == "合法记录"
        assert "url" not in exported["rows"][0]
        pw.expect(page.locator("#savedStatus")).to_contain_text("已跳过 1 条")
        assert not errors


def test_hub_edge_cases_in_chromium(tmp_path):
    """验证知识包中心搜索规范化、hashchange 置顶、details 保持、部分失败警告与容错。"""
    pw = pytest.importorskip("playwright.sync_api")
    raw = json.loads(REGISTRY.read_bytes())
    target_ids = ["frieren_s1", "monster", "odd_taxi", "erased"]
    seed_body = (EXT / "assets/hub_seed.json").read_bytes()
    seed_obj = json.loads(seed_body)
    updated_frieren = json.dumps({**seed_obj, "description": "batch v2"}, ensure_ascii=False).encode()
    raw["revision"] += 1
    for p in raw["packs"]:
        if p["id"] == "frieren_s1":
            p.update(version="1.2.0", bytes=len(updated_frieren), sha256=hashlib.sha256(updated_frieren).hexdigest())
        elif p["id"] in target_ids[1:]:
            fake_bytes = b'{"bad":true}'
            p.update(version="2.0.0", bytes=len(fake_bytes), sha256=hashlib.sha256(fake_bytes).hexdigest())

    def serve(route):
        url = route.request.url
        if url == REMOTE + "extension/assets/registry.json":
            return route.fulfill(body=json.dumps(raw).encode(), content_type="application/json")
        if url == REMOTE + "hub/packs/frieren_s1.json":
            return route.fulfill(body=updated_frieren, content_type="application/json")
        if url == REMOTE + "hub/packs/monster.json":
            return route.fulfill(body=b'{"bad":false}', content_type="application/json")
        if url == REMOTE + "hub/packs/odd_taxi.json":
            return route.abort("failed")
        if url == REMOTE + "hub/packs/erased.json":
            return route.fulfill(status=500, body=b"err")
        route.abort()

    with pw.sync_playwright() as driver, driver.chromium.launch_persistent_context(
        str(tmp_path / "hub_edges"), channel="chromium", headless=True,
        args=[f"--disable-extensions-except={EXT}", f"--load-extension={EXT}"],
    ) as ctx:
        ctx.set_default_timeout(8000)
        ctx.route("https://**/*", serve)
        errors = []
        worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        base = worker.url.rsplit("/", 1)[0]
        # 预置一条损坏的 hubPacks 记录与正常可更新副本，页面不应崩溃
        steins = json.loads((PROJECT_ROOT / "data/packs/steins_gate.json").read_bytes())
        orig_reg = json.loads(REGISTRY.read_bytes())
        seed_entry = next(p for p in orig_reg["packs"] if p["id"] == "frieren_s1")
        monster_entry = next(p for p in orig_reg["packs"] if p["id"] == "monster")
        odd_entry = next(p for p in orig_reg["packs"] if p["id"] == "odd_taxi")
        erased_entry = next(p for p in orig_reg["packs"] if p["id"] == "erased")
        worker.evaluate("""([seed, m, o, e, sg]) => chrome.storage.local.set({
          hubPacks: {
            broken_item: null,
            frieren_s1: { entry: seed, pack: sg },
            monster: { entry: m, pack: sg },
            odd_taxi: { entry: o, pack: sg },
            erased: { entry: e, pack: sg },
          }
        })""", [seed_entry, monster_entry, odd_entry, erased_entry, steins])

        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(base + "/hub.html")
        pw.expect(page.locator('[data-id="frieren_s1"]')).to_be_visible()

        # 书名号与零宽字符搜索
        page.fill("#query", "《葬送的\u200b芙莉莲》")
        pw.expect(page.locator("#list article")).to_have_count(1)
        pw.expect(page.locator("#list article").first).to_have_attribute("data-id", "frieren_s1")
        page.fill("#query", "")

        # hashchange 动态置顶
        page.evaluate("location.hash = 'steins_gate'")
        pw.expect(page.locator("#list article").first).to_have_attribute("data-id", "steins_gate")
        pw.expect(page.locator('[data-id="steins_gate"]')).to_have_class("entry recommended")

        # details 展开状态在排序/重绘后保持
        page.locator('[data-id="frieren_s1"] summary').click()
        assert page.locator('[data-id="frieren_s1"] details').evaluate("el => el.open") is True
        page.select_option("#sortOrder", "title")
        assert page.locator('[data-id="frieren_s1"] details').evaluate("el => el.open") is True

        # 取消移除确认不应删除已安装副本
        page.once("dialog", lambda d: d.dismiss())
        page.locator('[data-id="frieren_s1"] .secondary').click()
        assert worker.evaluate("async () => Boolean((await chrome.storage.local.get('hubPacks')).hubPacks.frieren_s1)")

        # 批量更新部分失败：1 成功 + 3 失败 -> warn 样式 + “ 等”省略 + 友好网络错误文案
        page.click("#refresh")
        pw.expect(page.locator("#updateAll")).to_contain_text("一键更新全部 (4)")
        page.click("#updateAll")
        pw.expect(page.locator("#status")).to_have_class("warn")
        pw.expect(page.locator("#status")).to_contain_text("已更新并校验 1 部知识包")
        pw.expect(page.locator("#status")).to_contain_text("失败 3 部")
        pw.expect(page.locator("#status")).to_contain_text(" 等")
        assert "Failed to fetch" not in page.locator("#status").inner_text()

        # 窄屏无横向溢出
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert not errors


def test_start_sandbox_edge_cases_in_chromium(tmp_path):
    """验证指南页离线 INT8 沙盒空态重置、原因展示、策略联动、超长保护及模型加载失败态。"""
    pw = pytest.importorskip("playwright.sync_api")
    with pw.sync_playwright() as driver, driver.chromium.launch_persistent_context(
        str(tmp_path / "start_sandbox"), channel="chromium", headless=True,
        args=[f"--disable-extensions-except={EXT}", f"--load-extension={EXT}"],
    ) as ctx:
        ctx.set_default_timeout(7000)
        errors = []
        worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        base = worker.url.rsplit("/", 1)[0]
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(base + "/start.html")
        pw.expect(page.locator("#engine")).to_have_text("离线引擎就绪")
        pw.expect(page.locator("#sandboxBtn")).to_be_enabled()

        # 检测剧透示例应包含判定与来源说明，清空输入应重置为闲置提示
        page.fill("#sandboxInput", "真·凶·就·是·他")
        page.press("#sandboxInput", "Enter")
        pw.expect(page.locator("#sandboxResult")).to_have_attribute("data-blocked", "true")
        pw.expect(page.locator("#sandboxResult")).to_contain_text("将隐藏")
        page.fill("#sandboxInput", "")
        pw.expect(page.locator("#sandboxResult")).to_contain_text("纯本机 INT8 推理试测")
        assert page.locator("#sandboxResult").get_attribute("data-blocked") is None

        # 绕过 maxlength 填入超长文本应给出友好提示
        page.evaluate("() => { document.getElementById('sandboxInput').value = '剧'.repeat(100); }")
        page.click("#sandboxBtn")
        pw.expect(page.locator("#sandboxResult")).to_contain_text("最多 96 字")

        # 模拟模型文件 500 失败：应提示加载失败而非永远“仍在加载”
        fail_page = ctx.new_page()
        fail_page.on("pageerror", lambda e: errors.append(str(e)))
        fail_page.route("**/assets/textcnn_int8.bin", lambda r: r.fulfill(status=500, body=b"boom"))
        fail_page.goto(base + "/start.html")
        pw.expect(fail_page.locator("#engine")).to_contain_text("加载失败")
        pw.expect(fail_page.locator("#sandboxBtn")).to_be_disabled()
        fail_page.fill("#sandboxInput", "测试弹幕")
        fail_page.press("#sandboxInput", "Enter")
        pw.expect(fail_page.locator("#sandboxResult")).to_contain_text("加载失败")
        assert not errors




