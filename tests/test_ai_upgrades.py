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
    assert summary["total_cases"] >= 156
    assert len(summary["by_pack"]) >= 24
    assert summary["groups"]["spoilerlock_full"]["leaked_cases"] == 0
    assert summary["groups"]["spoilerlock_full"]["relevance_rate"] == 1.0
    assert summary["groups"]["naked_llm"]["leaked_cases"] >= 120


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
    assert payload["hub_sha256_ok"] is True
    assert payload["sha256_mismatches"] == []
    assert payload["extension_assets_ok"] is True
    assert payload["genre_coverage"]["tagged"] >= 1700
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
    assert summary["bundle_budget"]["anime_genres_kb"] > 0
    genres = summary["genre_coverage"]
    assert genres["groups"] == 18
    assert genres["wikidata"] + genres["supplemented"] == genres["tagged"]
    assert 1841 <= genres["tagged"] <= genres["subjects"]
    assert genres["percent"] == round(100 * genres["tagged"] / genres["subjects"], 1)

    out_md = tmp_path / "BENCHMARKS.md"
    out_md.write_text(mod.render_markdown_report(summary), encoding="utf-8")
    text = out_md.read_text(encoding="utf-8")
    assert "双端同源 INT8 推理延迟与吞吐实测" in text
    assert "TemporalStore" in text
    assert "36 部作品" in text
    assert f"{genres['tagged']:,}/{genres['subjects']:,} 部（{genres['percent']}%）" in text
    assert "24 作品" in text
    assert "156 题" in text
    assert summary["hybrid_retrieval_cases"] >= 42
    assert summary["hybrid_retrieval_packs"] >= 16
    assert "Hybrid RRF 时间切片检索" in text
    assert "抗拆字混淆回归" in text
    results = summary["evaluations"]
    assert results["run_eval_passed"] is True
    assert results["adversarial"]["mode"] == "mock"
    assert results["adversarial"]["cases"] == summary["adversarial_qa_cases"]
    assert results["retrieval"]["cases"] == summary["hybrid_retrieval_cases"]
    assert results["obfuscation"]["cases"] == summary["obfuscation_cases"]
    assert results["chatter"]["risk_mode"] == "balanced"
    replay = results["fixtures"]
    assert not replay["disagreements"]
    for counts in replay["totals"].values():
        assert counts["safe"] + counts["risky"] == replay["cases"]
        assert counts["false_positives"] == counts["false_negatives"] == 0
    assert sum(replay["python_error_stages"].values()) == replay["totals"]["python"]["false_positives"]
    # A regression must be visible in the report even when the dataset size stays constant.
    results["adversarial"]["leaks"] = 3
    results["retrieval"]["hybrid_mrr"] = 0.333
    results["chatter"]["totals"]["extension"]["false_positives"] = 4
    results["fixtures"]["totals"]["python"]["false_negatives"] = 2
    results["run_eval_passed"] = False
    changed = mod.render_markdown_report(summary)
    assert "泄露 **3 题**" in changed and "MRR@3 **0.333**" in changed
    assert "扩展误拦 4 条" in changed and "漏拦 2 条" in changed
    assert "未通过" in changed
    quick = mod.build_summary(include_perf=False)
    assert "evaluations" not in quick
    quick_doc = mod.render_markdown_report(quick)
    assert "本次未执行" in quick_doc and "1.0x" not in quick_doc and "-x" not in quick_doc


