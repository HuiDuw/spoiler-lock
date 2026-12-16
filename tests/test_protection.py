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


def test_cjk_deobfuscation_python_and_js_parity():
    from spoiler_lock.danmaku.shield import normalize_danmaku_text

    samples = [
        "真·凶·就·是·他",
        "真\u200b由\u200b理\u200b遇\u200b害",
        "孵\u00ad化\u3164者",
        "助.手.会.死",
        "不/可/视/之/手",
        "后_面_很_刀",
        "灵—魂—宝—石",
        "BGM-真好听",
        "1.048596",
        "作画太强了---",
        "嘟·嘟·噜！",
    ]
    script = """
      const { normalizeDanmakuText } = require('./extension/textcnn_runtime');
      const samples = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
      process.stdout.write(JSON.stringify(samples.map(s => normalizeDanmakuText(s))));
    """
    js_norm = json.loads(
        subprocess.check_output(["node", "-e", script], cwd=PROJECT_ROOT, input=json.dumps(samples).encode())
    )
    py_norm = [normalize_danmaku_text(s) for s in samples]
    assert js_norm == py_norm
    assert py_norm[0] == "真凶就是他"
    assert py_norm[1] == "真由理遇害"
    assert py_norm[2] == "孵化者"
    assert py_norm[7] == "BGM-真好听"
    assert py_norm[8] == "1.048596"
    assert py_norm[9] == "作画太强了---"


def test_obfuscation_regression_zero_error_and_parity(tmp_path: Path):
    import asyncio
    import sys

    eval_dir = str(PROJECT_ROOT / "eval")
    if eval_dir not in sys.path:
        sys.path.insert(0, eval_dir)
    import spoilerbench

    rows = spoilerbench.load(PROJECT_ROOT / "eval/obfuscation_cases.json")
    assert len(rows) >= 40
    res = asyncio.run(spoilerbench.evaluate(rows, tmp_path / "obf.db"))
    assert res["mismatch_rows"] == []
    for work, stats in res["by_work"].items():
        assert stats["python"]["errors"] == [], f"{work} python errors: {stats['python']}"
        assert stats["extension"]["errors"] == [], f"{work} extension errors: {stats['extension']}"


