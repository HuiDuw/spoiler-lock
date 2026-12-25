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


def test_hybrid_rrf_popular_hub_packs_cross_term_recall(tmp_path: Path) -> None:
    import json
    from spoiler_lock.schemas import SpoilerPack

    store = TemporalStore(tmp_path / "hybrid_hub.db")
    hub_dir = PROJECT_ROOT / "hub" / "packs"
    for name in ("frieren_s1.json", "link_click_s1.json", "oshinoko_s1.json", "summertime_render.json"):
        pack = SpoilerPack.model_validate(json.loads((hub_dir / name).read_text(encoding="utf-8")))
        store.ingest_pack(pack)

    # 1. 《葬送的芙莉莲》EP03：不提主角全名，通过概念锚点命中 EP02 旅行线索
    res_frieren = store.search_facts(
        "frieren_s1",
        episode=3,
        query="千岁白毛精灵为什么要带魔法少女去寻找以前勇者故乡的花？",
        top_k=3,
        mode="hybrid",
    )
    assert res_frieren
    assert any(f.id == "f02" for f in res_frieren)
    assert all(f.revealed_at_ep <= 3 for f in res_frieren)

    # 2. 《时光代理人》EP05：封锁 EP10/11 结局，召回 EP03 篮球赛/照相馆设定
    res_lc = store.search_facts(
        "link_click_s1",
        episode=5,
        query="拍手进照片窥探十二小时的时光照相馆违背约定去改篮球赛了吗？",
        top_k=3,
        mode="hybrid",
    )
    assert res_lc
    assert any(f.id in {"lcf_03", "lcf_01"} for f in res_lc)
    assert all(f.revealed_at_ep <= 5 for f in res_lc)
    assert "红眼" not in "\n".join(f.summary for f in res_lc)

    # 3. 《我推的孩子》EP08：召回侧写女演员与网暴事件，严禁泄露本季未揭晓的身份
    res_onk = store.search_facts(
        "oshinoko_s1",
        episode=8,
        query="侧写女演员用B小町相关资料还原了传奇偶像神态吗？",
        top_k=3,
        mode="hybrid",
    )
    assert res_onk
    assert any(f.id in {"onk_f06", "onk_f07"} for f in res_onk)
    assert all(f.revealed_at_ep <= 8 for f in res_onk)
    assert "神木光" not in "\n".join(f.summary for f in res_onk)

    # 4. 《夏日重现》EP04：召回日都岛葬礼与死亡回溯开篇，严禁泄露四手真身
    res_sr = store.search_facts(
        "summertime_render",
        episode=4,
        query="回到日都岛参加青梅竹马溺水葬礼后触发死亡回溯是怎么回事？",
        top_k=3,
        mode="hybrid",
    )
    assert res_sr
    assert any(f.id == "srf_01" for f in res_sr)
    assert all(f.revealed_at_ep <= 4 for f in res_sr)
    assert "菱形纸垂彦" not in "\n".join(f.summary for f in res_sr)


def test_rrf_dedup_concept_boundary_and_embedder_validation() -> None:
    import httpx
    import pytest
    from spoiler_lock.store.hybrid_retriever import (
        LocalSemanticEmbedder,
        OpenAICompatibleEmbedder,
        _build_concept_pattern,
        reciprocal_rank_fusion,
    )

    # 1. RRF 去重与负参数校验
    with pytest.raises(ValueError, match="不能为负数"):
        reciprocal_rank_fusion([["a"]], k=-1)
    deduped = reciprocal_rank_fusion([["a", "a", "b"]], k=60)
    assert abs(deduped["a"] - (1.0 / 61)) < 1e-12
    assert abs(deduped["b"] - (1.0 / 62)) < 1e-12

    # 2. 概念触发词含点号时的左边界与大小写不敏感匹配
    pat = _build_concept_pattern(["C.C.", "ZERO"])
    assert pat.search("是C.C.登场") is not None
    assert pat.search("c.c.") is not None
    assert pat.search("abc.c.") is None
    assert pat.search("zero") is not None
    assert pat.search("nonzero") is None

    # 3. LocalSemanticEmbedder 维度校验
    with pytest.raises(ValueError, match="正整数"):
        LocalSemanticEmbedder(dim=0)

    # 4. OpenAICompatibleEmbedder 拦截 SSRF/凭据 URL 及畸形/错位/NaN 响应
    for bad_url in (
        "file:///etc/passwd",
        "https://user:pass@api.example.invalid/v1",
        "http://169.254.169.254/latest/meta-data",
    ):
        emb = OpenAICompatibleEmbedder(api_base=bad_url, api_key="k", model="m")
        emb.embed("hello")
        assert emb.using_fallback is True

    bad_payloads = [
        {"data": [{"index": 0, "embedding": [1.0, 0.0]}, {"index": 0, "embedding": [0.0, 1.0]}]},  # 重复索引
        {"data": [{"index": 0, "embedding": [1.0, 0.0]}, {"index": 1, "embedding": [1.0, 0.0, 0.0]}]},  # 维度不一致
        {"data": [{"index": 0, "embedding": [float("nan"), 0.0]}, {"index": 1, "embedding": [1.0, 0.0]}]},  # NaN
    ]
    for payload in bad_payloads:
        def _make_bad_client(p=payload):
            return httpx.Client(
                transport=httpx.MockTransport(lambda _r, _p=p: httpx.Response(200, json=_p))
            )

        emb = OpenAICompatibleEmbedder(
            api_base="https://api.example.invalid/v1",
            api_key="k",
            model="m",
            client_factory=_make_bad_client,
        )
        vecs = emb.embed_batch(["t1", "t2"])
        assert emb.using_fallback is True
        assert len(vecs) == 2
