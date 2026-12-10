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
