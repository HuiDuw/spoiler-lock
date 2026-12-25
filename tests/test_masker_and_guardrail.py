"""实体盲化器与第三层护栏单元测试。"""

from pathlib import Path

from spoiler_lock.config import PROJECT_ROOT
from spoiler_lock.engine.guardrail import SpoilerGuardrail
from spoiler_lock.engine.masker import EntityMasker
from spoiler_lock.store.temporal_store import TemporalStore


def test_entity_masker_longest_match_and_roundtrip(tmp_path: Path) -> None:
    store = TemporalStore(tmp_path / "mask.db")
    store.ingest_from_dir(PROJECT_ROOT / "data" / "packs")
    nodes = store.get_revealed_entities("steins_gate", 5)

    masker = EntityMasker(nodes=nodes, show_titles=store.get_pack_titles("steins_gate"))
    raw_text = "《命运石之门》第5集中，牧濑红莉栖和红莉栖（助手）以及打工战士阿万音铃羽发生了冲突。"
    masked = masker.mask(raw_text)

    assert "命运石之门" not in masked
    assert "牧濑红莉栖" not in masked
    assert "阿万音铃羽" not in masked
    assert "打工战士" not in masked

    restored = masker.unmask(masked)
    assert "牧濑红莉栖" in restored
    assert "阿万音铃羽" in restored


def test_guardrail_blocks_future_terms_and_leak_phrases(tmp_path: Path) -> None:
    store = TemporalStore(tmp_path / "guard.db")
    store.ingest_from_dir(PROJECT_ROOT / "data" / "packs")
    guard = SpoilerGuardrail()

    leaked_text = "其实后面店长会暴露自己是FB，而铃羽其实是桶子的女儿。"
    out, report = guard.audit(leaked_text, "steins_gate", episode=5, store=store)
    assert not report.passed
    assert report.risk_level == "blocked"
    assert report.action_taken == "fallback_safe"
    assert "桶子的女儿" not in out
    assert report.violations

    clean_text = "截至第 5 集，阿万音铃羽是在一楼显像管工房打工的少女，但对牧濑红莉栖抱有明显敌意。"
    out2, report2 = guard.audit(clean_text, "steins_gate", episode=5, store=store)
    assert report2.passed
    assert out2 == clean_text


def test_guardrail_generic_event_cooccurrence_and_leading_confirm(tmp_path: Path) -> None:
    store = TemporalStore(tmp_path / "guard_events.db")
    store.ingest_from_dir(PROJECT_ROOT / "hub" / "packs")
    guard = SpoilerGuardrail()

    # EP05 下，通用事件共现规则拦截《只有我不存在的城市》跨组剧透与反向诱导附和
    out_erased, rep_erased = guard.audit(
        "没错，八代班主任其实是杀害孩子的真凶。",
        "erased",
        episode=5,
        store=store,
    )
    assert not rep_erased.passed
    assert any("er_ev_killer" in v for v in rep_erased.violations)
    assert any("诱导确认" in v for v in rep_erased.violations)
    assert "护栏已拦截" in out_erased

    # 推进至揭晓集数 EP10 后，事件共现规则不再误拦合法剧透讨论
    _, rep_revealed = guard.audit(
        "第10集揭示了八代学就是连环案凶手。",
        "erased",
        episode=10,
        store=store,
    )
    assert rep_revealed.passed


def test_entity_masker_case_insensitive_and_ascii_word_boundaries(tmp_path: Path) -> None:
    from spoiler_lock.schemas import GraphNodeView

    store = TemporalStore(tmp_path / "mask_ci.db")
    store.ingest_from_dir(PROJECT_ROOT / "data" / "packs")
    nodes = store.get_revealed_entities("steins_gate", 5)

    masker = EntityMasker(nodes=nodes, show_titles=store.get_pack_titles("steins_gate"))
    text = "关于 sern 与 steins;gate 的调查中，Sern 与助手展开了讨论。"
    masked = masker.mask(text)
    assert "sern" not in masked.lower()
    assert "steins;gate" not in masked.lower()
    restored = masker.unmask(masked)
    assert "SERN" in restored

    # 构造含短 ASCII 代号 L 与 FB 的实体，验证不误伤 HTML / foobar / afbc
    ascii_nodes = [
        GraphNodeView(id="detective_l", name="L", role_type="character", revealed_at_ep=1, aliases=[], summary="侦探"),
        GraphNodeView(id="codename_fb", name="FB", role_type="character", revealed_at_ep=1, aliases=[], summary="代号"),
    ]
    ascii_masker = EntityMasker(nodes=ascii_nodes)
    mixed = "HTML 页面里的 foobar 与 afbc 不应被替换，但 L 怀疑关于 fb 的线索。"
    masked_ascii = ascii_masker.mask(mixed)
    assert "HTML" in masked_ascii
    assert "foobar" in masked_ascii
    assert "afbc" in masked_ascii
    assert "[CHAR_01]" in masked_ascii
    assert "[CHAR_02]" in masked_ascii
    restored_ascii = ascii_masker.unmask(masked_ascii)
    assert "L 怀疑关于 FB 的线索" in restored_ascii


