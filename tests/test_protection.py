"""Guard regressions shared by the Python and browser paths."""

import json
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from spoiler_lock.config import PROJECT_ROOT, Settings
from spoiler_lock.server.app import create_app


def browser_decisions(batches):
    script = """
    const fs = require('fs');
    const { StandaloneEngine } = require('./extension/textcnn_runtime');
    const packs = require('./extension/assets/packs_bundle.json');
    const engine = new StandaloneEngine();
    const b = fs.readFileSync('extension/assets/textcnn_int8.bin');
    engine.loadModel(b.buffer.slice(b.byteOffset,b.byteOffset+b.byteLength),
                     require('./extension/assets/textcnn_meta.json'));
    const batches = JSON.parse(fs.readFileSync(0, 'utf8'));
    const results = batches.map(batch => {
      const result = engine.filterBatchStandalone(batch.pack_id, batch.episode, batch.items,
                                                   batch.pack_id === 'generic' ? {} : packs);
      return [result.pack_id, result.decisions.map(d => d.blocked)];
    });
    process.stdout.write(JSON.stringify(results));
    """
    return json.loads(subprocess.run(
        ["node", "-e", script], cwd=PROJECT_ROOT, check=True, capture_output=True,
        input=json.dumps(batches), text=True, encoding="utf-8",
    ).stdout)


def test_no_pack_required(tmp_path: Path) -> None:
    cases = json.loads((PROJECT_ROOT / "eval/generic_danmaku_cases.json").read_text(encoding="utf-8"))
    items = [{"text": case["text"]} for case in cases]
    expected = [case["blocked"] for case in cases]
    settings = Settings(db_path=str(tmp_path / "empty.db"), packs_dir=str(tmp_path / "missing"))
    batches = [{"pack_id": pid, "episode": 0, "items": items} for pid in ("generic", "unknown")]
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/packs").json() == []
        for batch in [*batches, {"items": items}]:
            result = client.post("/api/danmaku/filter", json=batch).json()
            assert result["pack_id"] == "generic"
            assert [d["blocked"] for d in result["decisions"]] == expected
            for d in result["decisions"]:
                if d["blocked"]:
                    assert not d["text"] and not d["matched_terms"]
    assert browser_decisions(batches) == [["generic", expected]] * len(batches)


def test_all_future_terms_before_fast_pass(tmp_path: Path) -> None:
    batches = []
    for path in (PROJECT_ROOT / "data/packs").glob("*.json"):
        pack = json.loads(path.read_text(encoding="utf-8"))
        items = [{"text": t["term"]} for t in pack["spoiler_lexicon"] if t["revealed_at_ep"] > 1]
        batches.append({"pack_id": pack["pack_id"], "episode": 1, "items": items})
    settings = Settings(db_path=str(tmp_path / "packs.db"))
    with TestClient(create_app(settings)) as client:
        for batch, (pid, blocked) in zip(batches, browser_decisions(batches), strict=True):
            result = client.post("/api/danmaku/filter", json=batch).json()
            assert pid == result["pack_id"] == batch["pack_id"]
            assert len(blocked) == len(batch["items"]) and all(blocked)
            assert all(d["blocked"] for d in result["decisions"])


def test_guardrail_metadata_is_safe_in_json_and_sse(tmp_path: Path) -> None:
    settings = Settings(db_path=str(tmp_path / "test.db"), llm_mode="mock")
    with TestClient(create_app(settings)) as client:
        req = {"pack_id": "steins_gate", "episode": 5, "query": "铃羽是谁？", "simulate_leaky_llm": True}
        for endpoint in ["/api/qa", "/api/qa/stream"]:
            resp = client.post(endpoint, json=req)
            assert resp.status_code == 200
            assert "fallback_safe" in resp.text
            for forbidden in ["亲生女儿", "2036", "店长天王寺裕吾会暴露", "父女关系"]:
                assert forbidden not in resp.text


def test_unicode_short_path_agrees_on_character_count():
    from spoiler_lock.danmaku.shield import DanmakuShield

    texts = ["🌈🌈🌈", "好听🎵🎵", "🎵🎵🎵🎵🎵", "𠮷野家🍚", "🎵下集", "他会死😲"]
    script = """
      const {StandaloneEngine} = require('./extension/textcnn_runtime');
      const engine = new StandaloneEngine();
      const texts = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
      process.stdout.write(JSON.stringify(texts.map(text => engine.isL1FastPass(text))));
    """
    result = subprocess.check_output(["node", "-e", script], cwd=PROJECT_ROOT, input=json.dumps(texts).encode())
    assert json.loads(result) == [DanmakuShield._is_l1_fast_pass(text) for text in texts]
