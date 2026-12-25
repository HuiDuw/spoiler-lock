"""扩展端纯离线无剧透剧情档案 & 动态角色关系图谱测试（Node 单测 + Chromium 端到端测试）。"""

import json
import subprocess

import pytest

from spoiler_lock.config import PROJECT_ROOT


def test_dossier_snapshot_unit_zero_forward_leak():
    script = r"""
    const fs = require('node:fs');
    const assert = require('node:assert/strict');
    const D = require('./extension/dossier');
    const sg = JSON.parse(fs.readFileSync('./data/packs/steins_gate.json', 'utf8'));
    const tl = JSON.parse(fs.readFileSync('./data/packs/tide_letters.json', 'utf8'));

    // 《命运石之门》EP05 严格剔除未来人物档案、别名及未回收伏笔真相
    const s5 = D.buildDossierSnapshot(sg, 5);
    const dumped5 = JSON.stringify(s5);
    assert.ok(s5.nodes.some(n => n.id === 'kurisu'));
    for (const bad of ['Rounder', '闪光的指压师', '桶子的女儿', 'FB', '自尽']) {
      assert.ok(!dumped5.includes(bad), 'EP05 泄露词: ' + bad);
    }
    assert.ok(s5.foreshadowings.length > 0);
    assert.ok(s5.foreshadowings.every(f => f.status !== 'open' || (f.resolved_desc === null && f.resolved_ep === null)));

    // 推进到 EP16 后应解锁铃羽父女线信息
    const s16 = D.buildDossierSnapshot(sg, 16);
    const suzuha16 = s16.nodes.find(n => n.id === 'suzuha');
    assert.ok(suzuha16 && (suzuha16.summary.includes('桶子') || suzuha16.summary.includes('女儿')));

    // 《潮汐来信》秒级时间点过滤校验
    const tlEarly = D.buildDossierSnapshot(tl, 2, 16000);
    const tlLate = D.buildDossierSnapshot(tl, 2, 20000);
    assert.ok(tlLate.facts.length >= tlEarly.facts.length);

    // 交互式过滤（搜索/聚焦/伏笔筛选）绝不检索到未解锁的未来事实
    const fKurisu = D.filterDossierSnapshot(s5, { query: '红莉栖' });
    assert.ok(fKurisu.nodes.some(n => n.id === 'kurisu'));
    assert.ok(fKurisu.facts.length >= 1);

    const fFuture = D.filterDossierSnapshot(s5, { query: '桶子的女儿' });
    assert.equal(fFuture.nodes.length, 0);
    assert.equal(fFuture.facts.length, 0);
    assert.equal(fFuture.foreshadowings.length, 0);

    const fFocus = D.filterDossierSnapshot(s5, { focusNodeId: 'kurisu' });
    assert.equal(fFocus.focusNodeId, 'kurisu');
    assert.ok(fFocus.focusNeighborIds.includes('kurisu'));
    assert.ok(fFocus.facts.length > 0 && fFocus.facts.length <= s5.facts.length);

    const fOpenFs = D.filterDossierSnapshot(s16, { foreshadowStatus: 'open' });
    assert.ok(fOpenFs.foreshadowings.every(f => f.status === 'open'));
    const fResolvedFs = D.filterDossierSnapshot(s16, { foreshadowStatus: 'resolved' });
    assert.ok(fResolvedFs.foreshadowings.every(f => f.status === 'resolved'));

    // 导出矢量关系图 SVG 严格仅包含当前解锁快照且零前向泄露
    const svg5 = D.buildExportSvgMarkup(s5);
    assert.ok(svg5.includes('<svg') && svg5.includes('命运石之门') && svg5.includes('EP05'));
    assert.ok(svg5.includes('冈部伦太郎'));
    for (const bad of ['Rounder', '桶子的女儿', 'FB', '自尽']) {
      assert.ok(!svg5.includes(bad), 'SVG 导出泄露词: ' + bad);
    }

    // 导出 Markdown 无剧透笔记严格剔除未来信息与未回收伏笔真相
    const md5 = D.exportDossierMarkdown(s5);
    assert.ok(md5.includes('《命运石之门》无剧透剧情档案（截至 EP05）'));
    assert.ok(md5.includes('冈部伦太郎'));
    assert.ok(md5.includes('悬而未决'));
    for (const bad of ['约翰·提托是铃羽', '闪光的指压师', 'Rounder', '桶子的女儿', 'FB', '自尽']) {
      assert.ok(!md5.includes(bad), 'Markdown 导出泄露词: ' + bad);
    }

    // 逐集变化统计仅读取当前及之前集数，绝不泄露未来条目
    const d5 = D.computeEpisodeDelta(sg, 5);
    assert.equal(d5.episode, 5);
    assert.ok(!JSON.stringify(d5).includes('Rounder') && !JSON.stringify(d5).includes('桶子的女儿'));
    const d14 = D.computeEpisodeDelta(sg, 14);
    assert.equal(d14.episode, 14);
    assert.ok(d14.newFactIds.length >= 1 && d14.newAliases.length >= 1 && d14.resolvedFsIds.length >= 1);

    // 秒级关系边严格过滤：同集未到 valid_from_ms 时不得提前泄露或计入本集新增
    const timedPack = {
      pack_id: 'timed_edges',
      title: '秒级关系测试',
      total_episodes: 3,
      entities: [
        { id: 'a', name: '甲', role_type: 'character', revealed_at_ep: 1, aliases: [], profiles: [] },
        { id: 'b', name: '乙', role_type: 'character', revealed_at_ep: 1, aliases: [], profiles: [] },
      ],
      edges: [
        { id: 'e_ep1', source: 'a', target: 'b', relation: '搭档', valid_from_ep: 1 },
        { id: 'e_ep2_late', source: 'a', target: 'b', relation: '宿敌', valid_from_ep: 2, valid_from_ms: 18000 },
      ],
      facts: [],
      foreshadowings: [],
    };
    const teEarly = D.buildDossierSnapshot(timedPack, 2, 16000);
    assert.deepEqual(teEarly.edges.map(e => e.id), ['e_ep1']);
    const tdEarly = D.computeEpisodeDelta(timedPack, 2, 16000);
    assert.deepEqual(tdEarly.newEdgeIds, []);

    const teLate = D.buildDossierSnapshot(timedPack, 2, 20000);
    assert.deepEqual(teLate.edges.map(e => e.id), ['e_ep1', 'e_ep2_late']);
    assert.equal(teLate.edges[1].valid_from_ms, 18000);
    const tdLate = D.computeEpisodeDelta(timedPack, 2, 20000);
    assert.deepEqual(tdLate.newEdgeIds, ['e_ep2_late']);

    const teEnd = D.buildDossierSnapshot(timedPack, 2, null);
    assert.deepEqual(teEnd.edges.map(e => e.id), ['e_ep1', 'e_ep2_late']);

    // 单字母/短英文别名聚焦与 Emoji SVG 截断防孤立代理对验证
    const boundaryPack = {
      pack_id: 'boundary_emoji',
      title: '边界测试🔥',
      total_episodes: 1,
      entities: [
        { id: 'ent_l', name: '神秘人🔥A🔥B🔥C', role_type: 'character', revealed_at_ep: 1, aliases: [{ alias: 'L', revealed_at_ep: 1 }], profiles: [] },
        { id: 'ent_b', name: '搭档', role_type: 'character', revealed_at_ep: 1, aliases: [], profiles: [] },
      ],
      edges: [
        { id: 'e_emoji', source: 'ent_l', target: 'ent_b', relation: '十二个字的关系加上🔥测试尾巴', valid_from_ep: 1 },
      ],
      facts: [
        { id: 'f_noise', revealed_at_ep: 1, tags: [], summary: 'hello world 日常对白' },
        { id: 'f_hit', revealed_at_ep: 1, tags: [], summary: 'L 展开了独立调查' },
      ],
      foreshadowings: [],
    };
    const bSnap = D.buildDossierSnapshot(boundaryPack, 1);
    const bFocus = D.filterDossierSnapshot(bSnap, { focusNodeId: 'ent_l' });
    assert.deepEqual(bFocus.facts.map(f => f.id), ['f_hit']);
    const bSvg = D.buildExportSvgMarkup(bSnap);
    assert.ok(!/(?:[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF])/.test(bSvg));
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


def test_dossier_requires_unambiguous_continuous_progress():
    script = r"""
    const assert = require('node:assert/strict');
    const {dossierProgress} = require('./extension/shelf');
    const D = require('./extension/dossier');
    const sg = require('./data/packs/steins_gate.json');
    const entries = require('./extension/assets/registry.json').packs;
    const ep = (number,done=true,at=1200,peak=at) => ({number,at,peak,done,path:'/bangumi/play/ep'+number});
    const row = (...episodes) => ({key:'pack:steins_gate',title:sg.title,total:24,policy:'',active:true,
      latest:episodes.at(-1).number,episodes});
    const progress = (r,extra={},catalog=entries) => dossierProgress(sg,{watchList:[r],...extra},catalog);
    const two = row(ep(1),ep(2));
    assert.deepEqual(progress(two),{episode:2,ms:null});
    assert.deepEqual(progress(row(ep(1),ep(3))),{episode:1,ms:null});
    assert.deepEqual(progress(row(ep(1),ep(2,false,5,100),ep(3))),{episode:2,ms:5000});
    assert.deepEqual(progress(row(ep(1,false,0,200))),{episode:1,ms:0});
    assert.deepEqual(progress(row(ep(2),ep(1,true,12))),{episode:1,ms:12000});
    assert.deepEqual(progress(row(ep(1),ep(2,true,8,1200))),{episode:2,ms:8000});
    assert.equal(progress(row(ep(5))),null);
    assert.equal(progress(row(ep(1),ep(99))),null);
    assert.equal(progress(row(ep(1),ep(1))),null);
    assert.equal(progress({...two,total:12}),null);
    assert.equal(progress({...two,key:'pack:another_season'}),null);
    assert.equal(progress(two,{watchStatuses:{[two.key]:'hold'}}),null);
    assert.equal(progress(two,{watchStatuses:{[two.key]:'dropped'}}),null);
    assert.deepEqual(progress(two,{watchUpdates:{[two.key]:{skipped:[2],confirmed:[1,2,3,4]}}}),
      {episode:1,ms:null});
    assert.equal(progress(row(ep(3)),{watchNotes:{[two.key]:{reference:{status:'done',episode:24,total:24}}}}),null);
    const titleRow = {...two,key:'title:'+sg.title};
    assert.deepEqual(progress(titleRow),{episode:2,ms:null});
    assert.equal(progress({...titleRow,title:sg.title+' 第二季'}),null);
    assert.equal(progress({...titleRow,title:sg.title+' 第1集'}),null);
    assert.equal(progress(titleRow,{watchSources:{[titleRow.key]:{title:sg.title+' 0'}}}),null);
    assert.equal(progress(titleRow,{},[...entries,{id:'other',title:sg.title}]),null);
    assert.equal(progress(titleRow,{watchList:[titleRow,{...titleRow,key:'ss:1'}],
      watchSources:{'ss:1':{title:sg.title,eps:24}}}),null);
    const point = q => D.playerPoint(new URLSearchParams('pack=steins_gate&'+q),sg);
    assert.deepEqual(point('ep=6&ms=0'),{episode:6,ms:0});
    assert.deepEqual(point('ep=6&end=1'),{episode:6,ms:null});
    for (const q of ['ep=99&ms=0','ep=4','ep=4&ms=','ep=4&ms=bad','ep=4&ms=-1','ep=4&ms=604800001',
      'ep=4&ms=1&end=1','ep=2&ep=6&ms=1','ep=4&end=0','ep=4&pack=other&ms=5','ep=5.5&ms=0'])
      assert.equal(point(q),null,q);
    const tl = require('./data/packs/tide_letters.json');
    const early = D.buildDossierSnapshot(tl,2,16799);
    const after = D.buildDossierSnapshot(tl,2,16800);
    assert.equal(early.facts.length,2);
    assert.equal(after.facts.length,3);
    const hidden = after.facts[2].summary;
    assert.equal(D.filterDossierSnapshot(early,{query:hidden}).facts.length,0);
    assert.equal(D.exportDossierMarkdown(early).includes(hidden),false);
    assert.ok(D.exportDossierMarkdown(after).includes(hidden));
    assert.ok(D.buildExportSvgMarkup(early).includes("EP02 · 16.799 秒"));
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