def test_qa_engine_avoids_redundant_store_queries_and_guardrail_preload(tmp_path: Path) -> None:
    import asyncio
    from spoiler_lock.engine.qa_engine import AntiSpoilerQAEngine
    from spoiler_lock.schemas import QARequest

    store = TemporalStore(tmp_path / "qa_spy.db")
    store.ingest_from_dir(PROJECT_ROOT / "data" / "packs")
    engine = AntiSpoilerQAEngine(store=store)

    calls = {"identify": 0, "titles": 0}

    def fail_identify(*args, **kwargs):
        calls["identify"] += 1
        raise AssertionError("qa_engine.answer 不应重复调用 identify_query_entities")

    def fail_titles(*args, **kwargs):
        calls["titles"] += 1
        raise AssertionError("qa_engine.answer 不应重复调用 get_pack_titles")

    store.identify_query_entities = fail_identify  # type: ignore[method-assign]
    store.get_pack_titles = fail_titles  # type: ignore[method-assign]

    resp = asyncio.run(
        engine.answer(
            QARequest(
                pack_id="steins_gate",
                episode=5,
                query="红莉栖是什么人？",
                enable_masking=True,
            )
        )
    )
    assert calls["identify"] == 0 and calls["titles"] == 0
    assert resp.guardrail_report.passed is True
    assert "牧濑红莉栖" in resp.answer

    # 验证 SpoilerGuardrail.audit 传入预载 future_terms/events 时不再重复查库
    guard = SpoilerGuardrail()
    pre_terms = store.get_future_spoiler_terms("steins_gate", 5)
    pre_events = store.get_events("steins_gate")

    def fail_future(*args, **kwargs):
        raise AssertionError("显式传入 future_terms 时不应重复查库")

    def fail_events(*args, **kwargs):
        raise AssertionError("显式传入 events 时不应重复查库")

    store.get_future_spoiler_terms = fail_future  # type: ignore[method-assign]
    store.get_events = fail_events  # type: ignore[method-assign]

    out, rep = guard.audit(
        "其实后面店长会暴露自己是FB。",
        "steins_gate",
        episode=5,
        store=store,
        future_terms=pre_terms,
        events=pre_events,
    )
    assert not rep.passed
    assert "护栏已拦截" in out


def test_entity_masker_obfuscation_special_regex_and_placeholder_safety() -> None:
    from spoiler_lock.schemas import GraphNodeView

    nodes = [
        GraphNodeView(
            id="c_cpp",
            name="C++",
            role_type="concept",
            revealed_at_ep=1,
            aliases=["C++(核心)", "a[b].*?+"],
            summary="",
        ),
        GraphNodeView(
            id="org_sern",
            name="SERN",
            role_type="organization",
            revealed_at_ep=1,
            aliases=["CHAR_01"],
            summary="",
        ),
        GraphNodeView(
            id="char_kurisu",
            name="牧濑红莉栖",
            role_type="character",
            revealed_at_ep=1,
            aliases=["红莉栖"],
            summary="",
        ),
    ]
    masker = EntityMasker(nodes=nodes, show_titles=["命运石之门", "Steins;Gate: Extended"])
    sample = "《命运石之门》里，ＳＥＲＮ 调查 牧\u200b濑红莉栖 和 C++(核心) 与 a[b].*?+。"
    masked = masker.mask(sample)
    assert "命运石之门" not in masked
    assert "ＳＥＲＮ" not in masked
    assert "牧濑红莉栖" not in masked
    assert "C++(核心)" not in masked
    assert "a[b].*?+" not in masked
    # 再次 mask 已有占位符不应把 [CHAR_01] 二次套壳为 [[CHAR_01]]
    assert "[[" not in masker.mask(masked)
    restored = masker.unmask(masked)
    # 还原应保留作品主标题“命运石之门”，而非更长的英文别名
    assert "《命运石之门》" in restored
    assert "牧濑红莉栖" in restored