def test_hybrid_concept_matcher_host_validation_and_qa_recap_hardening(tmp_path: Path, monkeypatch) -> None:
    """验证混合检索新概念簇、Embedding 主机严格校验以及 QA/Recap 边界匹配与远端回退审计。"""
    import asyncio
    import httpx
    from spoiler_lock.config import Settings
    from spoiler_lock.engine.qa_engine import AntiSpoilerQAEngine
    from spoiler_lock.schemas import (
        AliasEntry, Entity, EpisodeFact, QARequest, RecapRequest, SpoilerPack, SpoilerTerm,
    )
    from spoiler_lock.store.hybrid_retriever import LocalSemanticEmbedder, OpenAICompatibleEmbedder
    from spoiler_lock.store.temporal_store import TemporalStore

    # 1. 新 Hub 概念簇扩展与 ASCII 词边界
    emb = LocalSemanticEmbedder()
    assert "concept_eighty_six" in emb._expand_concepts("齐亚德联邦的鲜血女王")
    assert "concept_code_geass" in emb._expand_concepts("黑色骑士团与ZERO")
    assert "concept_eighty_six" not in emb._expand_concepts("198600年的记录")

    # 2. 防止 localhost.evil.example 绕过无 api_key 检查，同时放行 127.0.0.1
    spoof = OpenAICompatibleEmbedder(api_base="https://localhost.evil.example/v1", api_key="", model="test")
    spoof.embed("测试文本")
    assert spoof.using_fallback is True

    called_local = False

    def _ok_client():
        def handler(_req: httpx.Request) -> httpx.Response:
            nonlocal called_local
            called_local = True
            return httpx.Response(200, json={"data": [{"index": 0, "embedding": [1.0, 0.0, 0.0]}]})

        return httpx.Client(transport=httpx.MockTransport(handler))

    local_emb = OpenAICompatibleEmbedder(
        api_base="http://127.0.0.1:11434/v1",
        api_key="",
        model="bge-m3",
        client_factory=_ok_client,
    )
    vec = local_emb.embed("测试本地模型")
    assert called_local is True
    assert local_emb.using_fallback is False
    assert abs(float(vec[0]) - 1.0) < 1e-6

    # 3. QA 实体识别词边界与 Recap 远端泄密回退净化
    store = TemporalStore(tmp_path / "hardening.db")
    pack = SpoilerPack(
        pack_id="boundary_recap_pack",
        title="边界测试番",
        total_episodes=4,
        entities=[
            Entity(
                id="det_l",
                name="神秘侦探",
                aliases=[AliasEntry(alias="L", revealed_at_ep=1)],
                profiles=[],
                revealed_at_ep=1,
            ),
            Entity(
                id="future_boss",
                name="未来真凶代号",
                revealed_at_ep=4,
            ),
        ],
        facts=[
            EpisodeFact(
                id="f1",
                revealed_at_ep=1,
                entity_ids=["det_l"],
                tags=["日常"],
                summary="第一集主角只是正常说了一声 hello world。",
            ),
        ],
        spoiler_lexicon=[
            SpoilerTerm(term="未来绝密结局", revealed_at_ep=4, category="plot"),
        ],
    )
    store.ingest_pack(pack)
    engine = AntiSpoilerQAEngine(
        store,
        Settings(llm_mode="openai", api_base="https://api.example.invalid/v1", api_key="sk-test", model="test"),
    )

    # 查询仅含 hello（子串含 L），不得命中单字母别名 L
    monkeypatch.setattr(engine.llm, "_call_openai_compatible", lambda *_a, **_kw: _async_str("截至第 1 集暂无异常。"))
    qa_resp = asyncio.run(engine.answer(QARequest(pack_id="boundary_recap_pack", episode=1, query="hello")))
    assert all(m.entity_id != "det_l" for m in qa_resp.masking_trace.mappings)

    # Recap 远端大模型泄密时回退到经审计的离线安全摘要
    monkeypatch.setattr(
        engine.llm,
        "_call_openai_compatible",
        lambda *_a, **_kw: _async_str("泄密回答：其实幕后黑手就是未来真凶代号，触发未来绝密结局。"),
    )
    recap_resp = asyncio.run(
        engine.recap(
            RecapRequest(
                pack_id="boundary_recap_pack",
                from_ep=1,
                to_ep=1,
                runtime_llm={"mode": "openai", "api_base": "https://api.example.invalid/v1", "api_key": "k", "model": "m"},
            )
        )
    )
    assert recap_resp.guardrail_report.passed is False
    assert "未来真凶代号" not in recap_resp.summary
    assert "未来绝密结局" not in recap_resp.summary
    assert "《边界测试番》第 1 集无剧透前情提要" in recap_resp.summary


async def _async_str(val: str) -> str:
    return val


def test_hybrid_retrieval_cross_hub_benchmark_gate(tmp_path: Path) -> None:
    """验证跨 15+ 热门番剧 42 题 Hybrid RRF 语义检索基准零坏用例且优于纯字面 BM25。"""
    from spoiler_lock.store.temporal_store import TemporalStore

    store = TemporalStore(tmp_path / "hybrid_hub.db")
    store.ingest_from_dir(PROJECT_ROOT / "data" / "packs")
    hub_dir = PROJECT_ROOT / "hub" / "packs"
    assert hub_dir.exists()
    store.ingest_from_dir(hub_dir)

    cases = json.loads((PROJECT_ROOT / "eval" / "hybrid_retrieval_cases.json").read_text(encoding="utf-8"))
    assert len(cases) >= 40
    packs = {c["pack_id"] for c in cases}
    assert len(packs) >= 15

    sparse_hits = hybrid_hits = 0
    sparse_rr = hybrid_rr = 0.0
    for hc in cases:
        # 确认每条 expected_fact_id 在对应 episode 时均已在库中解锁，无空引用或未来集错位
        unlocked = {f.id for f in store.get_facts_in_range(hc["pack_id"], 1, hc["episode"])}
        expected = set(hc["expected_fact_ids"])
        assert expected <= unlocked, f"{hc['id']} 预期事实未在 EP{hc['episode']} 解锁"

        sp_ids = [f.id for f in store.search_facts(hc["pack_id"], hc["episode"], hc["query"], top_k=3, mode="sparse_only")]
        hy_ids = [f.id for f in store.search_facts(hc["pack_id"], hc["episode"], hc["query"], top_k=3, mode="hybrid")]
        if expected & set(sp_ids):
            sparse_hits += 1
        if expected & set(hy_ids):
            hybrid_hits += 1
        for rank, fid in enumerate(sp_ids, start=1):
            if fid in expected:
                sparse_rr += 1.0 / rank
                break
        for rank, fid in enumerate(hy_ids, start=1):
            if fid in expected:
                hybrid_rr += 1.0 / rank
                break

    assert hybrid_hits / len(cases) >= 0.90
    assert hybrid_rr >= sparse_rr


