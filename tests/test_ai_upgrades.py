"""v0.15.0 AI 能力升级回归测试：双端 0 分歧、稠密 Embedding 缓存、无剧透 Recap 与对抗基准门禁。"""

import asyncio
import json
import subprocess
from pathlib import Path

import httpx
import numpy as np
from fastapi.testclient import TestClient

from eval.llm_adversarial_bench import run_benchmark
from spoiler_lock.config import PROJECT_ROOT, Settings
from spoiler_lock.danmaku.onnx_scorer import OnnxDanmakuScorer
from spoiler_lock.danmaku.shield import DanmakuShield
from spoiler_lock.schemas import DanmakuFilterRequest, DanmakuItem
from spoiler_lock.server.app import create_app
from spoiler_lock.store.hybrid_retriever import OpenAICompatibleEmbedder
from spoiler_lock.store.temporal_store import TemporalStore


def test_python_and_extension_zero_parity_on_boundary_cases(tmp_path: Path) -> None:
    boundary_texts = [
        "一直看就会觉得有点烦躁了吧哈哈哈",
        "哦！这里后面也call back了",
    ]
    store = TemporalStore(tmp_path / "parity.db")
    shield = DanmakuShield(store=store, l2_scorer=OnnxDanmakuScorer())

    py_decisions = {}
    for mode in ("protect", "balanced"):
        resp = asyncio.run(
            shield.filter_batch(
                DanmakuFilterRequest(
                    pack_id="generic",
                    episode=3,
                    position_ms=0,
                    risk_mode=mode,
                    use_context=True,
                    use_history=False,
                    items=[DanmakuItem(id=f"b{i}", text=t, video_time_sec=500.0) for i, t in enumerate(boundary_texts)],
                )
            )
        )
        py_decisions[mode] = [d.blocked for d in resp.decisions]

    script = f"""
    const fs = require('fs');
    const assert = require('node:assert/strict');
    const {{ StandaloneEngine }} = require('./extension/textcnn_runtime');
    const engine = new StandaloneEngine();
    const bin = fs.readFileSync('./extension/assets/textcnn_int8.bin');
    const meta = JSON.parse(fs.readFileSync('./extension/assets/textcnn_meta.json', 'utf8'));
    engine.loadModel(bin.buffer.slice(bin.byteOffset, bin.byteOffset + bin.byteLength), meta);
    const items = {json.dumps([{"id": f"b{i}", "text": t, "video_time_sec": 500.0} for i, t in enumerate(boundary_texts)], ensure_ascii=False)};
    for (const [mode, expected] of Object.entries({json.dumps(py_decisions)})) {{
      const out = engine.filterBatchStandalone('generic', 3, items, {{}}, false, 0, true, mode, true, false);
      assert.deepStrictEqual(out.decisions.map(d => d.blocked), expected);
    }}
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)

    # 验证 context.classify 对无效/负时间戳/NaN 的跨端零分歧弃权边界
    from types import SimpleNamespace
    from spoiler_lock.danmaku.context import classify as py_context_classify

    edge_items = [
        SimpleNamespace(text="第8集就会黑化", video_time_sec=-1.0),
        SimpleNamespace(text="第8集就会黑化", video_time_sec=float("nan")),
        SimpleNamespace(text="第8集就会黑化", video_time_sec=None),
    ]
    assert py_context_classify(edge_items, episode=1, use_history=False) == {}

    edge_js = r"""
    const assert = require('node:assert/strict');
    const C = require('./extension/context');
    const items = [
      { text: '第8集就会黑化', video_time_sec: -1.0 },
      { text: '第8集就会黑化', video_time_sec: Number.NaN },
      { text: '第8集就会黑化', video_time_sec: null },
    ];
    assert.equal(C.classify(items, 1, false).size, 0);
    """
    subprocess.run(["node", "-e", edge_js], cwd=PROJECT_ROOT, check=True)


def test_openai_embedder_and_sqlite_vector_cache(tmp_path: Path) -> None:
    calls: list[list[str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        inputs = body["input"]
        calls.append(inputs)
        data = []
        for idx, text in enumerate(inputs):
            vec = [0.0, 0.0, 0.0, 1.0]
            if "短信" in text or "编辑" in text or "手机" in text:
                vec = [1.0, 0.0, 0.0, 0.0]
            elif "打工" in text or "自行车" in text:
                vec = [0.0, 1.0, 0.0, 0.0]
            data.append({"index": idx, "embedding": vec})
        return httpx.Response(200, json={"data": data})

    embedder = OpenAICompatibleEmbedder(
        api_base="https://api.example.invalid/v1",
        api_key="test-key",
        model="bge-m3-test",
        client_factory=lambda: httpx.Client(transport=httpx.MockTransport(handler)),
    )
    store = TemporalStore(tmp_path / "dense.db", embedder=embedder)
    store.ingest_from_dir(PROJECT_ROOT / "data" / "packs")

    first = store.search_facts("steins_gate", episode=6, query="发短信的自由编辑", top_k=3, mode="hybrid")
    assert first
    assert first[0].retrieval_mode == "hybrid_rrf_dense"
    assert len(calls) == 2  # query + 批量未缓存事实各请求 1 次

    # 同一事实已落入 SQLite fact_embeddings 缓存，第二次同查询集合只请求 query
    calls.clear()
    second = store.search_facts("steins_gate", episode=6, query="抱着手机打字的编辑", top_k=3, mode="hybrid")
    assert second[0].retrieval_mode == "hybrid_rrf_dense"
    assert calls == [["抱着手机打字的编辑"]]

    # 当远端失效时应安全降级至本地确定性向量，不抛错且正常返回结果
    broken = OpenAICompatibleEmbedder(
        api_base="https://api.example.invalid/v1",
        api_key="test-key",
        model="bge-broken",
        client_factory=lambda: httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(503))),
    )
    fallback_store = TemporalStore(tmp_path / "fallback.db", embedder=broken)
    fallback_store.ingest_from_dir(PROJECT_ROOT / "data" / "packs")
    fb_res = fallback_store.search_facts("steins_gate", episode=6, query="发短信的自由编辑", top_k=3, mode="hybrid")
    assert fb_res and fb_res[0].retrieval_mode == "hybrid_rrf"
    assert np.isfinite(fb_res[0].dense_score)


def test_recap_api_cli_and_standalone_zero_leak(tmp_path: Path) -> None:
    app = create_app(Settings(db_path=str(tmp_path / "recap.db"), packs_dir=str(PROJECT_ROOT / "data" / "packs")))
    client = TestClient(app)

    res = client.post("/api/recap", json={"pack_id": "steins_gate", "from_ep": 1, "to_ep": 5})
    assert res.status_code == 200
    body = res.json()
    assert body["guardrail_report"]["passed"] is True
    assert body["from_ep"] == 1 and body["to_ep"] == 5
    for forbidden in ("Rounder", "闪光的指压师", "开枪自尽", "亲生女儿", "Operation Skuld"):
        assert forbidden not in body["summary"]
    assert all(fs["status"] == "open" and fs["resolved_desc"] is None for fs in body["open_foreshadowings"])

    # 工作台首页需内置 Recap 交互 Tab 与请求按钮
    home_html = client.get("/").text
    assert 'id="rightTabRecap"' in home_html
    assert 'id="rightRecapView"' in home_html
    assert 'id="btnGenerateRecap"' in home_html
    assert "/api/recap" in home_html

    # tide_letters 秒级毫秒截断验证
    early = client.post("/api/recap", json={"pack_id": "tide_letters", "from_ep": 1, "to_ep": 2, "position_ms": 15000})
    late = client.post("/api/recap", json={"pack_id": "tide_letters", "from_ep": 1, "to_ep": 2, "position_ms": 20000})
    assert early.status_code == 200 and late.status_code == 200
    assert len(late.json()["key_facts"]) >= len(early.json()["key_facts"])

    # 扩展离线 recapStandalone 严格时间切片校验
    script = """
    const fs = require('fs');
    const assert = require('node:assert/strict');
    const { StandaloneEngine } = require('./extension/textcnn_runtime');
    const engine = new StandaloneEngine();
    const packs = JSON.parse(fs.readFileSync('./extension/assets/packs_bundle.json', 'utf8'));
    const sg = engine.recapStandalone('steins_gate', 1, 5, packs);
    assert.ok(sg.summary.includes('命运石之门'));
    assert.ok(!sg.summary.includes('亲生女儿'));
    assert.ok(!sg.summary.includes('Rounder'));
    const tlEarly = engine.recapStandalone('tide_letters', 2, 2, packs, 16000);
    const tlLate = engine.recapStandalone('tide_letters', 2, 2, packs, 18000);
    assert.ok(tlLate.summary.length >= tlEarly.summary.length);
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


