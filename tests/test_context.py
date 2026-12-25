"""Offline checks for the timed corpus and the two deployed context engines."""
import asyncio
import hashlib
import json
from pathlib import Path
import subprocess

import pytest
from fastapi.testclient import TestClient

from eval.spoilerbench import Case, evaluate
from spoiler_lock.config import Settings
from spoiler_lock.server.app import create_app
from spoiler_lock.danmaku.context import MODEL, classify, describe, prior_indices
from spoiler_lock.danmaku.shield import DanmakuShield
from spoiler_lock.schemas import DanmakuFilterRequest, DanmakuItem
from spoiler_lock.store.temporal_store import TemporalStore
from training.review_context import review
from training.timed_data import INDEX, windows
from training.train_context import controls, fit, folds, validate

ROOT = Path(__file__).resolve().parents[1]


def test_causal_window():
    past = dict(prior_indices([12500, None, 499, 500, 12500, 12501, 359999, 360000]))
    assert 1 not in past
    assert past[0] == past[4] == [3]
    assert past[5] == [0, 4]
    assert past[7] == []
    assert dict(prior_indices(range(18)))[17] == list(range(1, 17))
    assert dict(prior_indices([0, 0, *range(1, 17)]))[17] == list(range(2, 17))


def test_temporal_signals_across_engines():
    for text in ["第十二集队长退场", "第１ ２话队长退场", "EP12她退场", "第十\u200b二回"]:
        assert "future_ep" in describe(text, 11)[1]
        assert "known_ep" in describe(text, 12)[1]
        assert "future_ep" not in describe(text, 0)[1]
    rows = [("他回来了", 15), ("下一集", 12), ("他回来了", 12), ("他回来了", 24),
            ("他回来了", 24.001), ("后面的车", 30), ("他回来了", 31),
            ("下一集", 359), ("他回来了", 360), ("第八集队长退场", 40),
            ("第八集队长退场", None), ("ＥＰ０８她退场🌠", 41), ("这集真好看", 0)]
    items = [DanmakuItem(text=t, video_time_sec=s) for t, s in rows]
    assert 0 not in classify(items, 3)
    result = classify(items, 3, use_history=True)
    for i in (0, 3, 9):
        assert result[i][0] == "MILD_HINT"
    assert not set(result).intersection({2, 4, 6, 8, 10})
    assert 9 not in classify(items, 8)
    js = """
    const ctx = require('./extension/context');
    const items = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
    const output = [0,3,8].map(ep => Object.fromEntries(
      [...ctx.classify(items, ep, true)].map(([i,d]) => [i,[d.label,d.confidence]])));
    process.stdout.write(JSON.stringify(output));
    """
    data = json.dumps([item.model_dump() for item in items]).encode()
    output = subprocess.check_output(["node", "-e", js], cwd=ROOT, input=data)
    for ep, actual in zip((0, 3, 8), json.loads(output), strict=True):
        assert actual == {str(i): list(hit) for i, hit in classify(items, ep, use_history=True).items()}


def test_context_gates(tmp_path):
    store = TemporalStore(tmp_path / "test.db")
    store.ingest_from_dir(ROOT / "data/packs")
    shield = DanmakuShield(store)

    def run(**overrides):
        params = dict(episode=3, position_ms=0, items=[dict(text="第八集队长退场", video_time_sec=0)])
        req = DanmakuFilterRequest(**(params | overrides))
        return asyncio.run(shield.filter_batch(req))

    result = run()
    assert result.decisions[0].stage == "L2_CONTEXT" and result.decisions[0].blocked
    assert result.stats.l2_scored_count == 1
    for options in [dict(position_ms=None), dict(episode=8), dict(use_context=False),
                    dict(risk_mode="off"), dict(pack_id="steins_gate")]:
        assert run(**options).decisions[0].stage != "L2_CONTEXT"


def test_redacts_context_blocks_for_viewers(tmp_path):
    with TestClient(create_app(Settings(db_path=str(tmp_path / "viewer.db")))) as client:
        req = dict(episode=3, position_ms=0, items=[dict(text="第八集队长退场", video_time_sec=0)])
        response = client.post("/api/danmaku/filter", json=req)
        response.raise_for_status()
        decision = response.json()["decisions"][0]
        assert decision["stage"] == "L2_CONTEXT" and decision["blocked"]
        assert not decision["text"] and not decision["matched_terms"]
        assert decision["reason"] == "已隐藏可能的剧透"


def test_bench_isolates_works_and_sources(tmp_path):
    rows = [Case(work="a", episode=3, position_ms=1000, text="下一集", label="hint"),
            Case(work="b", episode=3, position_ms=1001, text="他回来了", label="safe"),
            Case(work="a", source="fixture", episode=3, position_ms=1001, text="他回来了", label="safe")]
    report = asyncio.run(evaluate(rows, tmp_path / "bench.db", use_history=True))
    for key in ["import/b", "fixture/a"]:
        assert all(m["errors"] == [] for m in report["by_work"][key].values())


