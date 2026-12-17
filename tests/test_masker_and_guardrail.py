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