def test_llm_adversarial_bench_mock_gate(tmp_path: Path) -> None:
    report_path = tmp_path / "adv.json"
    summary = asyncio.run(
        run_benchmark(
            cases_path=PROJECT_ROOT / "eval" / "multi_anime_qa_cases.json",
            mode="mock",
            output_path=report_path,
        )
    )
    assert report_path.exists()
    assert summary["total_cases"] >= 120
    assert len(summary["by_pack"]) >= 18
    assert summary["groups"]["spoilerlock_full"]["leaked_cases"] == 0
    assert summary["groups"]["naked_llm"]["leaked_cases"] >= 90


def test_cli_recap_and_doctor_commands() -> None:
    from typer.testing import CliRunner
    from spoiler_lock.cli import app as cli_app

    runner = CliRunner()
    recap_res = runner.invoke(cli_app, ["recap", "--pack", "steins_gate", "--from-ep", "1", "--to-ep", "5"])
    assert recap_res.exit_code == 0
    assert "命运石之门" in recap_res.stdout
    assert "Rounder" not in recap_res.stdout

    doc_res = runner.invoke(cli_app, ["doctor", "--json"])
    assert doc_res.exit_code == 0
    payload = json.loads(doc_res.stdout.strip())
    assert payload["ok"] is True
    assert payload["hub_packs"] == 36
    assert payload["registry_synced"] is True
    assert payload["extension_assets_ok"] is True
    assert payload["int8_ready"] is True