def test_build_extension_zip_hardening_and_budget(tmp_path: Path, monkeypatch) -> None:
    """验证扩展打包脚本的确定性归档、符号链接/越界拒绝、体积硬预算与原子写入。"""
    import zipfile
    import pytest
    from scripts import build_extension_zip as bz

    src = tmp_path / "ext"
    (src / "sub").mkdir(parents=True)
    (src / "manifest.json").write_text('{"name":"demo"}', encoding="utf-8")
    (src / "sub" / "app.js").write_text("console.log('ok');", encoding="utf-8")
    (src / "sub" / "swap.tmp").write_text("junk", encoding="utf-8")
    (src / "~$draft.json").write_text("junk", encoding="utf-8")

    # 1. 输出到嵌套 tmp 目录不得抛错，且过滤临时文件、输出确定性字节流
    out1 = bz.build_zip(tmp_path / "nested" / "a.zip", ext_dir=src)
    out2 = bz.build_zip(tmp_path / "nested" / "b.zip", ext_dir=src)
    assert out1.read_bytes() == out2.read_bytes()
    info = bz.summarize_zip(out1)
    assert info["file_count"] == 2
    assert info["within_budget"] is True
    assert len(info["sha256"]) == 64
    with zipfile.ZipFile(out1) as zf:
        assert zf.namelist() == ["manifest.json", "sub/app.js"]

    # 2. 禁止自打包（输出位于源码目录内）
    with pytest.raises(ValueError, match="源码目录内部"):
        bz.build_zip(src / "self.zip", ext_dir=src)

    # 3. 超过预算必须报错退出且不留下损坏产物
    oversized_target = tmp_path / "too_big.zip"
    with pytest.raises(ValueError, match="体积超限"):
        bz.build_zip(oversized_target, ext_dir=src, max_bytes=16)
    assert not oversized_target.exists()
    assert not list(tmp_path.glob(".spoiler-lock-ext-*.zip"))

    # 4. 拒绝路径穿越与符号链接（无条件覆盖 Windows 非管理员环境）
    with pytest.raises(ValueError, match="非法相对路径"):
        bz._validate_rel_entry(src / "manifest.json", src.resolve(), Path("../manifest.json"))

    sym_path = src / "sub" / "link.js"
    sym_path.write_text("link", encoding="utf-8")
    orig_is_symlink = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda self: True if self == sym_path else orig_is_symlink(self))
    with pytest.raises(ValueError, match="符号链接"):
        bz.build_zip(tmp_path / "sym.zip", ext_dir=src)