def test_dossier_e2e_from_bilibili_player_drawer(tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    extension = PROJECT_ROOT / "extension"
    with pw.sync_playwright() as driver, driver.chromium.launch_persistent_context(
        str(tmp_path / "profile"), channel="chromium", headless=True,
        args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
    ) as ctx:
        ctx.set_default_timeout(8000)
        errors = []
        ctx.on("page", lambda p: p.on("pageerror", lambda err: errors.append(str(err))))

        player = ctx.new_page()
        player.route("https://**/*", lambda route: route.fulfill(
            body="<title>命运石之门 第6集_哔哩哔哩</title><body><video></video></body>",
            content_type="text/html; charset=utf-8",
        ) if "/bangumi/play/" in route.request.url else route.abort())
        player.goto("https://www.bilibili.com/bangumi/play/ep106")
        player.click("#sl-fab")
        pw.expect(player.locator("#sl-dossier")).to_be_enabled()

        with ctx.expect_page() as opened:
            player.click("#sl-dossier")
        dossier = opened.value
        # 第6集播放至 0 秒（正在看第6集，position_ms=0）：仅解锁前5集及第6集0秒前事实
        pw.expect(dossier.locator("#lockBadge")).to_contain_text("EP06")
        pw.expect(dossier.locator("#msLabel")).to_contain_text("0.0 秒")
        pw.expect(dossier.locator("#graphSvg .svg-node")).not_to_have_count(0)

        text_ep5 = dossier.locator("body").inner_text()
        assert "Rounder" not in text_ep5
        assert "桶子的女儿" not in text_ep5

        # 点击节点聚焦角色档案与关联边高亮；支持 Escape 取消聚焦与 Enter 键盘聚焦
        dossier.locator("#graphSvg .svg-node").first.click()
        pw.expect(dossier.locator("#nodeDetail")).to_contain_text("登场")
        pw.expect(dossier.locator("#graphSvg .svg-node[data-focused='true']")).to_have_count(1)
        pw.expect(dossier.locator("#clearFocusBtn")).to_be_visible()
        dossier.keyboard.press("Escape")
        pw.expect(dossier.locator("#graphSvg .svg-node[data-focused='true']")).to_have_count(0)
        dossier.locator("#graphSvg .svg-node").first.press("Enter")
        pw.expect(dossier.locator("#graphSvg .svg-node[data-focused='true']")).to_have_count(1)
        dossier.click("#clearFocusBtn")
        pw.expect(dossier.locator("#graphSvg .svg-node[data-focused='true']")).to_have_count(0)

        # 即时无剧透搜索：输入 EP05 已解锁词应命中；输入未解锁词条返回 0 命中；筛选未回收伏笔
        dossier.fill("#dossierSearch", "红莉栖")
        assert int(dossier.locator("#factCount").inner_text()) >= 1
        dossier.fill("#dossierSearch", "桶子的女儿")
        assert int(dossier.locator("#factCount").inner_text()) == 0
        dossier.click("#clearSearchBtn")
        assert int(dossier.locator("#factCount").inner_text()) > 0

        dossier.click('.fs-filter-btn[data-fs-filter="open"]')
        pw.expect(dossier.locator('.fs-filter-btn[data-fs-filter="open"]')).to_have_attribute("aria-pressed", "true")

        # 导出 SVG / PNG 图谱触发验证（关系文字带胶囊衬底）
        pw.expect(dossier.locator("#graphSvg rect.edge-pill")).not_to_have_count(0)
        with dossier.expect_download() as dl_svg:
            dossier.click("#exportSvgBtn")
        assert dl_svg.value.suggested_filename.endswith(".svg")
        pw.expect(dossier.locator("#exportPngBtn")).to_be_visible()
        dossier.click("#exportPngBtn")

        # 拖动进度滑块至 EP16，并用步进按钮切换至 EP14 验证本集高亮与摘要条
        dossier.locator("#epSlider").fill("16")
        dossier.locator("#epSlider").dispatch_event("input")
        pw.expect(dossier.locator("#lockBadge")).to_contain_text("EP06")
        pw.expect(dossier.locator("#revealEpBtn")).to_contain_text("第 16 集末")
        assert "桶子的女儿" not in dossier.locator("body").inner_text()
        dossier.click("#revealEpBtn")
        pw.expect(dossier.locator("#lockBadge")).to_contain_text("EP16")
        dossier.click("#prevEpBtn")
        pw.expect(dossier.locator("#lockBadge")).to_contain_text("EP15")
        dossier.click("#prevEpBtn")
        pw.expect(dossier.locator("#lockBadge")).to_contain_text("EP14")
        pw.expect(dossier.locator("#deltaSummary")).to_contain_text("EP14 本集新解锁")
        pw.expect(dossier.locator(".item.is-new")).not_to_have_count(0)
        dossier.click("#nextEpBtn")
        pw.expect(dossier.locator("#lockBadge")).to_contain_text("EP15")
        dossier.keyboard.press("Alt+ArrowLeft")
        pw.expect(dossier.locator("#lockBadge")).to_contain_text("EP15")
        dossier.click('.fs-filter-btn[data-fs-filter="all"]')
        assert int(dossier.locator("#factCount").inner_text()) > 0
        dossier.click("#resetEpBtn")
        pw.expect(dossier.locator("#lockBadge")).to_contain_text("播放器进度")
        pw.expect(dossier.locator("#lockBadge")).to_contain_text("EP06")
        pw.expect(dossier.locator("#msLabel")).to_contain_text("0.0 秒")
        assert not errors


def test_dossier_watchlist_sync_and_markdown_export(tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    extension = PROJECT_ROOT / "extension"
    with pw.sync_playwright() as driver, driver.chromium.launch_persistent_context(
        str(tmp_path / "sync_profile"), channel="chromium", headless=True,
        args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
    ) as ctx:
        ctx.set_default_timeout(8000)
        worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        ext_id = worker.url.split("/")[2]
        worker.evaluate("""async () => {
          await chrome.storage.local.set({
            watchList: [{
              key: 'pack:steins_gate', title: '命运石之门', total: 24, latest: 5, active: true, policy: '',
              episodes: [1,2,3,4,5].map(number => ({number,path:'/bangumi/play/ep'+number,at:1200,peak:1200,done:true})),
            }],
            watchSources: {},
          });
        }""")
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.goto(f"chrome-extension://{ext_id}/dossier.html?pack=steins_gate", wait_until="domcontentloaded")
        pw.expect(page.locator("#lockBadge")).to_contain_text("已同步追番")
        pw.expect(page.locator("#lockBadge")).to_contain_text("EP05")
        with page.expect_download() as dl_md:
            page.click("#exportMdBtn")
        assert dl_md.value.suggested_filename == "spoilerlock-dossier-steins_gate-ep05.md"

        page.evaluate("""() => {
          window.__copiedDossier = '';
          Object.defineProperty(navigator, 'clipboard', {
            configurable: true,
            value: { writeText: async t => { window.__copiedDossier = String(t); } },
          });
        }""")
        page.click("#copyMdBtn")
        pw.expect(page.locator("#copyMdBtn")).to_have_text("已复制 ✓")
        copied = page.evaluate("window.__copiedDossier")
        assert "《命运石之门》无剧透剧情档案（截至 EP05）" in copied
        for bad in ("Rounder", "桶子的女儿", "FB"):
            assert bad not in copied
        # Removing a watch record in a different tab must also restrict an already open dossier.
        worker.evaluate("() => chrome.storage.local.remove('watchList')")
        pw.expect(page.locator("#lockBadge")).to_contain_text("起点保护")
        pw.expect(page.locator("#factCount")).to_have_text("0")
        page.click("#copyMdBtn")
        copied = page.evaluate("window.__copiedDossier")
        assert "EP01 · 0 秒" in copied and "冈部伦太郎" not in copied
        assert not errors


def test_dossier_partial_episode_search_export_switch_and_bad_links(tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    extension = PROJECT_ROOT / "extension"
    with pw.sync_playwright() as driver, driver.chromium.launch_persistent_context(
        str(tmp_path / "profile"), channel="chromium", headless=True,
        args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
    ) as ctx:
        ctx.set_default_timeout(8000)
        worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        url = worker.url.rsplit("/", 1)[0] + "/dossier.html"
        row = {
            "key": "pack:tide_letters", "title": "潮汐来信", "total": 2, "policy": "", "active": True, "latest": 2,
            "episodes": [
                {"number": 1, "path": "/bangumi/play/ep1", "at": 90, "peak": 90, "done": True},
                {"number": 2, "path": "/bangumi/play/ep2", "at": 16, "peak": 90, "done": False},
            ],
        }
        store = "row => chrome.storage.local.set({watchList:[row]})"
        worker.evaluate(store, row)
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.goto(url + "?pack=tide_letters")
        pw.expect(page.locator("#msLabel")).to_contain_text("16.0 秒")
        pw.expect(page.locator("#factCount")).to_have_text("2")
        hidden = json.loads((PROJECT_ROOT / "data/packs/tide_letters.json").read_text(encoding="utf-8"))["facts"][2]["summary"]
        page.fill("#dossierSearch", hidden)
        pw.expect(page.locator("#factCount")).to_have_text("0")
        page.click("#clearSearchBtn")
        with page.expect_download() as download:
            page.click("#exportMdBtn")
        md = download.value.path().read_text(encoding="utf-8")
        assert hidden not in md and "EP02 · 16 秒" in md
        row["episodes"][1]["at"] = 17
        worker.evaluate(store, row)
        pw.expect(page.locator("#factCount")).to_have_text("3")
        row["episodes"][1]["at"] = 0
        worker.evaluate(store, row)
        pw.expect(page.locator("#factCount")).to_have_text("2")
        page.click("#prevEpBtn")
        page.click("#nextEpBtn")
        pw.expect(page.locator("#msLabel")).to_contain_text("0.0 秒")
        page.click("#revealEpBtn")
        pw.expect(page.locator("#factCount")).to_have_text("4")
        assert worker.evaluate("async () => (await chrome.storage.local.get('watchList')).watchList") == [row]
        page.select_option("#packSelect", "steins_gate")
        pw.expect(page.locator("#factCount")).to_have_text("0")
        page.select_option("#packSelect", "tide_letters")
        pw.expect(page.locator("#factCount")).to_have_text("2")
        for query in ("pack=tide_letters&ep=2", "pack=tide_letters&ep=99&ms=1000", "pack=tide_letters&ep=2&ms=bad",
                      "pack=constructor&ep=2&ms=90000", "ep=2&ms=90000"):
            page.goto(url + "?" + query)
            pw.expect(page.locator("#lockBadge")).to_contain_text("起点保护")
            pw.expect(page.locator("#msLabel")).to_contain_text("0.0 秒")
            pw.expect(page.locator("#factCount")).to_have_text("0")
        assert not errors


def test_dossier_core_boundaries_layout_highlight_and_export_unit():
    script = r"""
    const assert = require('node:assert/strict');
    const D = require('./extension/dossier');

    // 1. 时间切片与超界集数容错：非法时间戳 fail-closed，小数/负数/NaN/Infinity 集数安全钳制
    const pack = {
      pack_id: 'edge_case',
      title: '边界\u0007测试\n标题',
      total_episodes: 3,
      entities: [
        {
          id: 'n1', name: '甲🔥', role_type: 'character', revealed_at_ep: 1, revealed_at_ms: 0,
          aliases: [{ alias: '旧名', revealed_at_ep: 1, revealed_at_ms: 1000 }],
          profiles: [
            { revealed_at_ep: 1, summary: 'EP01 档案 A' },
            { revealed_at_ep: 1, summary: 'EP01 档案 B' },
            { revealed_at_ep: 2, revealed_at_ms: '', summary: '空字符串毫秒不得泄露' },
            { revealed_at_ep: 2, revealed_at_ms: 5000, summary: 'EP02 5秒档案' },
          ],
        },
        { id: 'n2', name: '乙', role_type: 'character', revealed_at_ep: 1, revealed_at_ms: 0, aliases: [], profiles: [] },
      ],
      edges: [
        { id: 'e_self', source: 'n1', target: 'n1', relation: '自我怀疑', valid_from_ep: 1 },
        { id: 'e_p1', source: 'n1', target: 'n2', relation: '合作', valid_from_ep: 1 },
        { id: 'e_p2', source: 'n2', target: 'n1', relation: '暗中监视对方', valid_from_ep: 1 },
        { id: 'e_exp', source: 'n1', target: 'n2', relation: '临时约定', valid_from_ep: 1, valid_to_ep: 2, valid_to_ms: 4000 },
        { id: 'e_empty_to', source: 'n1', target: 'n2', relation: '空结束集', valid_from_ep: 1, valid_to_ep: '' },
      ],
      facts: [
        { id: 'f1', revealed_at_ep: 1, revealed_at_ms: 1000, tags: ['EP01'], summary: '第一行\n第二行' },
        { id: 'f2_str_ms', revealed_at_ep: 2, revealed_at_ms: '', tags: [], summary: '字符串毫秒' },
        { id: 'f2_zero', revealed_at_ep: 2, revealed_at_ms: 0, tags: [], summary: '零毫秒事实' },
        { id: 'f2_late', revealed_at_ep: 2, revealed_at_ms: 10000, tags: [], summary: '十秒事实' },
      ],
      foreshadowings: [
        { id: 'fs_nodesc', title: '无说明回收', planted_ep: 1, planted_desc: '埋下线索\n换行', resolved_ep: 2, resolved_desc: '' },
      ],
    };

    const sFloat = D.buildDossierSnapshot(pack, 2.9, 6000);
    assert.equal(sFloat.episode, 2);
    assert.equal(sFloat.nodes[0].summary, 'EP02 5秒档案');
    assert.ok(!sFloat.edges.some(e => e.id === 'e_exp'), '超过 valid_to_ms 的边应已失效');
    assert.ok(sFloat.edges.some(e => e.id === 'e_empty_to'), '空字符串 valid_to_ep 不得误删边');
    assert.deepEqual(sFloat.facts.map(f => f.id), ['f1', 'f2_zero']);

    const sInvalidMs = D.buildDossierSnapshot(pack, 2, -50);
    assert.equal(sInvalidMs.position_ms, 0);
    assert.deepEqual(sInvalidMs.facts.map(f => f.id), ['f1'], '非法负时间戳不得泄露同集 0ms 事实');
    const sNaNMs = D.buildDossierSnapshot(pack, 2, Number.NaN);
    assert.deepEqual(sNaNMs.facts.map(f => f.id), ['f1'], 'NaN 时间戳不得泄露同集事实');
    const sInfMs = D.buildDossierSnapshot(pack, 2, Number.POSITIVE_INFINITY);
    assert.deepEqual(sInfMs.facts.map(f => f.id), ['f1'], 'Infinity 时间戳不得泄露同集事实');
    const sBadStrMs = D.buildDossierSnapshot(pack, 2, 'bad');
    assert.deepEqual(sBadStrMs.facts.map(f => f.id), ['f1'], '字符串时间戳不得泄露同集事实');

    assert.equal(D.buildDossierSnapshot(pack, 99).episode, 3);
    assert.equal(D.buildDossierSnapshot(pack, -5).episode, 1);
    assert.equal(D.buildDossierSnapshot(pack, Number.NaN).episode, 1);
    assert.equal(D.buildDossierSnapshot(null, 1).position_ms, null);
    assert.equal(D.isVisible({ revealed_at_ep: 1, revealed_at_ms: false }, 1, 0), false);
    assert.equal(D.isVisible({ revealed_at_ep: 1, revealed_at_ms: '' }, 1, 0), false);
    assert.equal(D.scopeLabel({ episode: 2, position_ms: Number.NaN }), 'EP02');
    assert.equal(D.scopeLabel({ episode: 2.7, position_ms: -10 }), 'EP02');

    // 2. playerPoint 容错：允许无关附加参数，拒绝无效包/缺失集数/超界集数
    assert.deepEqual(D.playerPoint(new URLSearchParams('pack=edge_case&ep=2&ms=500&utm_source=test'), pack), { episode: 2, ms: 500 });
    assert.equal(D.playerPoint(new URLSearchParams('pack=edge_case&ep=1&ms=0'), { pack_id: 'edge_case', total_episodes: 0 }), null);
    assert.equal(D.playerPoint(null, pack), null);
    assert.equal(D.playerPoint(new URLSearchParams('pack=edge_case&ep=2&ms=0'), null), null);

    // 3. computeEpisodeDelta 在非法时间戳下不得泄露同集别名
    const deltaPack = {
      ...pack,
      entities: [{ ...pack.entities[0], aliases: [{ alias: 'ep2秘密别名', revealed_at_ep: 2, revealed_at_ms: 0 }] }],
    };
    assert.deepEqual(D.computeEpisodeDelta(deltaPack, 2, -1).newAliases, []);
    assert.equal(D.computeEpisodeDelta(deltaPack, 2, 0).newAliases.length, 1);

    // 4. SVG 关系网布局避让：自环、平行边曲线分离、多节点密集标签不越界且无矩形重叠
    const { pos: pSmall, placedEdges: peSmall } = D.layoutGraphData(sFloat, 680, 420, 0);
    const selfEdge = peSmall.find(it => it.edge.id === 'e_self');
    assert.ok(selfEdge && selfEdge.isSelfLoop && selfEdge.pathD && selfEdge.pathD.startsWith('M '));
    const n1p = pSmall.get('n1');
    assert.ok(Math.hypot(selfEdge.mx - n1p.x, selfEdge.my - n1p.y) > 20, '自环标签不得覆盖节点中心');
    const par1 = peSmall.find(it => it.edge.id === 'e_p1');
    const par2 = peSmall.find(it => it.edge.id === 'e_p2');
    assert.ok(par1.pathD && par2.pathD && par1.pathD !== par2.pathD, '平行边应分配不同弧线路径');

    const denseSnap = {
      nodes: Array.from({ length: 8 }, (_, i) => ({ id: 'c' + i, name: '角色' + i, revealed_at_ep: 1, aliases: [] })),
      edges: Array.from({ length: 12 }, (_, i) => ({
        id: 'de' + i,
        source: 'c' + (i % 8),
        target: 'c' + ((i + 1 + (i >= 8 ? 2 : 0)) % 8),
        relation: '第' + (i + 1) + '集同场协作',
      })),
    };
    const { placedEdges: densePlaced } = D.layoutGraphData(denseSnap, 680, 420, 0);
    for (const item of densePlaced) {
      assert.ok(item.mx - item.pillW / 2 >= 0 && item.mx + item.pillW / 2 <= 680, '标签横坐标越界: ' + item.label);
      assert.ok(item.my - item.pillH / 2 >= 0 && item.my + item.pillH / 2 <= 420, '标签纵坐标越界: ' + item.label);
    }

    // 5. filterDossierSnapshot 容错（null options）与 NFKC 搜索高亮分段
    assert.equal(D.filterDossierSnapshot(sFloat, null).nodes.length, 2);
    const segNfkc = D.splitHighlightSegments('在ＥＰ０５见到[a+b]🔥', 'ep05');
    assert.deepEqual(segNfkc.filter(s => s.match).map(s => s.text), ['ＥＰ０５']);
    const segMeta = D.splitHighlightSegments('公式 [a+b] 成立', '[A+B]');
    assert.deepEqual(segMeta.filter(s => s.match).map(s => s.text), ['[a+b]']);
    const segEmoji = D.splitHighlightSegments('你好🔥世界', '🔥');
    assert.deepEqual(segEmoji, [
      { text: '你好', match: false },
      { text: '🔥', match: true },
      { text: '世界', match: false },
    ]);

    // 6. SVG 控制字符清洗 / 尺寸钳制 / Markdown 单行化与无说明已回收伏笔 / 安全文件名
    const svgXml = D.buildExportSvgMarkup(sFloat, { width: -500, height: 99999 });
    assert.ok(!svgXml.includes('\u0007'), 'SVG 应剔除 XML 1.0 非法控制字符');
    assert.ok(svgXml.includes('width="320" height="4096"'));
    assert.ok(svgXml.includes('<path d="M '));

    const mdFloat = D.exportDossierMarkdown(sFloat);
    assert.ok(mdFloat.includes('悬而未决'), '同集缺少 resolved_ms 时在集内秒级切片下不得提前标记已回收');
    assert.ok(mdFloat.includes('**[EP01]** 第一行 第二行'), '多行事实应折叠为单行避免破坏列表');
    const sEp2End = D.buildDossierSnapshot(pack, 2, null);
    const mdEnd = D.exportDossierMarkdown(sEp2End);
    assert.ok(mdEnd.includes('[已回收 · EP2] **无说明回收**：埋下线索 换行'), '已回收但无描述的伏笔不得误标为悬而未决');
    assert.ok(!mdEnd.includes('悬而未决'));

    assert.equal(D.sanitizeFilenamePart('../evil:pack/a*b?'), 'evil_pack_a_b');
    assert.equal(D.sanitizeFilenamePart('..'), 'dossier');
    assert.equal(D.sanitizeFilenamePart('steins_gate'), 'steins_gate');
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


def test_dossier_e2e_highlight_keyboard_nav_png_export_and_url_revoke(tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    extension = PROJECT_ROOT / "extension"
    with pw.sync_playwright() as driver, driver.chromium.launch_persistent_context(
        str(tmp_path / "profile"), channel="chromium", headless=True,
        args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
    ) as ctx:
        ctx.set_default_timeout(8000)
        worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        url = worker.url.rsplit("/", 1)[0] + "/dossier.html"
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))

        # 1. 非法/超界集数 URL 应明确提示回退至起点保护
        page.goto(url + "?pack=tide_letters&ep=99&ms=1000")
        pw.expect(page.locator("#lockBadge")).to_contain_text("起点保护")
        pw.expect(page.locator("#statusMsg")).to_be_visible()
        pw.expect(page.locator("#statusMsg")).to_contain_text("无效")

        # 2. 合法链接携带无关附加参数应正常定位到秒级进度
        page.goto(url + "?pack=tide_letters&ep=2&ms=16800&utm_source=test")
        pw.expect(page.locator("#lockBadge")).to_contain_text("播放器进度")
        pw.expect(page.locator("#msLabel")).to_contain_text("16.8 秒")
        pw.expect(page.locator("#factCount")).to_have_text("3")

        # 3. 快捷键 `/` 聚焦搜索框 + 搜索高亮 <mark class="sl-hl"> + 防 XSS 注入
        page.keyboard.press("/")
        assert page.evaluate("document.activeElement?.id") == "dossierSearch"
        page.fill("#dossierSearch", "灯塔")
        pw.expect(page.locator("#factsList mark.sl-hl").first).to_have_text("灯塔")
        page.fill("#dossierSearch", "<img src=x onerror=window.__xss=1>")
        pw.expect(page.locator("#factCount")).to_have_text("0")
        assert page.evaluate("Boolean(window.__xss)") is False
        page.click("#clearSearchBtn")

        # 4. SVG 节点键盘导航：Enter 聚焦后保留焦点，ArrowRight 切换节点不改集数
        nodes = page.locator("#graphSvg .svg-node")
        pw.expect(nodes).to_have_count(3)
        first_id = nodes.first.get_attribute("data-node-id")
        nodes.first.focus()
        page.keyboard.press("Enter")
        pw.expect(page.locator("#graphSvg .svg-node[data-focused='true']")).to_have_count(1)
        assert page.evaluate("document.activeElement?.getAttribute('data-node-id')") == first_id
        page.keyboard.press("ArrowRight")
        second_id = page.evaluate("document.activeElement?.getAttribute('data-node-id')")
        assert second_id and second_id != first_id
        pw.expect(page.locator("#lockBadge")).to_contain_text("EP02")
        page.keyboard.press("Home")
        assert page.evaluate("document.activeElement?.getAttribute('data-node-id')") == first_id
        page.keyboard.press("Escape")
        pw.expect(page.locator("#graphSvg .svg-node[data-focused='true']")).to_have_count(0)

        # 5. SVG 与 PNG 导出均可真实下载且所有 Object URL 都会被释放
        page.evaluate("""() => {
          window.__createdUrls = [];
          window.__revokedUrls = [];
          const origCreate = URL.createObjectURL.bind(URL);
          const origRevoke = URL.revokeObjectURL.bind(URL);
          URL.createObjectURL = blob => {
            const u = origCreate(blob);
            window.__createdUrls.push(u);
            return u;
          };
          URL.revokeObjectURL = u => {
            window.__revokedUrls.push(u);
            return origRevoke(u);
          };
        }""")
        with page.expect_download() as dl_svg:
            page.click("#exportSvgBtn")
        assert dl_svg.value.suggested_filename == "spoilerlock-dossier-tide_letters-ep02.svg"
        svg_bytes = dl_svg.value.path().read_bytes()
        assert b"<svg" in svg_bytes

        with page.expect_download() as dl_png:
            page.click("#exportPngBtn")
        assert dl_png.value.suggested_filename == "spoilerlock-dossier-tide_letters-ep02.png"
        png_bytes = dl_png.value.path().read_bytes()
        assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n"

        # PNG 内部使用的临时 SVG Object URL 应在解码后立刻释放；下载 URL 在 pagehide 时应全部回收
        page.wait_for_function("window.__createdUrls.length >= 3 && window.__revokedUrls.length >= 1")
        page.evaluate("window.dispatchEvent(new Event('pagehide'))")
        page.wait_for_function("window.__createdUrls.length > 0 && window.__createdUrls.every(u => window.__revokedUrls.includes(u))")
        assert not errors