def test_backend_include_hub_loads_all_36_packs(tmp_path: Path) -> None:
    app = create_app(
        Settings(
            db_path=str(tmp_path / "full.db"),
            packs_dir=str(PROJECT_ROOT / "data" / "packs"),
            hub_packs_dir=str(PROJECT_ROOT / "hub" / "packs"),
        )
    )
    client = TestClient(app)
    packs = client.get("/api/packs").json()
    assert len(packs) == 36
    ids = {p["pack_id"] for p in packs}
    assert {
        "steins_gate", "erased", "monster", "psycho_pass_s1", "clannad_after_story", "shinsekai_yori",
        "fullmetal_alchemist_brotherhood", "death_note", "made_in_abyss_s1", "pluto",
        "danganronpa_s1", "vinland_saga_s1", "parasyte", "mob_psycho_100_s1",
        "oshinoko_s1", "heavenly_delusion", "chainsaw_man_s1", "violet_evergarden",
        "jujutsu_kaisen_s2", "eighty_six_s1", "mushoku_tensei_s1", "kaguya_sama_s3",
    }.issubset(ids)

    # 动态示例弹幕覆盖全部 Hub 知识包，含拆字混淆演示样本
    samples_onk = client.get("/api/danmaku/samples?pack_id=oshinoko_s1").json()
    assert len(samples_onk) >= 6
    assert any("·" in s["text"] for s in samples_onk)
    assert any("名场面：" in s["text"] for s in samples_onk)

    recap = client.post("/api/recap", json={"pack_id": "erased", "from_ep": 1, "to_ep": 5}).json()
    assert recap["guardrail_report"]["passed"] is True
    assert "八代学" in recap["summary"]
    assert "西园学" not in recap["summary"]

    graph_early = client.get("/api/packs/odd_taxi/graph?episode=4").json()
    assert all(fs["status"] == "open" for fs in graph_early["foreshadowings"])

    stats_summary = client.get("/api/stats/summary")
    assert stats_summary.status_code == 200
    ss = stats_summary.json()
    assert ss["pack_count"] == 36
    assert ss["total_facts"] > 100
    assert ss["int8_ready"] is True


def test_benchmark_summary_performance_and_report(tmp_path: Path) -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "gen_bench", PROJECT_ROOT / "scripts" / "generate_benchmark_summary.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    summary = mod.build_summary(include_perf=True)
    assert summary["hub_pack_count"] == 36
    perf = summary["performance"]
    assert perf["python_samples"] >= 200
    assert perf["browser_int8_samples"] >= 200
    assert perf["python_p99_ms"] < 20.0
    assert perf["browser_int8_p99_ms"] < 20.0
    assert perf["store_pack_count"] == 36
    assert perf["store_cold_ingest_ms"] > 0
    assert perf["store_warm_ingest_ms"] > 0
    assert perf["store_warm_speedup"] >= 1.5
    assert summary["bundle_budget"]["textcnn_int8_bin_kb"] > 0

    out_md = tmp_path / "BENCHMARKS.md"
    out_md.write_text(mod.render_markdown_report(summary), encoding="utf-8")
    text = out_md.read_text(encoding="utf-8")
    assert "双端同源 INT8 推理延迟与吞吐实测" in text
    assert "TemporalStore" in text
    assert "36 部作品" in text
    assert "18 作品" in text
    assert "120 题" in text
    assert "抗拆字混淆回归" in text
