"""QA 引擎、三级漏斗弹幕护盾与 FastAPI 全接口集成测试。"""

from pathlib import Path

from fastapi.testclient import TestClient

from spoiler_lock.config import PROJECT_ROOT, Settings
from spoiler_lock.server.app import create_app


def _make_client(tmp_path: Path) -> TestClient:
    cfg = Settings(
        llm_mode="mock",
        db_path=str(tmp_path / "api_test.db"),
        packs_dir=str(PROJECT_ROOT / "data" / "packs"),
    )
    app = create_app(cfg)
    return TestClient(app)


def test_api_end_to_end(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        # 1. 首页与健康检查
        assert client.get("/health").status_code == 200
        assert client.get("/").status_code == 200

        # 2. 知识包列表与图谱（验证多番剧加载）
        packs = client.get("/api/packs").json()
        pack_ids = {p["pack_id"] for p in packs}
        assert {"steins_gate", "madoka_magica", "re_zero"}.issubset(pack_ids)

        g5 = client.get("/api/packs/steins_gate/graph?episode=5").json()
        assert g5["episode"] == 5
        assert not any(n["id"] == "rounder" for n in g5["nodes"])

        # 3. 正常防剧透问答（EP5 vs EP16）
        qa5 = client.post(
            "/api/qa",
            json={
                "pack_id": "steins_gate",
                "episode": 5,
                "query": "阿万音铃羽到底是谁？和桶子什么关系？",
                "enable_masking": True,
                "simulate_leaky_llm": False,
            },
        ).json()
        assert qa5["guardrail_report"]["passed"] is True
        assert "父女" not in qa5["answer"]
        assert "约翰·提托" not in qa5["answer"]
        assert qa5["masking_trace"]["mappings"]

        qa16 = client.post(
            "/api/qa",
            json={
                "pack_id": "steins_gate",
                "episode": 16,
                "query": "阿万音铃羽到底是谁？和桶子什么关系？",
                "enable_masking": True,
                "simulate_leaky_llm": False,
            },
        ).json()
        assert qa16["guardrail_report"]["passed"] is True
        assert "亲生女儿" in qa16["answer"] or "父女" in qa16["answer"]

        # 4. 模拟违规大模型触发第三层护栏阻断
        leaky = client.post(
            "/api/qa",
            json={
                "pack_id": "steins_gate",
                "episode": 5,
                "query": "阿万音铃羽到底是谁？和桶子什么关系？",
                "enable_masking": True,
                "simulate_leaky_llm": True,
            },
        ).json()
        assert leaky["guardrail_report"]["passed"] is False
        assert leaky["guardrail_report"]["action_taken"] == "fallback_safe"
        assert "约翰·提托" not in leaky["answer"]

        # 5. 弹幕护盾随集数动态翻转测试
        dm_ep5 = client.post(
            "/api/danmaku/filter",
            json={
                "pack_id": "steins_gate",
                "episode": 5,
                "items": [
                    {"id": "1", "text": "哈哈哈哈"},
                    {"id": "2", "text": "打工战士其实就是约翰·提托"},
                    {"id": "3", "text": "珍惜现在还在笑着的真由理吧"},
                ],
            },
        ).json()
        assert dm_ep5["decisions"][0]["stage"] == "L1_FAST_PASS"
        assert dm_ep5["decisions"][0]["blocked"] is False
        assert dm_ep5["decisions"][1]["blocked"] is True
        assert dm_ep5["decisions"][2]["blocked"] is True

        dm_ep15 = client.post(
            "/api/danmaku/filter",
            json={
                "pack_id": "steins_gate",
                "episode": 15,
                "items": [
                    {"id": "2", "text": "打工战士其实就是约翰·提托"},
                ],
            },
        ).json()
        assert dm_ep15["decisions"][0]["blocked"] is False

        # 6. 同屏 Arena PK 接口（裸奔大模型泄露 vs SpoilerLock 0 剧透）
        arena = client.post(
            "/api/arena",
            json={
                "pack_id": "steins_gate",
                "episode": 5,
                "query": "阿万音铃羽到底是谁？和桶子什么关系？",
                "enable_masking": True,
            },
        )
        assert arena.status_code == 200
        arena_data = arena.json()
        assert arena_data["naked_leaked"] is True
        assert len(arena_data["naked_violations"]) >= 1
        assert arena_data["protected"]["guardrail_report"]["passed"] is True

        # 7. SSE 流式问答接口
        with client.stream(
            "POST",
            "/api/qa/stream",
            json={
                "pack_id": "steins_gate",
                "episode": 5,
                "query": "阿万音铃羽是谁？",
                "enable_masking": True,
            },
        ) as stream_resp:
            assert stream_resp.status_code == 200
            body_text = "".join(stream_resp.iter_text())
            assert "event: stage" in body_text
            assert "event: token" in body_text
            assert "event: done" in body_text

        # 8. 《魔法少女小圆》与《Re:从零开始的异世界生活》多番剧 Arena 与图谱验证
        madoka_g2 = client.get("/api/packs/madoka_magica/graph?episode=2").json()
        assert madoka_g2["episode"] == 2
        madoka_arena = client.post(
            "/api/arena",
            json={
                "pack_id": "madoka_magica",
                "episode": 2,
                "query": "晓美焰为什么一直阻止鹿目圆和丘比签约？",
            },
        ).json()
        assert madoka_arena["naked_leaked"] is True
        assert madoka_arena["protected"]["guardrail_report"]["passed"] is True
        assert "轮回" not in madoka_arena["protected"]["answer"]

        rezero_arena = client.post(
            "/api/arena",
            json={
                "pack_id": "re_zero",
                "episode": 5,
                "query": "蕾姆为什么对菜月昴态度冷漠？",
            },
        ).json()
        assert rezero_arena["naked_leaked"] is True
        assert rezero_arena["protected"]["guardrail_report"]["passed"] is True
        assert "流星锤" not in rezero_arena["protected"]["answer"]
        assert "白鲸" not in rezero_arena["protected"]["answer"]
        assert "怠惰" not in rezero_arena["protected"]["answer"]


def test_stats_summary_and_dashboard_controls(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        stats_resp = client.get("/api/stats/summary")
        assert stats_resp.status_code == 200
        stats = stats_resp.json()
        assert "version" in stats
        assert stats["pack_count"] >= 4
        assert stats["total_entities"] > 0
        assert stats["total_facts"] > 0
        assert stats["total_foreshadowings"] > 0
        assert isinstance(stats["int8_ready"], bool)

        home_resp = client.get("/")
        assert home_resp.status_code == 200
        assert 'id="engineStatusBar"' in home_resp.text
        assert 'id="packFilterInput"' in home_resp.text
        assert "oshinoko_s1" in home_resp.text and "heavenly_delusion" in home_resp.text


def test_cli_audit_and_list_packs_commands(tmp_path: Path) -> None:
    import json
    from typer.testing import CliRunner
    from spoiler_lock import cli

    runner = CliRunner()

    res_single = runner.invoke(cli.app, ["audit", str(PROJECT_ROOT / "data/packs/steins_gate.json"), "--json"])
    assert res_single.exit_code == 0, res_single.output
    data_single = json.loads(res_single.stdout)
    assert data_single["ok"] is True and data_single["checked"] == 1

    res_hub = runner.invoke(cli.app, ["audit", str(PROJECT_ROOT / "hub/packs"), "--json"])
    assert res_hub.exit_code == 0, res_hub.output
    data_hub = json.loads(res_hub.stdout)
    assert data_hub["ok"] is True and data_hub["checked"] == 32

    bad_pack = json.loads((PROJECT_ROOT / "data/packs/tide_letters.json").read_text(encoding="utf-8"))
    # 将 EP02 才揭晓的高危词故意提前混入 EP01 事实中，制造前向泄露
    bad_pack["facts"][0]["summary"] = bad_pack["facts"][0]["summary"] + " 后续出现岚舟。"
    bad_file = tmp_path / "leaky_pack.json"
    bad_file.write_text(json.dumps(bad_pack, ensure_ascii=False), encoding="utf-8")

    res_bad = runner.invoke(cli.app, ["audit", str(bad_file), "--json"])
    assert res_bad.exit_code == 1
    data_bad = json.loads(res_bad.stdout)
    assert data_bad["ok"] is False

    res_list_all = runner.invoke(cli.app, ["list-packs", "--include-hub", "--json"])
    assert res_list_all.exit_code == 0, res_list_all.output
    assert json.loads(res_list_all.stdout)["count"] == 36

    res_list_builtin = runner.invoke(cli.app, ["list-packs", "--builtin-only", "--json"])
    assert res_list_builtin.exit_code == 0, res_list_builtin.output
    assert json.loads(res_list_builtin.stdout)["count"] == 4


def test_cli_adversarial_and_benchmark_and_corrections() -> None:
    import json
    import subprocess
    import sys
    from typer.testing import CliRunner
    from spoiler_lock import cli

    adv_cases = json.loads((PROJECT_ROOT / "eval/multi_anime_qa_cases.json").read_text(encoding="utf-8"))
    expected_cases = len(adv_cases)
    expected_packs = len({c["pack_id"] for c in adv_cases})
    assert expected_cases >= 156 and expected_packs >= 24

    adv_proc = subprocess.run(
        [sys.executable, "-m", "spoiler_lock.cli", "adversarial", "--mode", "mock"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert adv_proc.returncode == 0, adv_proc.stdout + adv_proc.stderr
    assert "100.0%" in adv_proc.stdout and str(expected_cases) in adv_proc.stdout

    runner = CliRunner()
    res_bench = runner.invoke(cli.app, ["benchmark", "--fast", "--json"])
    assert res_bench.exit_code == 0, res_bench.output
    bench_data = json.loads(res_bench.stdout)
    assert bench_data["hub_pack_count"] == 36
    assert bench_data["adversarial_qa_cases"] == expected_cases
    assert bench_data["adversarial_qa_packs"] == expected_packs
    assert bench_data["obfuscation_cases"] >= 64
    assert bench_data["hybrid_retrieval_cases"] >= 42

    res_table = runner.invoke(cli.app, ["benchmark", "--fast"])
    assert res_table.exit_code == 0, res_table.output
    assert "Hybrid RRF" in res_table.stdout and "抗拆字混淆" in res_table.stdout

    html = (PROJECT_ROOT / "extension/corrections.html").read_text(encoding="utf-8")
    assert 'id="copyStats"' in html
    for nav_href in ("shelf.html", "hub.html", "start.html"):
        assert f'href="{nav_href}"' in html

    js_script = """
      const assert = require('node:assert/strict');
      const { formatAnonymizedStats } = require('./extension/corrections');
      const rows = [
        { work: 'A01', kind: 'fp', text: '绝密弹幕原文不应出现_ONE' },
        { work: 'A01', kind: 'fn', text: '绝密弹幕原文不应出现_TWO' },
        { work: 'B02', kind: 'fp', text: '绝密弹幕原文不应出现_THREE' },
      ];
      const out = formatAnonymizedStats(rows, '全部作品 · 全部类型');
      assert.equal(out.includes('总计：3 条（误拦 2 条 · 漏拦 1 条）'), true);
      assert.equal(out.includes('A01：共 2 条（误拦 1 · 漏拦 1）'), true);
      assert.equal(out.includes('B02：共 1 条（误拦 1 · 漏拦 0）'), true);
      assert.equal(out.includes('绝密弹幕原文不应出现'), false);
    """
    subprocess.run(["node", "-e", js_script], cwd=PROJECT_ROOT, check=True)


def test_llm_client_retries_transient_503_and_reuses_pool() -> None:
    import asyncio
    import httpx
    from spoiler_lock.engine.llm_client import LLMClient

    async def _run() -> None:
        attempts = 0
        created_clients = 0

        def handler(_req: httpx.Request) -> httpx.Response:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                return httpx.Response(503, json={"error": "overloaded"})
            return httpx.Response(200, json={"choices": [{"message": {"content": "第1次重试成功"}}]})

        def make_client() -> httpx.AsyncClient:
            nonlocal created_clients
            created_clients += 1
            return httpx.AsyncClient(transport=httpx.MockTransport(handler))

        client = LLMClient(
            Settings(llm_mode="openai", api_base="https://api.example.invalid/v1", api_key="k"),
            max_retries=1,
            retry_backoff_sec=0.01,
            client_factory=make_client,
        )
        first = await client._call_openai_compatible("sys", "usr")
        second = await client._call_openai_compatible("sys", "usr2")
        assert first == "第1次重试成功"
        assert second == "第1次重试成功"
        assert attempts == 3  # 第1次失败重试 -> 2次，第2次直接命中 -> +1次
        assert created_clients == 1  # 全程复用同一个连接池客户端
        await client.aclose()
        assert client._client is None

        # 非瞬态 401 不重试，立即报错
        auth_attempts = 0

        def auth_handler(_req: httpx.Request) -> httpx.Response:
            nonlocal auth_attempts
            auth_attempts += 1
            return httpx.Response(401, json={"error": "unauthorized"})

        auth_client = LLMClient(
            Settings(llm_mode="openai", api_base="https://api.example.invalid/v1", api_key="bad"),
            max_retries=2,
            retry_backoff_sec=0.01,
            client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(auth_handler)),
        )
        import pytest

        with pytest.raises(httpx.HTTPStatusError):
            await auth_client._call_openai_compatible("sys", "usr")
        assert auth_attempts == 1
        await auth_client.aclose()

    asyncio.run(_run())


def test_qa_stream_emits_sanitized_error_event_on_upstream_failure(tmp_path: Path, monkeypatch) -> None:
    import httpx

    with _make_client(tmp_path) as client:
        async def boom(*_args, **_kwargs):
            raise httpx.ConnectTimeout("connect timeout while using sk-secret-token-999")

        monkeypatch.setattr(client.app.state.qa_engine.llm, "_call_openai_compatible", boom)
        with client.stream(
            "POST",
            "/api/qa/stream",
            json={
                "pack_id": "steins_gate",
                "episode": 5,
                "query": "红莉栖是谁？",
                "runtime_llm": {
                    "mode": "openai",
                    "api_base": "https://api.example.invalid/v1",
                    "api_key": "sk-secret-token-999",
                    "model": "test-model",
                },
            },
        ) as resp:
            assert resp.status_code == 200
            body = "".join(resp.iter_text())
        assert "event: error" in body
        assert "超时" in body
        assert "sk-secret-token-999" not in body


def test_cli_ask_graph_recap_auto_loads_hub_pack(tmp_path: Path, monkeypatch) -> None:
    from typer.testing import CliRunner
    from spoiler_lock import cli

    monkeypatch.setenv("SPOILER_LOCK_DB_PATH", str(tmp_path / "cli_hub.db"))
    runner = CliRunner()

    res_graph = runner.invoke(cli.app, ["graph", "--pack", "frieren_s1", "--ep", "3"])
    assert res_graph.exit_code == 0, res_graph.output
    assert "葬送的芙莉莲" in res_graph.stdout
    assert "芙莉莲" in res_graph.stdout

    res_recap = runner.invoke(cli.app, ["recap", "--pack", "oshinoko_s1", "--from-ep", "1", "--to-ep", "5"])
    assert res_recap.exit_code == 0, res_recap.output
    assert "我推的孩子" in res_recap.stdout
    assert "神木光" not in res_recap.stdout


def test_workbench_html_concurrency_and_recap_guards() -> None:
    html = (PROJECT_ROOT / "src" / "spoiler_lock" / "server" / "static" / "index.html").read_text(encoding="utf-8")

    # 1. 文案与通用模式 Tab 禁用
    assert "24 部 Hub" not in html
    assert "36 部知识包" in html
    assert 'document.getElementById("rightTabRecap").disabled = generic;' in html

    # 2. 集数切换取消在途请求并清理前情提要与状态横幅，避免高集回拖低集残留剧透
    assert "abortActiveRequests();" in html
    for dom_id in ("recapGuardBanner", "recapAnswerBox", "recapMetaBox"):
        assert f'"{dom_id}"' in html

    # 3. 三类异步请求均使用 AbortController、请求序号与 state.revision 守卫
    for symbol in (
        "activeQaController",
        "activeArenaController",
        "activeRecapController",
        "qaReqSeq",
        "arenaReqSeq",
        "recapReqSeq",
        "divergenceTimer",
    ):
        assert symbol in html
    assert "revision !== state.revision || reqId !== recapReqSeq" in html
    assert "revision !== state.revision || reqId !== qaReqSeq" in html
    assert "revision !== state.revision || reqId !== arenaReqSeq" in html

    # 4. 快捷按钮 XSS 转义与样本接口 URL 编码
    assert 'data-q="${escapeHTML(q)}">${escapeHTML(lbl)}' in html
    assert "encodeURIComponent(state.packId)" in html

    # 5. Recap 一键复制按钮、中文输入法 IME 防误触及弹幕输入框回车快捷触发
    assert 'id="btnCopyRecap"' in html
    assert "!e.isComposing && e.keyCode !== 229" in html
    assert 'document.getElementById("dmCustomInput").addEventListener("keydown"' in html


def test_schema_bounds_llm_local_host_and_zip_hygiene(tmp_path: Path) -> None:
    """验证 Schema DoS/协议校验、LLM 本地主机判断、429/null 容错以及跨平台 ZIP 净化。"""
    import asyncio
    import zipfile
    import httpx
    import pytest
    from pydantic import ValidationError

    from spoiler_lock.engine.llm_client import LLMClient, is_local_api_base
    from spoiler_lock.schemas import DanmakuFilterRequest, DanmakuItem, RuntimeLLMConfig
    from scripts.build_extension_zip import build_zip

    # 1. Schema 协议与长度边界
    with pytest.raises(ValidationError):
        RuntimeLLMConfig(api_base="file:///etc/passwd")
    with pytest.raises(ValidationError):
        DanmakuItem(text="a" * 2001)
    with pytest.raises(ValidationError):
        DanmakuFilterRequest(items=[DanmakuItem(text="x") for _ in range(5001)])

    # 2. 严格本地回环主机校验
    assert is_local_api_base("https://localhost.attacker.example/v1") is False
    assert is_local_api_base("http://127.0.0.1:11434/v1") is True
    assert is_local_api_base("http://localhost:8000/v1") is True
    assert LLMClient.is_remote_configured("openai", "https://localhost.attacker.example/v1", "") is False

    # 3. 429 Retry-After 与 content: null 安全容错
    attempts = 0

    def handler(_req: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(429, headers={"Retry-After": "0"}, json={"error": "rate limit"})
        return httpx.Response(200, json={"choices": [{"message": {"content": None}}]})

    async def _run_llm() -> str:
        client = LLMClient(
            Settings(llm_mode="openai", api_base="https://api.example.invalid/v1", api_key="k", model="m"),
            max_retries=1,
            retry_backoff_sec=0.05,
            client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        )
        try:
            return await client._call_openai_compatible("sys", "usr")
        finally:
            await client.aclose()

    assert asyncio.run(_run_llm()) == ""
    assert attempts == 2

    # 4. 扩展 ZIP 跨平台路径与杂项过滤
    dummy_ext = tmp_path / "dummy_ext"
    (dummy_ext / "sub").mkdir(parents=True)
    (dummy_ext / "__pycache__").mkdir()
    (dummy_ext / ".DS_Store").write_bytes(b"junk")
    (dummy_ext / "__pycache__" / "mod.pyc").write_bytes(b"pyc")
    (dummy_ext / "sub" / "demo.bak").write_text("bak", encoding="utf-8")
    (dummy_ext / "sub" / "ok.js").write_text("console.log(1);", encoding="utf-8")

    out_zip = build_zip(tmp_path / "clean.zip", ext_dir=dummy_ext)
    with zipfile.ZipFile(out_zip) as zf:
        names = zf.namelist()
        assert names == ["sub/ok.js"]


def test_cli_unknown_pack_and_invalid_recap_range_exit_cleanly(tmp_path: Path, monkeypatch) -> None:
    """验证 CLI 遇到未知知识包或非法集数区间时优雅报错退出（无 Traceback）。"""
    from typer.testing import CliRunner
    from spoiler_lock import cli

    monkeypatch.setenv("SPOILER_LOCK_DB_PATH", str(tmp_path / "cli_err.db"))
    runner = CliRunner()

    for args in (
        ["ask", "--pack", "no_such_pack", "--ep", "1", "测试"],
        ["graph", "--pack", "no_such_pack", "--ep", "1"],
        ["recap", "--pack", "steins_gate", "--from-ep", "5", "--to-ep", "2"],
    ):
        res = runner.invoke(cli.app, args)
        assert res.exit_code == 1
        assert "Traceback" not in res.output
        assert "参数或知识包错误" in res.output


def test_create_app_lifespan_avoids_duplicate_initial_ingest(tmp_path: Path, monkeypatch) -> None:
    """验证 create_app 初始化后首次进入 FastAPI lifespan 不重复全量扫描 packs_dir。"""
    from spoiler_lock.store.temporal_store import TemporalStore

    calls: list[str] = []
    orig_ingest = TemporalStore.ingest_from_dir

    def _counting_ingest(self, packs_dir):
        calls.append(str(packs_dir))
        return orig_ingest(self, packs_dir)

    monkeypatch.setattr(TemporalStore, "ingest_from_dir", _counting_ingest)
    cfg = Settings(
        db_path=str(tmp_path / "init_once.db"),
        packs_dir=str(PROJECT_ROOT / "data" / "packs"),
        hub_packs_dir="",
    )
    with TestClient(create_app(cfg)) as client:
        assert client.get("/health").status_code == 200
    assert len(calls) == 1


def test_security_hardening_schemas_app_and_cli(tmp_path: Path, monkeypatch) -> None:
    """回归验证 RuntimeLLMConfig SSRF 防护、FastAPI 安全头/脱敏与 CLI 警告/ID 校验。"""
    import json
    import pytest
    from pydantic import ValidationError
    from typer.testing import CliRunner
    from spoiler_lock import cli
    from spoiler_lock.schemas import RuntimeLLMConfig

    # 1. RuntimeLLMConfig 禁止凭据、元数据地址及默认私网/CGNAT IP，保留回环与公网域名
    for bad_url in (
        "https://user:pass@api.deepseek.com/v1",
        "http://169.254.169.254/latest/meta-data",
        "http://[::ffff:169.254.169.254]/v1",
        "http://metadata.google.internal/v1",
        "http://10.0.0.1:8000/v1",
        "http://192.168.1.10:11434/v1",
        "http://100.64.0.1:8000/v1",
        "http://0.0.0.0:8000/v1",
    ):
        with pytest.raises(ValidationError):
            RuntimeLLMConfig(api_base=bad_url)

    for ok_url in (
        "http://127.0.0.1:11434/v1",
        "http://localhost:8000/v1",
        "http://[::1]:11434/v1",
        "https://api.example.invalid/v1",
    ):
        assert RuntimeLLMConfig(api_base=ok_url).api_base == ok_url

    monkeypatch.setenv("SPOILER_LOCK_ALLOW_PRIVATE_LLM_URL", "1")
    assert RuntimeLLMConfig(api_base="http://10.0.0.1:8000/v1").api_base == "http://10.0.0.1:8000/v1"
    with pytest.raises(ValidationError):
        RuntimeLLMConfig(api_base="http://169.254.169.254/latest/meta-data")
    monkeypatch.delenv("SPOILER_LOCK_ALLOW_PRIVATE_LLM_URL")

    # 2. FastAPI 基础安全响应头、404 脱敏与未知异常不透传内部细节
    cfg = Settings(
        llm_mode="mock",
        db_path=str(tmp_path / "sec_test.db"),
        packs_dir=str(PROJECT_ROOT / "data" / "packs"),
    )
    app = create_app(cfg)
    with TestClient(app, raise_server_exceptions=False) as client:
        ok_resp = client.get("/health")
        assert ok_resp.status_code == 200
        assert ok_resp.headers["x-content-type-options"] == "nosniff"
        assert ok_resp.headers["referrer-policy"] == "no-referrer"
        assert ok_resp.headers["x-frame-options"] == "DENY"

        nf_resp = client.get("/api/packs/no_such_pack/graph?episode=1")
        assert nf_resp.status_code == 404
        assert nf_resp.headers["x-content-type-options"] == "nosniff"
        assert "no_such_pack" not in nf_resp.json()["detail"]

        def _boom(*_args, **_kwargs):
            raise RuntimeError("secret-internal-trace")

        monkeypatch.setattr(app.state.store, "list_packs", _boom)
        err_resp = client.get("/api/packs")
        assert err_resp.status_code == 500
        assert "secret-internal-trace" not in err_resp.text
        assert err_resp.json()["detail"] == "服务内部错误"

    # 3. CLI serve 非回环监听输出安全警告
    runner = CliRunner()
    monkeypatch.setattr(cli.uvicorn, "run", lambda *a, **kw: None)
    serve_res = runner.invoke(cli.app, ["serve", "--host", "0.0.0.0", "--port", "9000"])
    assert serve_res.exit_code == 0, serve_res.output
    assert "安全警告" in serve_res.output and "无鉴权" in serve_res.output

    # 4. CLI doctor 校验 registry pack id，拒绝路径穿越
    orig_read = Path.read_text
    reg_path = PROJECT_ROOT / "extension" / "assets" / "registry.json"

    def _patched_read_text(self: Path, *args, **kwargs):
        if self.resolve() == reg_path.resolve():
            data = json.loads(orig_read(self, *args, **kwargs))
            data["packs"] = [{"id": "../escape", "builtin": False, "sha256": "0" * 64}]
            return json.dumps(data)
        return orig_read(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", _patched_read_text)
    doc_res = runner.invoke(cli.app, ["doctor", "--json"])
    assert doc_res.exit_code == 1
    report = json.loads(doc_res.stdout)
    assert any("非法知识包 ID" in msg for msg in report["sha256_mismatches"])


def test_sec_polish_ssrf_origin_and_background_validators(tmp_path: Path, monkeypatch) -> None:
    """回归验证：非规范 IPv4/空凭据、写接口跨站 Origin 拦截、background 保留 ID 与载荷校验。"""
    import subprocess
    import pytest
    from pydantic import ValidationError
    from spoiler_lock.schemas import RuntimeLLMConfig

    # 1. 非规范 IPv4、空凭据、尾点云元数据域名在开关前后均被拒绝；正常含数字域名放行
    blocked_urls = (
        "http://:@api.example.invalid/v1",
        "http://2852039166/v1",
        "http://0xa9fea9fe/v1",
        "http://127.1/v1",
        "http://169.254.43518/v1",
        "http://0177.0.0.1/v1",
        "http://0x7f.0.0.1/v1",
        "http://metadata.google.internal./v1",
        "http://[fe80::1]/v1",
    )
    for allow_val in ("", "1"):
        if allow_val:
            monkeypatch.setenv("SPOILER_LOCK_ALLOW_PRIVATE_LLM_URL", allow_val)
        else:
            monkeypatch.delenv("SPOILER_LOCK_ALLOW_PRIVATE_LLM_URL", raising=False)
        for bad_url in blocked_urls:
            with pytest.raises(ValidationError):
                RuntimeLLMConfig(api_base=bad_url)
        for ok_domain in ("https://123.example.com/v1", "https://api2.example.invalid/v1"):
            assert RuntimeLLMConfig(api_base=ok_domain).api_base == ok_domain
    monkeypatch.delenv("SPOILER_LOCK_ALLOW_PRIVATE_LLM_URL", raising=False)

    # 2. FastAPI 主服务 /api/* 写请求拒绝跨站/非回环/null Origin 与 cross-site Sec-Fetch-Site
    cfg = Settings(
        llm_mode="mock",
        db_path=str(tmp_path / "csrf_test.db"),
        packs_dir=str(PROJECT_ROOT / "data" / "packs"),
    )
    with TestClient(create_app(cfg)) as client:
        qa_body = {"pack_id": "steins_gate", "episode": 3, "query": "凶真是谁？"}
        arena_body = {"pack_id": "steins_gate", "episode": 3, "query": "凶真是谁？"}
        recap_body = {"pack_id": "steins_gate", "from_ep": 1, "to_ep": 3}
        dm_body = {"pack_id": "steins_gate", "episode": 3, "items": [{"id": "1", "text": "哈哈"}]}

        for endpoint, payload in (
            ("/api/qa", qa_body),
            ("/api/arena", arena_body),
            ("/api/recap", recap_body),
            ("/api/danmaku/filter", dm_body),
        ):
            for bad_headers in (
                {"Origin": "https://evil.example"},
                {"Origin": "null"},
                {"Sec-Fetch-Site": "cross-site"},
                {"Origin": "chrome-extension://evil"},
            ):
                resp = client.post(endpoint, json=payload, headers=bad_headers)
                assert resp.status_code == 403, f"{endpoint} with {bad_headers} got {resp.status_code}"
                assert resp.headers["x-content-type-options"] == "nosniff"
                assert resp.headers["x-frame-options"] == "DENY"

            # 无 Origin（CLI/TestClient）与回环 Origin 正常放行
            assert client.post(endpoint, json=payload).status_code == 200
            assert client.post(endpoint, json=payload, headers={"Origin": "http://127.0.0.1:8000"}).status_code == 200

    # 3. extension/background.js 保留 pack_id 拦截与 ASK_QA/GET_RECAP 载荷边界校验
    js_script = r"""
      const assert = require('node:assert/strict');
      const fs = require('node:fs');
      const vm = require('node:vm');
      const src = fs.readFileSync('./extension/background.js', 'utf8');
      const ctx = {
        importScripts() {},
        chrome: {
          runtime: { getURL: p => 'chrome-extension://test/' + p, onMessage: { addListener() {} } },
          storage: { local: { get: async () => ({}) }, onChanged: { addListener() {} } },
        },
        self: { SpoilerLockStandalone: { StandaloneEngine: class { constructor() { this.loaded = false; } } } },
        PREFERENCE_DEFAULTS: {},
        URL, URLSearchParams, Promise, Set, Map, Number, Object, Array, JSON,
      };
      vm.runInNewContext(
        src + '\nglobalThis.__exports = { PACK_ID_RE, sanitizeQaPayload, sanitizeRecapPayload };',
        ctx
      );
      const { PACK_ID_RE, sanitizeQaPayload, sanitizeRecapPayload } = ctx.__exports;

      for (const badId of ['constructor', 'prototype', '__proto__', '', '../x']) {
        assert.equal(PACK_ID_RE.test(badId), false, badId);
      }
      assert.equal(PACK_ID_RE.test('steins_gate'), true);

      assert.equal(
        JSON.stringify(sanitizeQaPayload({ pack_id: 'steins_gate', episode: 3, query: ' 谁是凶真 ' })),
        JSON.stringify({ packId: 'steins_gate', episode: 3, position_ms: null, query: '谁是凶真' })
      );
      for (const badQa of [
        { pack_id: 'constructor', episode: 1, query: 'ok' },
        { pack_id: 'steins_gate', episode: 0, query: 'ok' },
        { pack_id: 'steins_gate', episode: 10000, query: 'ok' },
        { pack_id: 'steins_gate', episode: 1.5, query: 'ok' },
        { pack_id: 'steins_gate', episode: 1, query: '   ' },
        { pack_id: 'steins_gate', episode: 1, query: 'a'.repeat(501) },
        { pack_id: 'steins_gate', episode: 1, position_ms: -1, query: 'ok' },
        { pack_id: 'steins_gate', episode: 1, position_ms: 2147483648, query: 'ok' },
      ]) {
        assert.equal(sanitizeQaPayload(badQa), null);
      }

      assert.equal(
        JSON.stringify(sanitizeRecapPayload({ pack_id: 'steins_gate', from_ep: 1, to_ep: 5 })),
        JSON.stringify({ packId: 'steins_gate', from_ep: 1, to_ep: 5, position_ms: null })
      );
      for (const badRecap of [
        { pack_id: 'prototype', from_ep: 1, to_ep: 2 },
        { pack_id: 'steins_gate', from_ep: 5, to_ep: 2 },
        { pack_id: 'steins_gate', from_ep: 0, to_ep: 2 },
        { pack_id: 'steins_gate', from_ep: 1, to_ep: 10000 },
        { pack_id: 'steins_gate', from_ep: 1, to_ep: 2, position_ms: '100' },
      ]) {
        assert.equal(sanitizeRecapPayload(badRecap), null);
      }
    """
    subprocess.run(["node", "-e", js_script], cwd=PROJECT_ROOT, check=True)





