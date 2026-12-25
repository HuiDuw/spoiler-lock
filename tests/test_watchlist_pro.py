"""追番手账评分笔记、批量纯文本离线加番与可分享 PNG 战报卡单元测试及 Chromium 端到端测试。"""

import json
import subprocess

import pytest

from spoiler_lock.config import PROJECT_ROOT


def test_watch_notes_batch_parse_and_card_summary_unit():
    script = r"""
    const assert = require('node:assert/strict');
    const S = require('./extension/shelf');
    require('./extension/planner');
    require('./extension/catalog');
    const Card = require('./extension/watch_card');

    // 1. watchNotes 校验与 v3 备份往返
    const rowA = {
      key: 'pack:steins_gate', title: '命运石之门', total: 24, policy: 'protect', active: true, latest: 12,
      episodes: [{number: 12, path: '/bangumi/play/ep12', at: 300, peak: 600, done: false}],
    };
    const rowB = {
      key: 'bgm:12345', title: '孤独摇滚！', total: 12, policy: '', active: false, latest: 0, episodes: [],
    };
    const v3 = S.backupBundle({
      rows: [rowA, rowB],
      notes: {
        'pack:steins_gate': {score: 10, note: '半夜看到第12集直接破防', updatedAt: 1700000000},
        'orphan:99': {score: 8, note: '孤儿记录应被裁剪', updatedAt: 1700000000},
      },
    });
    assert.equal(v3.format, 'spoilerlock-watchlist-v3');
    assert.equal(v3.notes['pack:steins_gate'].score, 10);
    assert.ok(!('orphan:99' in v3.notes));
    const parsed = S.parseBundle(JSON.stringify(v3));
    assert.equal(parsed.notes['pack:steins_gate'].note, '半夜看到第12集直接破防');

    // 2. 批量纯文本片单离线解析（带集数后缀与书名号）
    const index = AnimeCatalog.index([
      [10380, ['命运石之门', 'Steins;Gate'], '2011-04-06', 0, '', ''],
      [328609, ['孤独摇滚！', 'ぼっち・ざ・ろっく！'], '2022-10-09', 0, '', ''],
    ]);
    const parsedLines = AnimeCatalog.parseBatchLines(
      '《命运石之门》 12/24\n孤独摇滚！ 第8集\n完全不存在的一部作品XYZ',
      index,
    );
    assert.equal(parsedLines.length, 3);
    assert.equal(parsedLines[0].matched.id, 10380);
    assert.equal(parsedLines[0].epHint, 12);
    assert.equal(parsedLines[0].totalHint, 24);
    assert.equal(parsedLines[1].matched.id, 328609);
    assert.equal(parsedLines[1].epHint, 8);
    assert.equal(parsedLines[2].matched, null);

    // 3. WatchCard 战报摘要计算
    const now = new Date('2026-12-17T12:00:00Z');
    const todayKey = WatchPlanner.dateKey(now);
    const summary = Card.buildSummary({
      rows: [rowA, rowB],
      activity: {[todayKey]: {'pack:steins_gate': 3600000}},
      notes: {'pack:steins_gate': {score: 10, note: '神作！', updatedAt: 1700000000}},
      period: 30,
      now,
    });
    assert.equal(summary.totalShows, 2);
    assert.equal(summary.totalMs, 3600000);
    assert.equal(summary.avgScore, 10);
    assert.equal(summary.topWatched[0].title, '命运石之门');
    assert.equal(summary.topRated[0].note, '神作！');
    const rowDone = {
      key: 'done:1', title: '已完结但搁置', total: 1, policy: '', active: false, latest: 1,
      episodes: [{number: 1, done: true}],
    };
    const bucketSummary = Card.buildSummary({
      rows: [rowA, rowB, rowDone],
      statuses: {'done:1': 'hold', 'bgm:12345': 'dropped'},
      period: 30,
      now,
    });
    assert.equal(bucketSummary.activeShows, 1);
    assert.equal(bucketSummary.finishedShows, 0);
    assert.equal(bucketSummary.holdShows, 1);
    assert.equal(bucketSummary.droppedShows, 1);
    assert.equal(
      bucketSummary.activeShows + bucketSummary.finishedShows + bucketSummary.holdShows + bucketSummary.droppedShows,
      bucketSummary.totalShows,
    );

    // 3b. Emoji 代理对安全截断验证：不得劈碎 UTF-16 代理对产生孤立代理字符
    const fakeCtx = { measureText: s => ({ width: s.length * 10 }) };
    const clipped = Card.clipText(fakeCtx, '命运石之门🔥🔥🔥🔥🔥', 100);
    assert.equal(clipped, '命运石之门🔥🔥…');
    assert.ok(!/(?:[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF])/.test(clipped));
    assert.equal(Card.clipText(fakeCtx, '第一行\r\n第二行\t内容', 500), '第一行 第二行 内容');
    assert.equal(Card.clipText(fakeCtx, '任意内容', 0), '');
    assert.equal(Card.clipText(fakeCtx, '长文本'.repeat(500), 120).length, 12);

    // 3c. buildSummary 与 formatDuration 边界防御
    const emptyCardSummary = Card.buildSummary();
    assert.equal(emptyCardSummary.totalShows, 0);
    assert.equal(emptyCardSummary.period, 30);
    const badMetaSummary = Card.buildSummary({
      rows: [rowA],
      activity: {[todayKey]: {'pack:steins_gate': -999}},
      notes: {'pack:steins_gate': {score: 99, note: '  带空格短评  '}},
      period: -5,
      now: new Date('invalid'),
    });
    assert.equal(badMetaSummary.period, 30);
    assert.equal(badMetaSummary.totalMs, 0);
    assert.equal(badMetaSummary.avgScore, null);
    assert.equal(Card.formatDuration(-100), '0 分钟');
    assert.equal(Card.formatDuration(NaN), '0 分钟');
    assert.equal(Card.formatDuration(Infinity), '0 分钟');
    assert.equal(Card.formatDuration(500), '不足 1 秒');

    // 3d. renderCanvas 防溢出与数量截断验证（含无原生 ctx.roundRect 兼容回退）
    const drawnTexts = [];
    const mockCtx = {
      font: '',
      fillStyle: '',
      strokeStyle: '',
      lineWidth: 1,
      textAlign: 'left',
      textBaseline: 'alphabetic',
      createLinearGradient: () => ({ addColorStop() {} }),
      fillRect() {},
      beginPath() {},
      closePath() {},
      moveTo() {},
      lineTo() {},
      arc() {},
      arcTo() {},
      fill() {},
      stroke() {},
      measureText: s => ({ width: Array.from(String(s)).length * 14 }),
      fillText(text, x, y) {
        const w = this.measureText(text).width;
        const left = this.textAlign === 'right' ? x - w : x;
        const right = this.textAlign === 'right' ? x : x + w;
        drawnTexts.push({ text, x, y, left, right, align: this.textAlign });
      },
    };
    const mockCanvas = { width: 0, height: 0, getContext: () => mockCtx };
    const overflowSummary = {
      period: 30,
      generatedDate: '2026-12-25',
      totalShows: 99,
      activeShows: 50,
      pendingShows: 10,
      finishedShows: 30,
      holdShows: 5,
      droppedShows: 4,
      totalMs: 3600000 * 125,
      activeDays: 30,
      completedEps: 999,
      avgScore: 9.5,
      topWatched: Array.from({length: 8}, (_, i) => ({
        title: `超长番剧名称测试第${i + 1}部`.repeat(6),
        ms: 3600000 * (200 - i * 10),
        score: 10,
      })),
      topRated: Array.from({length: 6}, (_, i) => ({
        title: `高分作品${i + 1}`.repeat(5),
        score: 10,
        note: '这是一段很长的短评内容\n含换行'.repeat(8),
      })),
    };
    Card.renderCanvas(mockCanvas, overflowSummary);
    assert.equal(mockCanvas.width, 1080);
    assert.equal(mockCanvas.height, 1350);
    assert.ok(!drawnTexts.some(d => d.text.includes('高分作品4')), 'Top 3 渲染不得超出 3 行覆盖底部水印');
    assert.ok(!drawnTexts.some(d => d.text.includes('超长番剧名称测试第6部')), 'Top 5 渲染不得超出 5 行覆盖评分墙');
    for (const d of drawnTexts) {
      assert.ok(d.left >= 70 && d.right <= 1010, `文本越界: ${d.text} [${d.left}, ${d.right}]`);
    }
    assert.throws(() => Card.renderCanvas({ getContext: () => null }, overflowSummary), /Canvas 2D/);

    // 4. MAL XML 离线解析（含 CDATA、XML 实体、五态映射与 50 条截断）
    const malXml = `<?xml version="1.0" encoding="UTF-8"?>
    <myanimelist>
      <anime>
        <series_title><![CDATA[Steins;Gate & Future]]></series_title>
        <series_episodes>24</series_episodes>
        <my_watched_episodes>12</my_watched_episodes>
        <my_score>10</my_score>
        <my_status>On-Hold</my_status>
        <my_comments>神作 &amp; 烧脑</my_comments>
      </anime>
      <anime>
        <series_title>孤独摇滚！</series_title>
        <series_episodes>12</series_episodes>
        <my_watched_episodes>12</my_watched_episodes>
        <my_score>9</my_score>
        <my_status>Completed</my_status>
      </anime>
    </myanimelist>`;
    const malParsed = AnimeCatalog.parseMalXml(malXml.replace('Steins;Gate & Future', '命运石之门'), index, 1);
    assert.equal(malParsed.totalParsed, 2);
    assert.equal(malParsed.truncated, true);
    assert.equal(malParsed.entries.length, 1);
    assert.equal(malParsed.entries[0].matched.id, 10380);
    assert.equal(malParsed.entries[0].status, 'hold');
    assert.equal(malParsed.entries[0].score, 10);
    assert.equal(malParsed.entries[0].note, '神作 & 烧脑');

    // 4b. MAL XML 单次安全实体解码：支持 &#039; 并防止 &amp;lt; 被二次还原
    const malXmlEntities = `<?xml version="1.0" encoding="UTF-8"?>
    <myanimelist>
      <anime>
        <series_title>命运石之门</series_title>
        <my_comments>Komi Can&#039;t Communicate &amp;lt;script&amp;gt;</my_comments>
      </anime>
    </myanimelist>`;
    const malEntParsed = AnimeCatalog.parseMalXml(malXmlEntities, index, 5);
    assert.equal(malEntParsed.entries[0].note, "Komi Can't Communicate &lt;script&gt;");

    // 4c. 孤立 UTF-16 代理码点数字实体（如 &#55296;）不得解码为非法孤立代理字符
    const malSurrogate = `<?xml version="1.0" encoding="UTF-8"?>
    <myanimelist><anime><series_title>命运石之门</series_title><my_comments>测试&#55296;结束</my_comments></anime></myanimelist>`;
    const malSurParsed = AnimeCatalog.parseMalXml(malSurrogate, index, 5);
    assert.ok(!/[\uD800-\uDFFF]/.test(malSurParsed.entries[0].note));

    // 5. CSV 离线解析（BOM + 带引号逗号短评 + 中英文表头）
    const csvText = '\ufeff标题,进度,评分,状态,短评\n"孤独摇滚！",8/12,9,在看,"音乐燃, 作画太强了"\n"命运石之门",24,10,已看完,神作';
    const csvParsed = AnimeCatalog.parseCsvWatchlist(csvText, index);
    assert.equal(csvParsed.entries.length, 2);
    assert.equal(csvParsed.entries[0].matched.id, 328609);
    assert.equal(csvParsed.entries[0].watchedEp, 8);
    assert.equal(csvParsed.entries[0].totalHint, 12);
    assert.equal(csvParsed.entries[0].note, '音乐燃, 作画太强了');
    assert.equal(csvParsed.entries[1].matched.id, 10380);
    assert.equal(csvParsed.entries[1].status, 'done');

    // 5b. CSV 未加引号单元格内的双引号不应吞并后续整行
    const csvEmbeddedQuotes = '标题,进度,评分,状态,短评\n命运石之门,24,10,已看完,称作"神作"毫不为过\n孤独摇滚！,8/12,9,在看,好看';
    const csvQuotesParsed = AnimeCatalog.parseCsvWatchlist(csvEmbeddedQuotes, index);
    assert.equal(csvQuotesParsed.entries.length, 2);
    assert.equal(csvQuotesParsed.entries[0].matched.id, 10380);
    assert.equal(csvQuotesParsed.entries[1].matched.id, 328609);

    // 6. Markdown 追番手账导出
    const md = AnimeCatalog.exportWatchlistMarkdown([rowA, rowB], {}, {
      'pack:steins_gate': {score: 10, note: '半夜看到第12集破防', updatedAt: 1700000000},
    }, now);
    assert.ok(md.includes('# SpoilerLock 个人追番手账'));
    assert.ok(md.includes('## 在看（1 部）'));
    assert.ok(md.includes('## 待看（1 部）'));
    assert.ok(md.includes('★ 10/10'));
    assert.ok(md.includes('半夜看到第12集破防'));
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


def test_watchlist_pro_e2e_notes_sort_batch_and_card_png(tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    extension = PROJECT_ROOT / "extension"
    with pw.sync_playwright() as driver, driver.chromium.launch_persistent_context(
        str(tmp_path / "profile"), channel="chromium", headless=True,
        args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
    ) as ctx:
        ctx.set_default_timeout(8000)
        errors = []
        ctx.on("page", lambda p: p.on("pageerror", lambda err: errors.append(str(err))))
        worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        base = worker.url.rsplit("/", 1)[0]

        worker.evaluate("""async () => {
          const today = new Date();
          const key = [today.getFullYear(), String(today.getMonth() + 1).padStart(2, '0'), String(today.getDate()).padStart(2, '0')].join('-');
          await chrome.storage.local.set({
            watchList: [
              {
                key: 'pack:steins_gate', title: '命运石之门', total: 24, policy: 'protect', active: true, latest: 5,
                episodes: [{number: 5, path: '/bangumi/play/ep5', at: 120, peak: 120, done: false}],
              },
              {
                key: 'pack:madoka_magica', title: '魔法少女小圆', total: 12, policy: '', active: true, latest: 10,
                episodes: Array.from({length: 10}, (_, i) => ({
                  number: i + 1, path: '/bangumi/play/ep' + (200 + i), at: 1400, peak: 1400, done: true,
                })),
              },
            ],
            watchActivity: { [key]: { 'pack:steins_gate': 2400000 } },
          });
        }""")

        shelf = ctx.new_page()
        shelf.on("dialog", lambda d: d.accept())
        shelf.goto(base + "/shelf.html")

        # 1. 打开管理弹窗为「命运石之门」评分 10 分并写短评
        shelf.locator("article", has_text="命运石之门").get_by_role("button", name="管理").click()
        shelf.select_option("#workScore", "10")
        shelf.fill("#workNote", "神回预定，世界线开始收束")
        shelf.click("#save")
        pw.expect(shelf.locator("article", has_text="命运石之门")).to_contain_text("★ 10/10")
        pw.expect(shelf.locator("article", has_text="命运石之门")).to_contain_text("神回预定，世界线开始收束")

        # 2. 筛选标签计数、空态清除筛选、排序切换
        pw.expect(shelf.locator('#tabs [data-filter="all"]')).to_have_text("全部 2")
        pw.expect(shelf.locator('#tabs [data-filter="watching"]')).to_have_text("在看 2")
        shelf.fill("#search", "不存在的番名XYZ")
        pw.expect(shelf.locator("#cards")).to_contain_text("没有符合条件的作品")
        shelf.get_by_role("button", name="清除筛选").click()
        pw.expect(shelf.locator("#search")).to_have_value("")
        pw.expect(shelf.locator("#cards article")).to_have_count(2)

        # 按完成度排序，魔法少女小圆（10/12）应排在第一位
        shelf.select_option("#sortBy", "progress")
        first_title = shelf.locator("#cards article h2").first.inner_text()
        assert "魔法少女小圆" in first_title

        # 按评分排序，命运石之门（10分）应回到第一位
        shelf.select_option("#sortBy", "score")
        first_title_by_score = shelf.locator("#cards article h2").first.inner_text()
        assert "命运石之门" in first_title_by_score

        # 3. 批量文本 + MAL XML / CSV 文件离线加番（携带评分短评状态）
        shelf.click("#batchImport")
        shelf.fill("#batchInput", "《孤独摇滚》 8/12\n葬送的芙莉莲")
        shelf.click("#previewBatch")
        pw.expect(shelf.locator("#batchStatus")).to_contain_text("可新增 2 部")
        shelf.click("#confirmBatch")
        pw.expect(shelf.locator("#notice")).to_contain_text("新增 2 部待看")

        # 测试从 MAL XML 文件导入并保留评分/短评
        mal_file = tmp_path / "mal.xml"
        mal_file.write_text(
            "<myanimelist><anime><series_title>奇巧计程车</series_title>"
            "<series_episodes>13</series_episodes><my_score>9</my_score>"
            "<my_status>On-Hold</my_status><my_comments>叙事神作</my_comments></anime></myanimelist>",
            encoding="utf-8",
        )
        shelf.click("#batchImport")
        shelf.set_input_files("#externalFileInput", str(mal_file))
        pw.expect(shelf.locator("#batchStatus")).to_contain_text("MAL XML")
        pw.expect(shelf.locator("#batchMatches")).to_contain_text("★9")
        shelf.click("#confirmBatch")
        pw.expect(shelf.locator("#notice")).to_contain_text("新增 1 部待看")
        pw.expect(shelf.locator("article", has_text="奇巧计程车")).to_contain_text("★ 9/10")

        # 测试导出 Markdown 追番手账下载触发
        with shelf.expect_download() as dl_md:
            shelf.click("#exportMarkdown")
        assert dl_md.value.suggested_filename.endswith(".md")
        md_path = tmp_path / "exported.md"
        dl_md.value.save_as(str(md_path))
        md_content = md_path.read_text(encoding="utf-8")
        assert "SpoilerLock 个人追番手账" in md_content
        assert "命运石之门" in md_content
        assert "奇巧计程车" in md_content

        # 4. 切换到观看统计并导出 PNG 战报卡（同时校验防剧透知识包覆盖卡与状态摘要）
        shelf.goto(base + "/shelf.html#stats")
        pw.expect(shelf.locator("#hubCoverage")).to_be_visible()
        pw.expect(shelf.locator("#hubCoverageText")).to_contain_text("专属知识包")
        card_summary = shelf.evaluate("""() => WatchCard.buildSummary({
          rows: [
            {key: "a", title: "A", total: 12, episodes: [{number: 1, done: true}]},
            {key: "b", title: "B", total: 1, episodes: [{number: 1, done: true}]},
            {key: "c", title: "C", total: 12, episodes: [{number: 2, done: true}]},
            {key: "d", title: "D", total: 12, episodes: []},
          ],
          activity: {},
          notes: {},
          statuses: {c: "hold", d: "dropped"},
          period: 30,
          now: new Date(),
        })""")
        assert card_summary["finishedShows"] == 1
        assert card_summary["holdShows"] == 1
        assert card_summary["droppedShows"] == 1
        assert card_summary["activeShows"] == 1
        shelf.evaluate("""() => {
          window.__lastDownload = null;
          const origClick = HTMLAnchorElement.prototype.click;
          HTMLAnchorElement.prototype.click = function () {
            window.__lastDownload = { href: this.href, download: this.download };
            return origClick.apply(this, arguments);
          };
        }""")
        with shelf.expect_download() as dl_card:
            shelf.click("#exportCard")
        pw.expect(shelf.locator("#notice")).to_contain_text("1080×1350 PNG")
        assert dl_card.value.suggested_filename == "spoilerlock-watch-card.png"
        card_path = tmp_path / "watch_card.png"
        dl_card.value.save_as(str(card_path))
        card_bytes = card_path.read_bytes()
        assert card_bytes.startswith(b"\x89PNG\r\n\x1a\n") and len(card_bytes) > 15000
        dl = shelf.evaluate("window.__lastDownload")
        assert dl["download"] == "spoilerlock-watch-card.png"
        assert dl["href"].startswith("blob:") or dl["href"].startswith("data:image/png;base64,")

        # 5. 自定义屏蔽词集中管理弹窗（重复/超长校验反馈、Ctrl+Enter 提交） + 日历 .ics 导出
        shelf.goto(base + "/shelf.html")
        shelf.click("#manageKeywords")
        shelf.fill("#kwBatchInput", "最终Boss, 剧透禁区")
        shelf.click("#kwAddGlobal")
        pw.expect(shelf.locator("#kwDialogStatus")).to_contain_text("已新增 2 条")
        pw.expect(shelf.locator("#kwGlobalList")).to_contain_text("最终Boss")
        pw.expect(shelf.locator("#kwGlobalList")).to_contain_text("剧透禁区")
        # 重复与超长词应如实反馈且不清空输入
        too_long = "超" * 45
        shelf.fill("#kwBatchInput", f"剧透禁区, {too_long}")
        shelf.click("#kwAddGlobal")
        pw.expect(shelf.locator("#kwDialogStatus")).to_contain_text("跳过 1 条重复")
        pw.expect(shelf.locator("#kwDialogStatus")).to_contain_text("忽略 1 条超 40 字")
        assert shelf.locator("#kwBatchInput").input_value() == f"剧透禁区, {too_long}"
        # Ctrl+Enter 快捷添加
        shelf.fill("#kwBatchInput", "结局反转")
        shelf.locator("#kwBatchInput").press("Control+Enter")
        pw.expect(shelf.locator("#kwGlobalList")).to_contain_text("结局反转")
        shelf.locator('#kwGlobalList button[aria-label="删除屏蔽词 最终Boss"]').click()
        pw.expect(shelf.locator("#kwGlobalList")).not_to_contain_text("最终Boss")
        shelf.locator('#kwGlobalList button[aria-label="删除屏蔽词 结局反转"]').click()
        pw.expect(shelf.locator("#kwGlobalList")).not_to_contain_text("结局反转")
        stored_kws = worker.evaluate("async () => (await chrome.storage.local.get('customKeywords')).customKeywords")
        assert stored_kws["global"] == ["剧透禁区"]
        shelf.click("#closeKwDialog")

        shelf.goto(base + "/shelf.html#calendar")
        shelf.click("#addPlan")
        shelf.fill("#time", "21:30")
        shelf.click("#savePlan")
        with shelf.expect_download() as dl_ics:
            shelf.click("#exportIcs")
        assert dl_ics.value.suggested_filename == "spoilerlock-calendar.ics"
        ics_path = tmp_path / "cal.ics"
        dl_ics.value.save_as(str(ics_path))
        ics_text = ics_path.read_text(encoding="utf-8")
        assert "BEGIN:VCALENDAR" in ics_text and "BEGIN:VEVENT" in ics_text
        assert not errors
