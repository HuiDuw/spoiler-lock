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
