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

        # 2. 按完成度排序，魔法少女小圆（10/12）应排在第一位
        shelf.select_option("#sortBy", "progress")
        first_title = shelf.locator("#cards article h2").first.inner_text()
        assert "魔法少女小圆" in first_title

        # 按评分排序，命运石之门（10分）应回到第一位
        shelf.select_option("#sortBy", "score")
        first_title_by_score = shelf.locator("#cards article h2").first.inner_text()
        assert "命运石之门" in first_title_by_score

        # 3. 批量文本离线加番
        shelf.click("#batchImport")
        shelf.fill("#batchInput", "《孤独摇滚》 8/12\n葬送的芙莉莲")
        shelf.click("#previewBatch")
        pw.expect(shelf.locator("#batchStatus")).to_contain_text("可新增 2 部")
        shelf.click("#confirmBatch")
        pw.expect(shelf.locator("#notice")).to_contain_text("新增 2 部待看")

        # 4. 切换到观看统计并导出 PNG 战报卡（通过 Intercept a.click 验证完整 PNG 生成）
        shelf.goto(base + "/shelf.html#stats")
        shelf.evaluate("""() => {
          window.__lastDownload = null;
          const origClick = HTMLAnchorElement.prototype.click;
          HTMLAnchorElement.prototype.click = function () {
            window.__lastDownload = { href: this.href, download: this.download };
            return origClick.apply(this, arguments);
          };
        }""")
        shelf.click("#exportCard")
        pw.expect(shelf.locator("#notice")).to_contain_text("1080×1350 PNG")
        dl = shelf.evaluate("window.__lastDownload")
        assert dl["download"] == "spoilerlock-watch-card.png"
        assert dl["href"].startswith("data:image/png;base64,")
        assert len(dl["href"]) > 15000
        assert not errors
