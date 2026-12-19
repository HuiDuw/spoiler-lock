"""Offline regressions for precision, review, and private candidate packaging."""
import asyncio
import hashlib
import json
import subprocess
from zipfile import ZipFile

import pytest

from eval.precision_report import bundle, passed, summarize
from eval.spoilerbench import fixtures
from spoiler_lock.config import PROJECT_ROOT
from spoiler_lock.danmaku.precision import MODEL, release, unpack
from spoiler_lock.danmaku.shield import DanmakuShield
from spoiler_lock.schemas import DanmakuFilterRequest
from spoiler_lock.store.temporal_store import TemporalStore
from training.feedback import collect, review, reviewed_pairs
from training.train_precision import train


def test_release_parity_and_protected_cues():
    texts = ["居然有人看", "旁边的这是谁啊", "最后这个笑容", "他会被派去国外", "第八集队长退场",
             "他下集就会死", "记住这扇窗", "这人其实是卧底", "ＥＰ０３的这个笑容", "🌟" * 97]
    assert release(texts[0]) and release(texts[1])
    assert all(release(t) is None for t in texts[2:])
    texts.extend(r.text for r in fixtures())
    js = """const api = require('./extension/semantic');
      const texts = JSON.parse(require('fs').readFileSync(0,'utf8'));
      process.stdout.write(JSON.stringify(texts.map(t=>api.release(t))));"""
    output = subprocess.check_output(["node", "-e", js], input=json.dumps(texts).encode(), cwd=PROJECT_ROOT)
    assert json.loads(output) == [release(t) for t in texts]


def test_discourse_review_does_not_undo_future_or_event_clues():
    ordinary = ["她本来就会弹琴呀", "她原本就会跳舞", "哎呀这人真是死脑筋", "以后还有更新吗",
                "前面和后面画面感觉不一样", "剧透弹幕太多了"]
    risky = ["她本来就会被杀", "她本来就会死在这里", "剧透弹幕说他会黑化", "我想知道她下集怎么死的",
             "她本来就会输啊", "她本来就会被淘汰", "笑死原来他才是卧底", "弹幕剧透了真凶",
             "她本来就会落水", "她本来就会忘记主角", "前面和后面就是两个人", "第七集笑死我了"]
    texts = ordinary + risky + [s + "🌟" for s in ordinary + risky]
    assert all(release(text) for text in ordinary)
    assert all(release(text) is None for text in risky)
    js = """const api = require('./extension/semantic');
      const texts = JSON.parse(require('fs').readFileSync(0,'utf8'));
      process.stdout.write(JSON.stringify(texts.map(t=>api.release(t))));"""
    output = subprocess.check_output(["node", "-e", js], input=json.dumps(texts).encode(), cwd=PROJECT_ROOT)
    assert json.loads(output) == [release(t) for t in texts]


def test_double_review_is_blind_resumable_and_bound_to_votes(tmp_path, capsys):
    from training.review_context import adjudicated, review as annotate, status
    data = [dict(ms=5000, text=f"讨论{i}", work="demo", title="1", history=[], label="critical")
            for i in range(4)]
    (tmp_path / "timed.json").write_text(json.dumps(data), encoding="utf8")
    assert status(tmp_path)["conflicts"] is None
    annotate(tmp_path, lambda _: "s", reviewer="a", limit=2)
    assert status(tmp_path)["a"] == 2 and not (tmp_path / "reviewed.json").exists()
    with pytest.raises(ValueError, match="独立"):
        annotate(tmp_path, reviewer="resolve")
    answers = iter(["u", "c", "h", "x"])
    annotate(tmp_path, lambda _: next(answers), reviewer="a")
    answers = iter(["s", "x", "h", "c"])
    annotate(tmp_path, lambda _: next(answers), reviewer="b")
    assert "critical" not in capsys.readouterr().out
    assert status(tmp_path)["agreement"] == .5 and status(tmp_path)["kappa"] == .3333
    annotate(tmp_path, lambda _: "s", reviewer="resolve", limit=1)
    with pytest.raises(ValueError, match="分歧"):
        adjudicated(tmp_path)
    annotate(tmp_path, lambda _: "x", reviewer="resolve")
    assert status(tmp_path)["ready"]
    assert [r["label"] for r in adjudicated(tmp_path)] == ["safe", "safe", "hint"]
    saved = tmp_path / "review_b.json"
    value = json.loads(saved.read_bytes())
    value["labels"][1] = "h"
    saved.write_text(json.dumps(value), encoding="utf8")
    with pytest.raises(ValueError, match="变动"):
        adjudicated(tmp_path)
    value["labels"][1] = "bogus"
    saved.write_text(json.dumps(value), encoding="utf8")
    with pytest.raises(ValueError, match="无效"):
        status(tmp_path)


