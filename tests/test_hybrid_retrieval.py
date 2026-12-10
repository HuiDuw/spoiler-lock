"""时间预过滤 Hybrid RRF 混合检索单元测试。"""

from pathlib import Path

from spoiler_lock.config import PROJECT_ROOT
from spoiler_lock.store.temporal_store import TemporalStore


def test_hybrid_rrf_cross_term_recall_and_time_cutoff(tmp_path: Path) -> None:
    store = TemporalStore(tmp_path / "hybrid.db")
    store.ingest_from_dir(PROJECT_ROOT / "data" / "packs")

    # 故意不出现“桐生萌郁”或“阿万音铃羽”标准全名，用口语特征提问
    res_moeka = store.search_facts(
        "steins_gate",
        episode=6,
        query="那个天天低头抱手机发短信的孤僻自由编辑是谁？",
        top_k=3,
        mode="hybrid",
    )
    assert res_moeka
    assert res_moeka[0].retrieval_mode == "hybrid_rrf"
    assert any(f.id in {"f_ep04_02", "f_ep05_02"} for f in res_moeka)
    # 严禁越界召回 EP12 之后的 Rounder 剧透
    assert all(f.revealed_at_ep <= 6 for f in res_moeka)

    res_rem = store.search_facts(
        "re_zero",
        episode=5,
        query="蓝发双胞胎女仆妹妹为什么对主角态度冷漠？",
        top_k=3,
        mode="hybrid",
    )
    assert res_rem
    assert any(f.id == "rf_04" for f in res_rem)
    assert all(f.revealed_at_ep <= 5 for f in res_rem)