def test_page_shield_deobfuscation_comments_and_keywords():
    script = """
      const assert = require('node:assert/strict');
      const ps = require('./extension/page_shield');
      assert.equal(ps.deobfuscateCjk('真·凶·就·是·他'), '真凶就是他');
      assert.equal(ps.deobfuscateCjk('孵\\u200b化\\u3164者'), '孵化者');
      assert.equal(ps.matchCustomKeyword('这集里真·由·理太危了', ['真由理']), '真由理');
      assert.equal(ps.matchCustomKeyword('白\\u200b鲸袭击车队', ['白\\u00ad鲸']), '白\\u00ad鲸');
      assert.equal(ps.matchCustomKeyword('BGM-真好听', ['真凶']), null);
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


def test_guardrail_blocks_obfuscated_leaks(tmp_path: Path):
    from spoiler_lock.engine.guardrail import SpoilerGuardrail
    from spoiler_lock.store.temporal_store import TemporalStore

    store = TemporalStore(tmp_path / "guard.db")
    store.ingest_from_dir(PROJECT_ROOT / "data/packs")
    guard = SpoilerGuardrail()

    ans1, rep1 = guard.audit("其实铃·羽真正的身份是约·翰·提·托。", "steins_gate", 5, store)
    assert not rep1.passed and "护栏已拦截" in ans1

    ans2, rep2 = guard.audit("店长就是隐秘的 F\u200bB 代号执行者。", "steins_gate", 5, store)
    assert not rep2.passed and "护栏已拦截" in ans2

    ans3, rep3 = guard.audit("对方是闪·光·的·指·压·师。", "steins_gate", 5, store)
    assert not rep3.passed and "护栏已拦截" in ans3

    safe, rep_ok = guard.audit("截至 EP05，冈伦与红莉栖正在调试电话微波炉（暂定）。", "steins_gate", 5, store)
    assert rep_ok.passed and "截至 EP05" in safe


def test_middle_dot_terms_parity_and_unlock(tmp_path: Path):
    import asyncio
    from spoiler_lock.danmaku.shield import DanmakuShield
    from spoiler_lock.engine.guardrail import SpoilerGuardrail
    from spoiler_lock.schemas import DanmakuFilterRequest, DanmakuItem
    from spoiler_lock.store.temporal_store import TemporalStore

    store = TemporalStore(tmp_path / "dot.db")
    store.ingest_from_dir(PROJECT_ROOT / "data/packs")
    store.ingest_from_dir(PROJECT_ROOT / "hub/packs")
    shield = DanmakuShield(store=store)
    guard = SpoilerGuardrail()

    vinland_samples = [
        "卢修斯·阿尔托里乌斯·卡斯图斯",
        "卢修斯阿尔托里乌斯卡斯图斯",
        "卢 修 斯·阿 尔 托 里 乌 斯·卡 斯 图 斯",
    ]
    res_vin_ep1 = asyncio.run(
        shield.filter_batch(
            DanmakuFilterRequest(
                pack_id="vinland_saga_s1",
                episode=1,
                items=[DanmakuItem(id=f"v{i}", text=t) for i, t in enumerate(vinland_samples)],
            )
        )
    )
    assert all(d.blocked and d.label == "HARD_SPOILER" for d in res_vin_ep1.decisions)

    res_vin_ep24 = asyncio.run(
        shield.filter_batch(
            DanmakuFilterRequest(
                pack_id="vinland_saga_s1",
                episode=24,
                items=[DanmakuItem(id=f"v{i}", text=t) for i, t in enumerate(vinland_samples)],
            )
        )
    )
    assert all(not d.blocked for d in res_vin_ep24.decisions)

    sg_samples = ["约翰·提托是铃羽", "约翰提托是铃羽"]
    res_sg_ep3 = asyncio.run(
        shield.filter_batch(
            DanmakuFilterRequest(
                pack_id="steins_gate",
                episode=3,
                items=[DanmakuItem(id=f"s{i}", text=t) for i, t in enumerate(sg_samples)],
            )
        )
    )
    assert all(d.blocked and d.label == "HARD_SPOILER" for d in res_sg_ep3.decisions)

    _, rep_vin_1 = guard.audit("其实他的真名是卢修斯阿尔托里乌斯卡斯图斯。", "vinland_saga_s1", 1, store)
    _, rep_vin_24 = guard.audit("剧中提及阿谢拉特名号卢修斯·阿尔托里乌斯·卡斯图斯。", "vinland_saga_s1", 24, store)
    assert not rep_vin_1.passed and rep_vin_24.passed

    _, rep_sg_3 = guard.audit("早就知道约翰提托是铃羽了。", "steins_gate", 3, store)
    _, rep_sg_14 = guard.audit("EP14 中确认约翰·提托是铃羽。", "steins_gate", 14, store)
    assert not rep_sg_3.passed and rep_sg_14.passed

    # 校验浏览器端 StandaloneEngine 与 Python 端在带中点/去中点词条上严格同源
    js_script = """
      const fs = require('node:fs');
      const assert = require('node:assert/strict');
      const { StandaloneEngine } = require('./extension/textcnn_runtime');
      const bundle = {};
      for (const rel of ['./data/packs/steins_gate.json', './hub/packs/vinland_saga_s1.json']) {
        const p = JSON.parse(fs.readFileSync(rel, 'utf8'));
        bundle[p.pack_id] = p;
      }
      const engine = new StandaloneEngine();
      const bin = fs.readFileSync('./extension/assets/textcnn_int8.bin');
      const meta = JSON.parse(fs.readFileSync('./extension/assets/textcnn_meta.json', 'utf8'));
      engine.loadModel(bin.buffer.slice(bin.byteOffset, bin.byteOffset + bin.byteLength), meta);

      const vinItems = [
        { id: 'v0', text: '卢修斯·阿尔托里乌斯·卡斯图斯' },
        { id: 'v1', text: '卢修斯阿尔托里乌斯卡斯图斯' },
        { id: 'v2', text: '卢 修 斯·阿 尔 托 里 乌 斯·卡 斯 图 斯' },
      ];
      const vinEp1 = engine.filterBatchStandalone('vinland_saga_s1', 1, vinItems, bundle);
      assert.equal(vinEp1.decisions.every(d => d.blocked && d.label === 'HARD_SPOILER'), true);
      const vinEp24 = engine.filterBatchStandalone('vinland_saga_s1', 24, vinItems, bundle);
      assert.equal(vinEp24.decisions.every(d => !d.blocked), true);

      const sgItems = [{ id: 's0', text: '约翰·提托是铃羽' }, { id: 's1', text: '约翰提托是铃羽' }];
      const sgEp3 = engine.filterBatchStandalone('steins_gate', 3, sgItems, bundle);
      assert.equal(sgEp3.decisions.every(d => d.blocked && d.label === 'HARD_SPOILER'), true);
      const sgEp14 = engine.filterBatchStandalone('steins_gate', 14, sgItems, bundle);
      assert.equal(sgEp14.decisions.every(d => !d.blocked), true);
    """
    subprocess.run(["node", "-e", js_script], cwd=PROJECT_ROOT, check=True)