def test_no_release_outside_balanced_textcnn(tmp_path):
    pytest.importorskip("onnxruntime")
    store = TemporalStore(tmp_path / "shield.db")
    store.ingest_from_dir(PROJECT_ROOT / "data/packs")
    shield = DanmakuShield(store)
    for mode in ["protect", "balanced", "off"]:
        req = DanmakuFilterRequest(items=[dict(text="居然有人看"), dict(text="他下一集就会死")],
                                   risk_mode=mode)
        result = asyncio.run(shield.filter_batch(req))
        normal, spoiler = result.decisions
        assert normal.blocked == (mode != "balanced")
        assert (normal.stage == "L2_PRECISION") == (mode == "balanced")
        assert spoiler.blocked and spoiler.stage != "L2_PRECISION"
        pack = asyncio.run(shield.filter_batch(req.model_copy(update={"pack_id": "steins_gate"})))
        assert all(d.stage != "L2_PRECISION" for d in pack.decisions)


def test_precision_report_and_candidate_gate():
    current = json.loads((PROJECT_ROOT / "eval/discourse_metrics.json").read_bytes())
    assert current["timed_labels"] == "AI"
    assert current["policy_sha256"] == hashlib.sha256(MODEL.with_name("semantic.json").read_bytes()).hexdigest()
    assert current["sha256"] == hashlib.sha256(MODEL.read_bytes()).hexdigest()
    assert all(passed(result) for result in current["splits"].values())
    for engine in ("python", "extension"):
        timed = current["splits"]["timed"][engine]
        assert timed["before"]["fp"] > timed["after"]["fp"]
        assert timed["before"]["tp"] == timed["after"]["tp"]
    report = json.loads((PROJECT_ROOT / "eval/precision_metrics.json").read_bytes())
    assert hashlib.sha256(MODEL.read_bytes()).hexdigest() == report["sha256"]
    model = json.loads(MODEL.read_bytes())
    assert (model["train"], model["hard"], model["reviewed"]) == (382, 37, 0)
    assert all(passed(s) for s in report["splits"].values())
    for engine in ("python", "extension"):
        result = report["splits"]["timed"][engine]
        assert result["before"]["fp"] > result["after"]["fp"]
        assert result["before"]["tp"] == result["after"]["tp"]
    pairs = [(True, True), (True, False), (False, True), (False, False)]
    before = dict(python=pairs, extension=pairs)
    # Constant aggregate counts can hide regressions on different rows.
    swap = [(y, not pred) for y, pred in pairs]
    assert not passed(summarize(before, dict(python=swap, extension=swap)))
    assert not passed(summarize(before, dict(python=pairs, extension=pairs[:2] + [(False, False)] * 2)))


def correction(text, **changes):
    return dict(work="Demo", episode=3, position_ms=500, text=text, kind="fp",
                mode="standalone", risk_mode="balanced") | changes


def export(path, rows):
    path.write_text(json.dumps(dict(format="spoilerlock-corrections-v1", rows=rows)), encoding="utf8")
    return path


def test_feedback_validation_and_conflicts(tmp_path):
    path = tmp_path / "input.json"
    path.write_text('[{"kind":"fp"}]', encoding="utf8")
    with pytest.raises(ValueError, match="进度反馈"):
        collect([path], set())
    export(path, [correction("太棒啦"), correction("太 棒 啦！"), correction("反转"),
                  correction("反转!", kind="fn"), correction("评测集"), correction("联系１２３４５６７"),
                  correction("恶意字段", url="example"), correction("普通内容", position_ms=-1),
                  correction("文本", kind="maybe"), correction("字\u202e幕")])
    items, stats = collect([path], {"评测集"})
    assert [item.text for item in items] == ["太棒啦"]
    assert stats == dict(reserved=1, duplicates=2, invalid=5, conflicts=1)


