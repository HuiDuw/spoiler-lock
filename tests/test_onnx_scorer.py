"""ONNX 弹幕分类器加载、隐晦剧透泛化与跨集动态翻转单元测试。"""

from pathlib import Path

from spoiler_lock.config import PROJECT_ROOT
from spoiler_lock.danmaku.onnx_scorer import OnnxDanmakuScorer
from spoiler_lock.danmaku.shield import DanmakuShield
from spoiler_lock.schemas import DanmakuFilterRequest, DanmakuItem
from spoiler_lock.store.temporal_store import TemporalStore


def test_onnx_scorer_loaded_and_generalizes(tmp_path: Path) -> None:
    scorer = OnnxDanmakuScorer()
    assert scorer.available is True

    store = TemporalStore(tmp_path / "onnx_test.db")
    store.ingest_from_dir(PROJECT_ROOT / "data" / "packs")
    shield = DanmakuShield(store=store, l2_scorer=scorer)

    import asyncio

    resp = asyncio.run(
        shield.filter_batch(
            DanmakuFilterRequest(
                pack_id="steins_gate",
                episode=5,
                items=[
                    DanmakuItem(id="u1", text="记住这把伞，后面回来看你会破防的"),
                    DanmakuItem(id="u2", text="看完这集对红莉栖好感度拉满"),
                    DanmakuItem(id="u3", text="打工战士其实就是约翰·提托"),
                ],
            )
        )
    )

    assert resp.decisions[0].stage == "L2_ONNX_MODEL"
    assert resp.decisions[0].blocked is True
    assert resp.decisions[1].blocked is False
    assert resp.decisions[2].blocked is True

    # 验证跨集动态翻转（EP15 后“打工战士其实就是约翰·提托”解锁放行）
    resp15 = asyncio.run(
        shield.filter_batch(
            DanmakuFilterRequest(
                pack_id="steins_gate",
                episode=15,
                items=[DanmakuItem(id="u3", text="打工战士其实就是约翰·提托")],
            )
        )
    )
    assert resp15.decisions[0].blocked is False


def test_danmaku_shield_l3_cache_bounded_lru_and_shared_matcher(tmp_path: Path) -> None:
    from spoiler_lock.danmaku.shield import match_future_terms
    from spoiler_lock.schemas import SpoilerTerm

    store = TemporalStore(tmp_path / "lru_test.db")
    store.ingest_from_dir(PROJECT_ROOT / "data" / "packs")
    shield = DanmakuShield(store=store, l3_cache_max_size=3)

    shield._l3_cache_set("k1", ("SAFE", 0.9, "ok"))
    shield._l3_cache_set("k2", ("MILD_HINT", 0.7, "h"))
    shield._l3_cache_set("k3", ("HARD_SPOILER", 0.95, "s"))
    assert shield._l3_cache_get("k1") is not None
    shield._l3_cache_set("k4", ("SAFE", 0.8, "ok4"))

    assert list(shield._l3_cache.keys()) == ["k3", "k1", "k4"]
    assert shield._l3_cache_get("k2") is None

    terms = [
        SpoilerTerm(term="FB", revealed_at_ep=20, category="identity"),
        SpoilerTerm(term="约翰提托真身", revealed_at_ep=14, category="identity"),
    ]
    # 纯 ASCII 短词遵守边界匹配，不误伤 FBX
    hits_safe, _ = match_future_terms("FBX型号显卡太强了", "fbx型号显卡太强了", terms, base_episode=5)
    assert hits_safe == []

    hits_ascii, ep_ascii = match_future_terms("这就是FB的命令", "这就是fb的命令", terms, base_episode=5)
    assert hits_ascii == ["FB"] and ep_ascii == 20

    # 中点拆字词条在共享匹配器下可被准确捕获
    from spoiler_lock.danmaku.shield import normalize_danmaku_text

    cleaned_obf = normalize_danmaku_text("约·翰·提·托·真·身就是她")
    hits_cjk, ep_cjk = match_future_terms(cleaned_obf, cleaned_obf.lower(), terms, base_episode=5)
    assert hits_cjk == ["约翰提托真身"] and ep_cjk == 14

    # 验证 Shield 边界感知匹配：普通英文子串 "afbc" 在 steins_gate EP05 下不被未来词 "FB" 误拦，而独立 "fb" 仍被严格拦截
    import asyncio

    resp_boundary = asyncio.run(
        shield.filter_batch(
            DanmakuFilterRequest(
                pack_id="steins_gate",
                episode=5,
                items=[
                    DanmakuItem(id="b1", text="afbc"),
                    DanmakuItem(id="b2", text="fb"),
                ],
            )
        )
    )
    assert resp_boundary.decisions[0].blocked is False
    assert resp_boundary.decisions[1].blocked is True

    # 验证自定义未来 ASCII 短词 "AT" 下，包含该子串的短安全词 "CHAT" 准确走 L1_FAST_PASS 放行
    from spoiler_lock.schemas import SpoilerPack

    custom_pack = SpoilerPack(
        pack_id="ascii_boundary_pack",
        title="ASCII 边界测试",
        total_episodes=2,
        spoiler_lexicon=[SpoilerTerm(term="AT", revealed_at_ep=2, category="plot")],
    )
    store.ingest_pack(custom_pack)
    resp_custom = asyncio.run(
        shield.filter_batch(
            DanmakuFilterRequest(
                pack_id="ascii_boundary_pack",
                episode=1,
                items=[
                    DanmakuItem(id="c1", text="CHAT"),
                    DanmakuItem(id="c2", text="关于AT的线索"),
                ],
            )
        )
    )
    assert resp_custom.decisions[0].blocked is False
    assert resp_custom.decisions[0].stage == "L1_FAST_PASS"
    assert resp_custom.decisions[1].blocked is True
