"""Offline CI checks. Never fetch or print real comments."""
import base64
from collections import Counter
import hashlib
import json
import subprocess

import pytest
from fastapi.testclient import TestClient

from eval.spoilerbench import Case, fixtures
from spoiler_lock.config import PROJECT_ROOT, Settings
from spoiler_lock.danmaku.risk import MODEL, DIM, score, review
from spoiler_lock.server.app import create_app
from training.real_data import INDEX, reconstruct, verify
from training.train_risk import examples, fit


def test_index_and_artifacts():
    report = json.loads((PROJECT_ROOT / "eval/real_metrics.json").read_bytes())
    assert report["index_sha256"] == hashlib.sha256(INDEX.read_bytes()).hexdigest()
    assert report["model_sha256"] == hashlib.sha256(MODEL.read_bytes()).hexdigest()
    model = json.loads(MODEL.read_bytes())
    assert model["real"] == 382 and model["synthetic"] == 2615
    assert len(base64.b64decode(model["weights"], validate=True)) == DIM
    data = json.loads(INDEX.read_bytes())
    for split, count in [("train", 382), ("dev", 106), ("held", 126)]:
        spec = data[split]
        assert len(spec["indices"]) == len(set(spec["indices"])) == len(spec["labels"])
        assert len(spec["labels"].replace("x", "")) == count
        assert set(spec["labels"]) == set("shcx")
    assert not set(data["dev"]["indices"]).intersection(data["held"]["indices"])


def test_data_validation_and_repeatable_training():
    with pytest.raises(ValueError, match="checksum"):
        verify("verify.txt", b"untrusted")
    spec = {"indices": [0, 1, 2], "labels": "shx"}
    src = ["蓝色", "偷偷提醒", "不确定"]
    spec["sha256"] = hashlib.sha256(json.dumps(list(enumerate(src)), ensure_ascii=False).encode()).hexdigest()
    rows = reconstruct(spec, src, set())
    assert Counter(r.label for r in rows) == {"safe": 1, "hint": 1}
    with pytest.raises(ValueError, match="index"):
        reconstruct(spec, src[::-1], set())
    with pytest.raises(ValueError, match="overlap"):
        examples(rows, {"蓝色"})
    with pytest.raises(ValueError, match="Conflicting"):
        examples(rows + [Case(work="another", episode=0, text="蓝 色！", label="hint")], set())
    with pytest.raises(ValueError, match="annotated"):
        examples(rows + [Case(work="a", episode=0, text="未标注")], set())
    train = examples(rows + rows, set())
    assert len(train) == 2
    assert fit(train, []) == fit(train, [])


def test_integer_inference_parity():
    texts = [r.text for r in fixtures()] + ["记住雨伞", "这段翻译怪怪的", "第４话🎵🌟" * 23,
                                           "🐿️记住💡回头看看", "✈️" * 200, "Ａ.Ｂ_Ｃ", "e\u0301🚀"]
    script = """
      const {score,review} = require('./extension/semantic');
      const texts = JSON.parse(require('fs').readFileSync(0,'utf8'));
      console.log(JSON.stringify(texts.map(t => [score(t), ...[true,false].map(b => review(t,b)?.label ?? null)])));
    """
    out = subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, input=json.dumps(texts),
                         capture_output=True, check=True, text=True)
    assert json.loads(out.stdout) == [
        [score(t), *[(review(t, b) or (None,))[0] for b in [True, False]]] for t in texts]
    assert review("他会被杀", True) is None
    assert review("🎆" * 100, True) is None


def test_risk_modes_and_pack_priority(tmp_path):
    with TestClient(create_app(Settings(db_path=str(tmp_path / "risk.db")))) as client:
        url = "/api/danmaku/filter"
        body = {"items": [{"text": t} for t in ["记住雨伞", "记住这扇窗", "这段翻译怪怪的", "他下一集就会死"]]}
        assert client.post(url, json=dict(body, risk_mode="unknown")).status_code == 422
        for mode, expected in [(None, [True]*4), ("balanced", [True, True, False, True]),
                               ("off", [False, False, True, True])]:
            result = client.post(url, json=body if mode is None else dict(body, risk_mode=mode)).json()
            assert [d["blocked"] for d in result["decisions"]] == expected
            if mode != "off":
                for d in result["decisions"][:2]:
                    assert d["stage"] == "L2_RISK_MODEL" and d["text"] == "" and not d["matched_terms"]
            assert result["stats"]["l2_scored_count"] + result["stats"]["l1_fast_pass_count"] == 4
        req = dict(pack_id="tide_letters", episode=2, position_ms=0, risk_mode="balanced",
                   items=[{"text": "岚舟这段翻译怪怪的"}, {"text": "记住雨伞"}])
        result = client.post(url, json=req).json()["decisions"]
        assert result[0]["blocked"] and all(d["stage"] != "L2_RISK_MODEL" for d in result)