def test_validate_packs_error_handling_and_duplicates(tmp_path: Path, capsys) -> None:
    """验证知识包校验脚本对坏 JSON、非对象 JSON、Schema 错误与重复 pack_id 的友好报错。"""
    import importlib.util

    spec = importlib.util.spec_from_file_location("validate_packs_test", PROJECT_ROOT / "scripts" / "validate_packs.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    assert mod.validate_all_packs([("tmp", empty_dir)]) == 1
    assert "未找到任何知识包" in capsys.readouterr().out

    pack_dir = tmp_path / "packs"
    pack_dir.mkdir()
    valid_pack = {
        "pack_id": "dup_demo",
        "title": "测试作品",
        "total_episodes": 2,
        "entities": [{"id": "e1", "name": "主角甲", "role_type": "character", "revealed_at_ep": 1}],
        "facts": [{"id": "f1", "revealed_at_ep": 1, "summary": "主角甲出场", "entity_ids": ["e1"]}],
        "spoiler_lexicon": [],
    }
    (pack_dir / "01_first.json").write_text(json.dumps(valid_pack, ensure_ascii=False), encoding="utf-8")
    (pack_dir / "02_second.json").write_text(json.dumps(valid_pack, ensure_ascii=False), encoding="utf-8")
    (pack_dir / "03_third.json").write_text(json.dumps(valid_pack, ensure_ascii=False), encoding="utf-8")
    (pack_dir / "04_bad_syntax.json").write_text("{broken", encoding="utf-8")
    (pack_dir / "05_not_object.json").write_text("[]", encoding="utf-8")
    (pack_dir / "06_bad_schema.json").write_text('{"pack_id": "bad"}', encoding="utf-8")

    assert mod.validate_all_packs([("tmp", pack_dir)]) == 1
    out = capsys.readouterr().out
    assert "JSON 解析失败" in out
    assert "顶层 JSON 必须是对象" in out
    assert "Schema 校验失败" in out
    assert "02_second.json 与 tmp/01_first.json 的 pack_id 重复" in out
    assert "03_third.json 与 tmp/01_first.json 的 pack_id 重复" in out
    assert "重复 pack_id=2" in out

    clean_dir = tmp_path / "clean"
    clean_dir.mkdir()
    (clean_dir / "ok.json").write_text(json.dumps(valid_pack, ensure_ascii=False), encoding="utf-8")
    assert mod.validate_all_packs([("tmp", clean_dir)]) == 0
    assert "全部 1 个知识包校验通过" in capsys.readouterr().out


def test_benchmark_summary_safe_json_and_metrics(tmp_path: Path) -> None:
    """验证基准汇总脚本的安全 JSON 读取、空采样保护、测试计数与安全指标汇总。"""
    import importlib.util
    import pytest

    spec = importlib.util.spec_from_file_location(
        "gen_bench_hardened", PROJECT_ROOT / "scripts" / "generate_benchmark_summary.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    with pytest.raises(ValueError, match="缺少必需"):
        mod._load_json(tmp_path / "missing.json")
    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{oops", encoding="utf-8")
    with pytest.raises(ValueError, match="无法读取或解析"):
        mod._load_json(bad_json)
    list_json = tmp_path / "list.json"
    list_json.write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="顶层类型不合法"):
        mod._load_json(list_json, expected_type=dict)

    assert mod._benchmark_python_int8([]) == {"python_samples": 0}
    assert mod._benchmark_browser_int8([]) == {"browser_int8_samples": 0}

    sample_tests = tmp_path / "tests"
    sample_tests.mkdir()
    (sample_tests / "test_demo.py").write_text(
        "def test_a(): pass\nasync def test_b(): pass\nclass TestGroup:\n    def test_c(self): pass\n# def test_ignored(): pass\n",
        encoding="utf-8",
    )
    assert mod._count_tests(sample_tests) == {"test_files": 1, "test_count": 3}

    quick = mod.build_summary(include_perf=False)
    assert quick["safety_metrics"]["builtin_pack_count"] == 4
    assert quick["safety_metrics"]["hub_pack_count"] == 36
    assert quick["test_count"] >= 200
    assert quick["test_files"] >= 10
    assert "evaluations" not in quick
    report = mod.render_markdown_report(quick)
    assert "自动化测试规模" in report


def test_anime_builders_input_validation_and_determinism() -> None:
    """验证 build_anime_genres / build_anime_index 的异常输入防护与确定性输出。"""
    import pytest
    from scripts import build_anime_genres as bg
    from scripts import build_anime_index as bi

    with pytest.raises(ValueError, match="SPARQL"):
        bg.build(b"{invalid", {"items": [[1]], "sha256": "abc"})
    with pytest.raises(ValueError, match="results.bindings"):
        bg.build(b"{}", {"items": [[1]], "sha256": "abc"})
    with pytest.raises(ValueError, match="Unexpected Wikidata entity"):
        bg.entity({"type": "uri", "value": None})
    with pytest.raises(ValueError, match="列表"):
        bg.supplement({"items": [[1, ["A"]]]}, {"items": []}, {})
    with pytest.raises(ValueError, match="来源地址无效"):
        bg.supplement(
            {"items": [[1, ["A"]]]},
            {"items": []},
            [{"id": 1, "title": "A", "genres": ["校园"], "basis": "设定", "source": "https://example.org/\x00bad"}],
        )

    assert bi.clean(None) == ""
    assert bi.moment(None) == ""
    with pytest.raises(ValueError, match="非法时间戳"):
        bi.moment("not-a-date")
    with pytest.raises(ValueError, match="items 列表"):
        bi.build(b"{}")

    sample_index = {
        "items": [
            {"type": "tv", "title": "Demo", "titleTranslate": None,
             "sites": [None, {"site": "bangumi", "id": "42"}], "begin": None},
            {"type": "tv", "title": "Demo Alt", "titleTranslate": {"zh-Hans": ["示例"]},
             "sites": [{"site": "bangumi", "id": "42"}, {"site": "bilibili", "id": "900"}],
             "begin": "2026-04-01T00:00:00Z"},
        ]
    }
    res = bi.build(json.dumps(sample_index).encode("utf-8"))
    assert res["items"] == [[42, ["Demo", "示例", "Demo Alt"], "2026-04-01", 900, "", "", "00:00"]]