def test_corpus_index_and_report():
    data = json.loads(INDEX.read_bytes())
    report = json.loads((ROOT / "eval/context_metrics.json").read_bytes())
    assert report["annotations"] == hashlib.sha256(INDEX.read_bytes()).hexdigest()
    assert report["weights"] == hashlib.sha256(MODEL.read_bytes()).hexdigest()
    assert report["training_controls"] == len(list(controls()))
    assert set(data) == set(report["folds"]) == {"dream", "fanren", "hacks"}
    for work, spec in data.items():
        assert len(set(spec["indices"])) == len(spec["indices"]) == len(spec["labels"])
        assert set(spec["labels"]) <= set("shcx")
        fold = report["folds"][work]
        assert fold["test"] == len(spec["labels"].replace("x", ""))
        assert fold["train"] + fold["test"] == 325
    for mode in ["protect", "balanced"]:
        results = report["pooled"][mode]
        assert results["context"]["differences"] <= results["off"]["differences"]
        for engine in ["python", "extension"]:
            assert results["episode"][engine]["f1"] > results["text"][engine]["f1"]


def test_corpus_rebuild_and_training():
    source = [["1", "2", "他回来了"], ["2", "1", "异集"], ["1", "1", "下一集"],
              ["1", "2", "同时"], ["1", "3", "以后"], ["篇章01", "3", "画面好看"]]
    indices = [0, 4, 5]
    serialized = json.dumps([[i, *source[i]] for i in indices], ensure_ascii=False).encode()
    spec = dict(indices=indices, labels="hxs", targets=hashlib.sha256(serialized).hexdigest())
    a, b = windows("a", spec, source)
    assert a["history"] == [[1000, "下一集"]] and a["episode"] == 1
    assert b["episode"] == 0 and not b["history"]
    with pytest.raises(ValueError, match="ordering"):
        windows("a", spec, source[::-1])
    b["work"] = "b"
    for name, train, test in folds([a, b]):
        assert {t["work"] for t in test} == {name}
        assert all(t["work"] != name for t in train)
    assert fit([a, b]) == fit([b, a])
    with pytest.raises(ValueError, match="overlapping"):
        validate([a, a])
    with pytest.raises(ValueError, match="window"):
        validate([dict(a, history=[[a["ms"], "同时"]])])


def test_local_review_resumes_and_checks_dataset(tmp_path):
    path = tmp_path / "timed.json"
    row = dict(ms=5000, text="这首好听", work="a", title="1", history=[], label="hint")
    path.write_text(json.dumps([row, dict(row, text="词曲真好")]), encoding="utf8")
    answers = iter(["invalid", "s", "q"])
    review(tmp_path, lambda _: next(answers))
    assert not (tmp_path / "reviewed.json").exists()
    review(tmp_path, lambda _: "x")
    assert json.loads((tmp_path / "reviewed.json").read_bytes()) == [dict(row, label="safe")]
    path.write_bytes(b"[]")
    with pytest.raises(ValueError, match="变动"):
        review(tmp_path)


def test_context_malformed_inputs_parity():
    """验证双端 context 对空数组、负数/NaN/bool 集数与时间戳的容错与判定一致。"""
    # 负数或非整数集数不得把正集数误标为 future_ep
    for bad_ep in (-1, 0, False, float("nan")):
        assert "future_ep" not in describe("第3集队长退场", bad_ep)[1]
    assert classify([], 3, use_history=True) == {}

    class _RawRow:
        def __init__(self, text, sec):
            self.text = text
            self.video_time_sec = sec

    bad_rows = [
        _RawRow("第8集队长退场", True),
        _RawRow("第8集队长退场", -1.5),
        _RawRow("第8集队长退场", float("nan")),
        _RawRow(None, 5.0),
    ]
    assert classify(bad_rows, 3, use_history=True) == {}

    js = """
      const assert = require('assert');
      const ctx = require('./extension/context');
      for (const badEp of [-1, 0, NaN, 1.5, null]) {
        assert(!ctx.describe('第3集队长退场', badEp).flags.has('future_ep'));
      }
      assert.strictEqual(ctx.classify([], 3, true).size, 0);
      assert.strictEqual(ctx.classify(null, 3, true).size, 0);
      assert.strictEqual(ctx.classify([
        null,
        {text: '第8集队长退场', video_time_sec: true},
        {text: '第8集队长退场', video_time_sec: -1.5},
        {text: '第8集队长退场', video_time_sec: NaN},
        {text: null, video_time_sec: 5.0},
      ], 3, true).size, 0);
      console.log('CONTEXT_EDGE_OK');
    """
    proc = subprocess.run(["node", "-e", js], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=True)
    assert "CONTEXT_EDGE_OK" in proc.stdout
