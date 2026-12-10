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
