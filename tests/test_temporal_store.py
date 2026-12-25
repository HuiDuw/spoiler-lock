"""时间切片存储与检索单元测试。"""

from pathlib import Path

from spoiler_lock.config import PROJECT_ROOT
from spoiler_lock.store.temporal_store import TemporalStore


def _make_store(tmp_path: Path) -> TemporalStore:
    store = TemporalStore(tmp_path / "test.db")
    count = store.ingest_from_dir(PROJECT_ROOT / "data" / "packs")
    assert count >= 1
    return store


def test_graph_evolution_across_episodes(tmp_path: Path) -> None:
    store = _make_store(tmp_path)

    # EP5 时 Rounder 尚未登场，铃羽没有“约翰·提托”别名，铃羽与红莉栖为敌视关系
    snap5 = store.get_graph_snapshot("steins_gate", 5)
    node_ids_5 = {n.id for n in snap5.nodes}
    assert "rounder" not in node_ids_5
    suzuha_5 = next(n for n in snap5.nodes if n.id == "suzuha")
    assert "约翰·提托真身" not in suzuha_5.aliases
    assert "打工战士" in suzuha_5.aliases
    assert any(e.source == "suzuha" and e.target == "kurisu" and "敌视" in e.relation for e in snap5.edges)
    assert not any(e.source == "suzuha" and e.target == "daru" for e in snap5.edges)

    # 伏笔 fs_02 在 EP5 处于 open，且绝不暴露 resolved_desc
    fs02_5 = next(fs for fs in snap5.foreshadowings if fs.id == "fs_02")
    assert fs02_5.status == "open"
    assert fs02_5.resolved_desc is None

    # EP16 时：铃羽已解锁“约翰·提托真身”，与桶子建立父女关系，与红莉栖和解，fs_02 已回收
    snap16 = store.get_graph_snapshot("steins_gate", 16)
    node_ids_16 = {n.id for n in snap16.nodes}
    assert "rounder" in node_ids_16
    suzuha_16 = next(n for n in snap16.nodes if n.id == "suzuha")
    assert "约翰·提托真身" in suzuha_16.aliases
    assert any(e.source == "suzuha" and e.target == "daru" and "父女" in e.relation for e in snap16.edges)
    assert any(e.source == "suzuha" and e.target == "kurisu" and "战友" in e.relation for e in snap16.edges)
    fs02_16 = next(fs for fs in snap16.foreshadowings if fs.id == "fs_02")
    assert fs02_16.status == "resolved"
    assert fs02_16.resolved_desc is not None


def test_search_facts_respects_hard_episode_cutoff(tmp_path: Path) -> None:
    store = _make_store(tmp_path)
    facts_5 = store.search_facts("steins_gate", 5, "阿万音铃羽 桶子 父女 约翰提托", top_k=10)
    assert facts_5
    assert all(f.revealed_at_ep <= 5 for f in facts_5)
    joined = "\n".join(f.summary for f in facts_5)
    assert "Barrel Titor" not in joined
    assert "亲生女儿" not in joined


def test_ingest_pack_fingerprint_skips_unchanged_and_preserves_embeddings(tmp_path: Path) -> None:
    import json
    from spoiler_lock.schemas import SpoilerPack

    store = TemporalStore(tmp_path / "fp.db")
    raw = json.loads((PROJECT_ROOT / "data" / "packs" / "steins_gate.json").read_text(encoding="utf-8"))
    pack = SpoilerPack.model_validate(raw)

    assert store.ingest_pack(pack) is True
    # 触发写入 fact_embeddings 缓存
    hits = store.search_facts("steins_gate", 5, "电话微波炉", top_k=3, mode="hybrid")
    assert hits
    with store._connect() as conn:
        emb_count_before = conn.execute("SELECT COUNT(*) FROM fact_embeddings WHERE pack_id = 'steins_gate'").fetchone()[0]
    assert emb_count_before > 0

    # 内容未变化时再次导入应当跳过重导，并保留已计算的向量缓存
    assert store.ingest_pack(pack) is False
    with store._connect() as conn:
        emb_count_after = conn.execute("SELECT COUNT(*) FROM fact_embeddings WHERE pack_id = 'steins_gate'").fetchone()[0]
    assert emb_count_after == emb_count_before

    # 修改内容后应触发重新导入并刷新描述
    updated = pack.model_copy(update={"description": pack.description + " [v2]"})
    assert store.ingest_pack(updated) is True
    assert store.get_pack_meta("steins_gate").description.endswith("[v2]")