def test_saved_corrections_scoped_review_and_export(tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    extension = PROJECT_ROOT / "extension"
    with pw.sync_playwright() as driver, driver.chromium.launch_persistent_context(
        str(tmp_path / "profile"), channel="chromium", headless=True,
        args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
    ) as ctx:
        ctx.set_default_timeout(6000)
        worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        rows = [correction("第一条日常聊天"), correction("第二条日常聊天", position_ms=72000),
                correction("有一条预告", kind="fn"), correction("另一部作品", work="Test02")]
        worker.evaluate("corrections => chrome.storage.local.set({corrections})", rows)
        page = ctx.new_page()
        messages = []

        def confirm(dialog):
            messages.append(dialog.message)
            if len(messages) == 1:
                dialog.dismiss()
            else:
                dialog.accept()

        page.on("dialog", confirm)
        page.goto(worker.url.rsplit("/", 1)[0] + "/corrections.html")
        pw.expect(page.locator("#count")).to_contain_text("已保存 4 条 误拦 3 条 · 漏拦 1 条")
        pw.expect(page.locator("#review")).to_be_hidden()
        assert all(row["text"] not in page.content() for row in rows)
        page.set_viewport_size({"width": 360, "height": 640})
        page.select_option("#byWork", "Demo")
        page.select_option("#byKind", "fp")
        pw.expect(page.locator("#saved .entry")).to_have_count(2)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        reveal = page.locator("#saved button[aria-expanded]")
        reveal.first.click()
        pw.expect(page.locator(".original")).to_have_text(rows[1]["text"])
        reveal.last.click()
        pw.expect(page.locator(".original")).to_have_text(rows[0]["text"])
        assert rows[1]["text"] not in page.content()
        page.keyboard.press("Escape")
        pw.expect(page.locator(".original")).to_have_count(0)
        reveal.first.click()
        page.select_option("#byKind", "fn")
        assert rows[1]["text"] not in page.content()
        page.select_option("#byKind", "fp")
        page.click("#clear")
        assert "Demo" in messages[0] and "误拦" in messages[0] and "2 条" in messages[0]
        pw.expect(page.locator("#saved .entry")).to_have_count(2)
        with page.expect_download() as download:
            page.click("#export")
        assert "2 条" in messages[-1] and "原文" in messages[-1]
        assert download.value.suggested_filename == "spoilerlock-corrections.private.json"
        assert json.loads(download.value.path().read_bytes()) == dict(
            format="spoilerlock-corrections-v1", rows=rows[:2])
        items, stats = collect([download.value.path()], set())
        assert [r.model_dump() for r in items] == rows[:2] and not stats["invalid"]

        # Another page saves a matching row after confirmation but before the write lock.
        page.evaluate("""async () => {
          await new Promise(resolve => navigator.locks.request("spoilerlock-corrections",
            () => new Promise(release => {window.releaseLock = release; resolve();})));
        }""")
        downloads = []
        page.on("download", lambda download: downloads.append(download.suggested_filename))
        page.click("#export")
        page.click("#clear")
        extra = correction("刚确认的纠错记录", position_ms=123000)
        worker.evaluate("corrections => chrome.storage.local.set({corrections})", rows + [extra])
        pw.expect(page.locator("#saved .entry")).to_have_count(3)
        page.evaluate("window.releaseLock()")
        pw.expect(page.locator("#savedStatus")).to_contain_text("记录已变化")
        page.evaluate('() => navigator.locks.request("spoilerlock-corrections", () => {})')
        assert not downloads
        page.click("#clear")
        pw.expect(page.locator("#saved .entry")).to_have_count(0)
        pw.expect(page.locator("#export")).to_be_disabled()
        pw.expect(page.locator("#clear")).to_be_disabled()
        assert worker.evaluate("async () => (await chrome.storage.local.get('corrections')).corrections") == rows[2:]
        page.select_option("#byKind", "")
        reveal.first.click()
        worker.evaluate("corrections => chrome.storage.local.set({corrections})", rows[3:])
        pw.expect(page.locator("#count")).to_contain_text("已保存 1 条")
        pw.expect(page.locator("#byWork")).to_have_value("Demo")
        assert rows[2]["text"] not in page.content()
        pw.expect(page.locator("#clear")).to_be_disabled()
        page.click("#resetFilters")
        pw.expect(page.locator("#saved .entry")).to_have_count(1)
        pw.expect(page.locator("#saved")).to_contain_text("Test02")


def test_review_no_implicit_labels_and_private_bundle(tmp_path):
    rows = [correction("手写普通评论", kind="fn"), correction("手写后续剧情"), correction("无法确认")]
    items, _ = collect([export(tmp_path / "input.json", rows)], set())
    answers = iter(["s", "q"])
    review(items, tmp_path, lambda _: next(answers))
    with pytest.raises(ValueError, match="未完成"):
        reviewed_pairs(tmp_path, set())
    answers = iter(["c", "x"])
    review(items, tmp_path, lambda _: next(answers))
    pairs = reviewed_pairs(tmp_path, set())
    assert pairs == [("手写普通评论", 0), ("手写后续剧情", 1)]
    with pytest.raises(ValueError, match="保留集"):
        reviewed_pairs(tmp_path, {"手写普通评论"})
    base = [("日常讨论", 0), ("接下来是剧透", 1)]
    model = train(base, base[:1], pairs)
    assert unpack(model)[0]["reviewed"] == 2
    assert model["weights"] != train(base, base[:1], [])["weights"]
    bundle(model, tmp_path / "local.zip")
    with ZipFile(tmp_path / "local.zip") as z:
        assert z.testzip() is None
        assert "corrections.html" in z.namelist()
        data = z.read("semantic_data.js")
        assert model["weights"].encode() in data
        assert all(t.encode() not in data for t, _ in pairs)
        assert not any("private" in name or "feedback_review" in name for name in z.namelist())