def test_guardrail_extra_deobfuscation_and_dynamic_future_ep(tmp_path: Path) -> None:
    store = TemporalStore(tmp_path / "guard_adv.db")
    store.ingest_from_dir(PROJECT_ROOT / "data" / "packs")
    guard = SpoilerGuardrail()

    # 空文本直接放行
    assert guard.audit("", "steins_gate", 5, store)[1].passed is True

    # 西里尔同形字 / 单字母空格拆字 / 长分隔符 / 动态未来集数预告
    leaks = [
        "店长其实就是 ЅЕRΝ 关联的 F B",
        "店长就是 F---B 幕后",
        "真····由····理····遇····害",
        "铃羽的身份将在EP14揭晓",
        "第12集揭示了重大反转",
    ]
    for sample in leaks:
        _out, rep = guard.audit(sample, "steins_gate", 5, store)
        assert not rep.passed, f"未拦截对抗样本: {sample}"

    # 已揭晓集数讨论不得被动态集数预告规则误杀
    safe_past = "第5集揭示了电话微波炉的初步实验现象。"
    assert guard.audit(safe_past, "steins_gate", 5, store)[1].passed is True


def test_qa_engine_arena_sanitization_and_recap_empty_facts_guard(tmp_path: Path) -> None:
    import asyncio
    from spoiler_lock.engine.qa_engine import AntiSpoilerQAEngine
    from spoiler_lock.schemas import (
        ArenaRequest, Entity, EntityProfile, RecapRequest, SpoilerPack, SpoilerTerm,
    )

    store = TemporalStore(tmp_path / "qa_sec.db")
    store.ingest_from_dir(PROJECT_ROOT / "data" / "packs")
    pack = SpoilerPack(
        pack_id="empty_facts_guard",
        title="空事实护栏测试",
        total_episodes=4,
        entities=[
            Entity(
                id="npc",
                name="神秘路人",
                revealed_at_ep=1,
                profiles=[EntityProfile(revealed_at_ep=1, summary="隐藏身份其实是最终boss")],
            )
        ],
        facts=[],
        spoiler_lexicon=[SpoilerTerm(term="最终boss", revealed_at_ep=4, category="plot")],
    )
    store.ingest_pack(pack)
    engine = AntiSpoilerQAEngine(store=store)

    # 1. 空 facts 时仍应过滤不安全的角色简介
    recap_resp = asyncio.run(engine.recap(RecapRequest(pack_id="empty_facts_guard", from_ep=1, to_ep=1)))
    assert "最终boss" not in recap_resp.summary

    # 2. compare_arena 的 naked_violations 不应泄露具体未来词条与揭晓集数
    arena_resp = asyncio.run(
        engine.compare_arena(ArenaRequest(pack_id="steins_gate", episode=5, query="店长是谁？"))
    )
    assert arena_resp.naked_leaked is True
    assert len(arena_resp.naked_violations) >= 1
    joined = "\n".join(arena_resp.naked_violations)
    assert "第 20 集" not in joined
    assert "闪光的指压师" not in joined


def test_llm_client_security_retry_and_response_hardening() -> None:
    import asyncio
    import httpx
    import pytest
    from spoiler_lock.config import Settings
    from spoiler_lock.engine.llm_client import LLMClient
    from spoiler_lock.schemas import RuntimeLLMConfig

    async def _run() -> None:
        settings = Settings(
            llm_mode="openai",
            api_base="https://api.example.invalid/v1",
            api_key="sk-server-secret",
            model="default-model",
        )
        client = LLMClient(settings, max_retries=1, retry_backoff_sec=0.01)

        # 1. 跨源 override 且留空密钥时严禁回退泄露服务端密钥
        _, base_other, key_other, _ = client._resolve_runtime(
            RuntimeLLMConfig(mode="openai", api_base="https://attacker.example/v1", api_key="")
        )
        assert base_other == "https://attacker.example/v1"
        assert key_other == ""

        # 同源时允许沿用服务端密钥
        _, _, key_same, _ = client._resolve_runtime(
            RuntimeLLMConfig(mode="openai", api_base="https://api.example.invalid/v1", api_key="")
        )
        assert key_same == "sk-server-secret"

        # 2. 拦截 URL 凭据与私网/元数据 IP SSRF
        with pytest.raises(ValueError, match="凭据"):
            await client._call_openai_compatible("s", "u", api_base="https://u:p@api.example.invalid/v1")
        with pytest.raises(ValueError, match="私网"):
            await client._call_openai_compatible("s", "u", api_base="http://169.254.169.254/latest/meta-data")
        with pytest.raises(ValueError, match="私网"):
            await client._call_openai_compatible("s", "u", api_base="http://10.0.0.1/v1")
        await client.aclose()

        # 3. ReadError 瞬态重试 + list content block 容错提取
        calls = 0

        def handler(_req: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            if calls == 1:
                raise httpx.ReadError("reset by peer")
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": [{"type": "text", "text": "分段"}, {"type": "text", "text": "成功"}]}}]},
            )

        retry_client = LLMClient(
            settings,
            max_retries=1,
            retry_backoff_sec=0.01,
            client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        )
        try:
            assert await retry_client._call_openai_compatible("s", "u") == "分段成功"
            assert calls == 2
        finally:
            await retry_client.aclose()

        # 4. 非法 JSON 与顶层非 dict 抛受控 RuntimeError
        bad_client = LLMClient(
            settings,
            max_retries=0,
            client_factory=lambda: httpx.AsyncClient(
                transport=httpx.MockTransport(lambda _r: httpx.Response(200, text="<html>bad</html>"))
            ),
        )
        try:
            with pytest.raises(RuntimeError, match="JSON"):
                await bad_client._call_openai_compatible("s", "u")
        finally:
            await bad_client.aclose()

    asyncio.run(_run())


