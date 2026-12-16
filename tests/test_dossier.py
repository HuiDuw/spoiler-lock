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

        # 点击节点查看角色档案
        dossier.locator("#graphSvg .svg-node").first.click()
        pw.expect(dossier.locator("#nodeDetail")).to_contain_text("登场")

        # 拖动进度滑块至 EP16，验证未来关系与事实正常解锁
        dossier.locator("#epSlider").fill("16")
        dossier.locator("#epSlider").dispatch_event("input")
        pw.expect(dossier.locator("#lockBadge")).to_contain_text("EP16")
        assert int(dossier.locator("#factCount").inner_text()) > 0
        assert not errors
