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