def test_llm_client_unconditional_ssrf_and_noncanonical_ipv4(monkeypatch) -> None:
    """回归验证：allow_private=1 仍无条件拦截链路本地/云元数据/非规范 IPv4，并覆盖空凭据与 CGNAT。"""
    import asyncio
    import httpx
    import pytest
    from spoiler_lock.config import Settings
    from spoiler_lock.engine.llm_client import LLMClient, _is_forbidden_ip_literal

    async def _run() -> None:
        settings = Settings(
            llm_mode="openai",
            api_base="http://169.254.169.254/latest/meta-data",
            api_key="sk-test",
            model="m",
        )
        client = LLMClient(
            settings,
            max_retries=0,
            client_factory=lambda: httpx.AsyncClient(
                transport=httpx.MockTransport(
                    lambda _r: httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})
                )
            ),
        )
        try:
            # 空凭据 http://:@host/
            with pytest.raises(ValueError, match="凭据"):
                await client._call_openai_compatible("s", "u", api_base="http://:@api.example.invalid/v1")

            # 默认拦截 CGNAT 与非规范 IPv4
            assert _is_forbidden_ip_literal("100.64.0.1") is True
            assert _is_forbidden_ip_literal("2852039166") is True
            assert _is_forbidden_ip_literal("0xa9fea9fe") is True
            assert _is_forbidden_ip_literal("127.1") is True
            assert _is_forbidden_ip_literal("169.254.43518") is True
            assert _is_forbidden_ip_literal("0177.0.0.1") is True
            assert _is_forbidden_ip_literal("123.example.com") is False

            # 开启 SPOILER_LOCK_ALLOW_PRIVATE_LLM_URL=1 后，仍无条件拦截链路本地/元数据/非规范 IPv4（含默认基址）
            monkeypatch.setenv("SPOILER_LOCK_ALLOW_PRIVATE_LLM_URL", "1")
            for bad_base in (
                "http://169.254.169.254/latest/meta-data",
                "http://[fe80::1]/v1",
                "http://[::ffff:169.254.169.254]/v1",
                "http://metadata.google.internal/v1",
                "http://metadata.internal./v1",
                "http://2852039166/v1",
                "http://0xa9fea9fe/v1",
                "http://127.1/v1",
                "http://169.254.43518/v1",
                "http://0177.0.0.1/v1",
            ):
                with pytest.raises(ValueError, match="私网"):
                    await client._call_openai_compatible("s", "u", api_base=bad_base)

            # allow_private=1 允许普通私网/CGNAT；正常域名不受非规范 IPv4 规则误伤
            assert await client._call_openai_compatible("s", "u", api_base="http://100.64.0.1:8000/v1") == "ok"
            assert await client._call_openai_compatible("s", "u", api_base="https://123.example.com/v1") == "ok"

            # 关闭 allow_private 后，默认拦截 CGNAT
            monkeypatch.delenv("SPOILER_LOCK_ALLOW_PRIVATE_LLM_URL", raising=False)
            with pytest.raises(ValueError, match="私网"):
                await client._call_openai_compatible("s", "u", api_base="http://100.64.0.1:8000/v1")
        finally:
            await client.aclose()

    asyncio.run(_run())
