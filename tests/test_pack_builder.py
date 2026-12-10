"""离线字幕解析与 SpoilerPack 自动构建器单元测试。"""

from pathlib import Path

from spoiler_lock.builder.pack_builder import (
    PackBuilder,
    parse_ass,
    parse_episode_number,
    parse_srt,
)
from spoiler_lock.store.temporal_store import TemporalStore


def test_subtitle_parsers_and_episode_extraction() -> None:
    assert parse_episode_number("Steins.Gate.S01E05.1080p.ass") == 5
    assert parse_episode_number("[VCB-Studio] 命运石之门 [12][1080p].srt") == 12
    assert parse_episode_number("第3话_转折点.txt") == 3
    assert parse_episode_number("EP24_结局.ass") == 24

    srt_raw = """1
00:00:01,000 --> 00:00:03,500
<i>冈伦：这台电话微波炉终于启动了！</i>

2
00:00:04,000 --> 00:00:06,000
真由理：嘟嘟噜~
"""
    srt_lines = parse_srt(srt_raw)
    assert srt_lines == ["冈伦：这台电话微波炉终于启动了！", "真由理：嘟嘟噜~"]

    ass_raw = """[Script Info]
Title: Test
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:01.00,0:00:03.00,Default,,0,0,0,,{\\pos(320,200)\\fs24}红莉栖：这不符合热力学定律！\\N别胡说八道！
"""
    ass_lines = parse_ass(ass_raw)
    assert ass_lines == ["红莉栖：这不符合热力学定律！ 别胡说八道！"]


def test_pack_builder_end_to_end_and_ingest(tmp_path: Path) -> None:
    sub_dir = tmp_path / "subs"
    sub_dir.mkdir()

    (sub_dir / "EP01.srt").write_text(
        "1\n00:00:01,000 --> 00:00:03,000\n鹿目圆：今天遇到了奇怪的丘比。\n"
        "2\n00:00:04,000 --> 00:00:06,000\n晓美焰：转学生突然警告鹿目圆不要签约。\n",
        encoding="utf-8",
    )
    (sub_dir / "EP03.ass").write_text(
        "Dialogue: 0,0:01:00.00,0:01:05.00,Default,,0,0,0,,{\\b1}巴麻美：学姐带领大家讨伐零食魔女却意外退场。\n",
        encoding="utf-8",
    )
    (sub_dir / "第10集.txt").write_text(
        "晓美焰：原来晓美焰一直在轮回拯救鹿目圆。\n",
        encoding="utf-8",
    )

    builder = PackBuilder()
    pack = builder.build_from_dir(
        input_dir=sub_dir,
        pack_id="madoka_demo",
        title="魔法少女小圆",
        mode="heuristic",
        character_hints=["鹿目圆", "晓美焰", "巴麻美"],
    )

    assert pack.total_episodes == 10
    assert len(pack.facts) == 3

    out_json = builder.save_pack(pack, tmp_path / "packs" / "madoka_demo.json")
    assert out_json.exists()

    store = TemporalStore(tmp_path / "builder.db")
    store.ingest_pack(pack)

    # 第1集时“巴麻美”尚未登场（EP3才首次出现），绝不泄露到 EP1 检索或图谱中
    snap1 = store.get_graph_snapshot("madoka_demo", 1)
    names1 = {n.name for n in snap1.nodes}
    assert "鹿目圆" in names1
    assert "巴麻美" not in names1

    facts1 = store.search_facts("madoka_demo", 1, "晓美焰 轮回", top_k=5)
    assert all(f.revealed_at_ep <= 1 for f in facts1)
    assert not any("轮回" in f.summary for f in facts1)


def test_anti_spoiler_pack_auditor_cleans_leaks() -> None:
    from spoiler_lock.builder.pack_builder import AntiSpoilerPackAuditor
    from spoiler_lock.schemas import Entity, EpisodeFact, SpoilerPack, SpoilerTerm

    dirty_pack = SpoilerPack(
        pack_id="audit_demo",
        title="测试番",
        total_episodes=5,
        entities=[
            Entity(id="hero", name="主角", revealed_at_ep=1),
            Entity(id="boss", name="真凶路人", revealed_at_ep=4),
        ],
        facts=[
            EpisodeFact(
                id="f1",
                revealed_at_ep=1,
                entity_ids=["hero"],
                summary="第1集主角遇到了真凶路人，其实他是最终反派。",
            )
        ],
        spoiler_lexicon=[
            SpoilerTerm(term="最终反派", revealed_at_ep=5, category="identity")
        ],
    )
    cleaned, report = AntiSpoilerPackAuditor().audit_and_clean(dirty_pack)
    assert report.sanitized_count == 2
    assert "真凶路人" not in cleaned.facts[0].summary
    assert "最终反派" not in cleaned.facts[0].summary