def test_get_revealed_entities_window_profile_order(tmp_path: Path) -> None:
    from spoiler_lock.schemas import Entity, EntityProfile, EpisodeFact, SpoilerPack

    pack = SpoilerPack(
        pack_id="window_demo",
        title="窗口测试番",
        total_episodes=3,
        entities=[
            Entity(
                id="hero",
                name="主角",
                revealed_at_ep=1,
                revealed_at_ms=1000,
                profiles=[
                    EntityProfile(revealed_at_ep=1, revealed_at_ms=1000, summary="第1集初登场"),
                    EntityProfile(revealed_at_ep=2, revealed_at_ms=5000, summary="第2集5秒状态"),
                    EntityProfile(revealed_at_ep=2, revealed_at_ms=30000, summary="第2集30秒状态"),
                    EntityProfile(revealed_at_ep=2, revealed_at_ms=None, summary="第2集集末最终状态"),
                ],
            )
        ],
        facts=[EpisodeFact(id="f1", revealed_at_ep=1, summary="序幕", entity_ids=["hero"])],
    )
    store = TemporalStore(tmp_path / "win.db")
    assert store.ingest_pack(pack) is True

    assert store.get_revealed_entities("window_demo", 2, position_ms=10000)[0].summary == "第2集5秒状态"
    assert store.get_revealed_entities("window_demo", 2, position_ms=40000)[0].summary == "第2集30秒状态"
    assert store.get_revealed_entities("window_demo", 2, position_ms=None)[0].summary == "第2集集末最终状态"
    assert store.get_revealed_entities("window_demo", 3, position_ms=None)[0].summary == "第2集集末最终状态"


def test_get_pack_meta_direct_and_missing(tmp_path: Path) -> None:
    import pytest

    store = _make_store(tmp_path)
    meta = store.get_pack_meta("steins_gate")
    assert meta.pack_id == "steins_gate"
    assert meta.entity_count >= 10
    assert meta.fact_count >= 20
    with pytest.raises(ValueError, match="未找到知识包"):
        store.get_pack_meta("not_exists_pack")


def test_concurrent_reads_and_writes_under_wal(tmp_path: Path) -> None:
    import json
    from concurrent.futures import ThreadPoolExecutor
    from spoiler_lock.schemas import SpoilerPack

    store = _make_store(tmp_path)
    pack = SpoilerPack.model_validate(
        json.loads((PROJECT_ROOT / "data" / "packs" / "steins_gate.json").read_text(encoding="utf-8"))
    )

    def read_task(_i: int) -> bool:
        snap = store.get_graph_snapshot("steins_gate", 6)
        facts = store.search_facts("steins_gate", 6, "电话微波炉", top_k=3, mode="hybrid")
        return bool(snap.nodes and facts)

    def write_task(_i: int) -> bool:
        return store.ingest_pack(pack, force=True)

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(read_task, i) for i in range(40)] + [pool.submit(write_task, i) for i in range(4)]
        results = [f.result() for f in futures]
    assert all(results)


def test_memory_store_persists_and_closes_cleanly() -> None:
    from spoiler_lock.schemas import Entity, EpisodeFact, SpoilerPack

    store = TemporalStore(":memory:")
    pack = SpoilerPack(
        pack_id="mem_demo",
        title="内存库测试",
        total_episodes=2,
        entities=[Entity(id="hero", name="主角", revealed_at_ep=1)],
        facts=[EpisodeFact(id="f1", revealed_at_ep=1, summary="第一集开端", entity_ids=["hero"])],
    )
    assert store.ingest_pack(pack) is True
    assert store.get_pack_meta("mem_demo").fact_count == 1
    assert store.search_facts("mem_demo", 1, "主角", top_k=3)
    store.close()
    assert store._mem_conn is None


