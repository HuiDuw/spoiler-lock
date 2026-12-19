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