def test_identify_entities_and_search_facts_boundaries(tmp_path: Path) -> None:
    import hashlib
    import numpy as np
    import pytest
    from spoiler_lock.schemas import AliasEntry, Entity, EpisodeFact, SpoilerPack

    class _CountingEmbedder:
        model_key = "local_hash_128"
        using_fallback = False

        def __init__(self) -> None:
            self.calls = 0

        def embed(self, text: str) -> np.ndarray:
            self.calls += 1
            return np.ones(128, dtype=np.float32) / np.sqrt(128.0)

        def embed_batch(self, texts: list[str]) -> list[np.ndarray]:
            self.calls += len(texts)
            return [np.ones(128, dtype=np.float32) / np.sqrt(128.0) for _ in texts]

    embedder = _CountingEmbedder()
    store = TemporalStore(tmp_path / "bounds.db", embedder=embedder)
    invalid_pack = SpoilerPack(
        pack_id="ascii_demo",
        title="ASCII边界番",
        total_episodes=2,
        entities=[
            Entity(
                id="det_l",
                name="L",
                aliases=[AliasEntry(alias="   ", revealed_at_ep=1), AliasEntry(alias="FB", revealed_at_ep=1)],
                revealed_at_ep=1,
            )
        ],
        facts=[EpisodeFact(id="f1", revealed_at_ep=1, summary="关于线索的记录", entity_ids=["det_l"])],
    )
    with pytest.raises(ValueError, match="空别名"):
        store.ingest_pack(invalid_pack)

    pack = SpoilerPack(
        pack_id="ascii_demo",
        title="ASCII边界番",
        total_episodes=2,
        entities=[
            Entity(
                id="det_l",
                name="L",
                aliases=[AliasEntry(alias="FB", revealed_at_ep=1)],
                revealed_at_ep=1,
            )
        ],
        facts=[EpisodeFact(id="f1", revealed_at_ep=1, summary="关于线索的记录", entity_ids=["det_l"])],
    )
    assert store.ingest_pack(pack) is True
    # 模拟历史脏库写入纯空白别名，验证查询期过滤兜底
    import json
    with store._connect() as conn:
        conn.execute(
            "UPDATE entities SET aliases_json = ? WHERE pack_id = ? AND entity_id = ?",
            (json.dumps([{"alias": "   ", "revealed_at_ep": 1}, {"alias": "FB", "revealed_at_ep": 1}], ensure_ascii=False), "ascii_demo", "det_l"),
        )

    # 短英文代号不应误命中 HTML / afbc，纯空白别名不应命中任意文本
    assert store.identify_query_entities("ascii_demo", 1, "HTML 页面里的 afbc 测试") == []
    assert store.identify_query_entities("ascii_demo", 1, "这是关于 F·B 的线索") == ["det_l"]

    # top_k <= 0 应返回空列表；无效 pack_id 不应触发远端 embedder
    assert store.search_facts("ascii_demo", 1, "线索", top_k=0) == []
    assert store.search_facts("ascii_demo", 1, "线索", top_k=-1) == []
    calls_before = embedder.calls
    with pytest.raises(ValueError, match="未找到知识包"):
        store.search_facts("missing_pack", 1, "线索", top_k=3)
    assert embedder.calls == calls_before

    # 损坏/含 NaN 的缓存向量不应崩溃或污染评分，并应安全重算
    bad_hash = hashlib.sha256("关于线索的记录 ".encode("utf-8")).hexdigest()
    nan_vec = np.full(128, np.nan, dtype=np.float32)
    with store._connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO fact_embeddings VALUES (?, ?, ?, ?, ?, ?)",
            ("ascii_demo", "f1", "local_hash_128", 128, bad_hash, nan_vec.tobytes()),
        )
        conn.execute(
            "INSERT OR REPLACE INTO fact_embeddings VALUES (?, ?, ?, ?, ?, ?)",
            ("ascii_demo", "f1", "other_model_999", 4, bad_hash, b"\x00" * 16),
        )
    hits = store.search_facts("ascii_demo", 1, "线索", top_k=3, mode="hybrid")
    assert len(hits) == 1
    assert np.isfinite(hits[0].score)
    assert np.isfinite(hits[0].dense_score)
    # 损坏缓存应已被正常有限向量替换
    with store._connect() as conn:
        row = conn.execute(
            "SELECT vec_blob FROM fact_embeddings WHERE pack_id='ascii_demo' AND fact_id='f1' AND model_key='local_hash_128'"
        ).fetchone()
    assert np.all(np.isfinite(np.frombuffer(row["vec_blob"], dtype=np.float32)))
