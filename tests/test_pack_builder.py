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


def test_vtt_and_ass_drawing_and_dynamic_format_parsing() -> None:
    from spoiler_lock.builder.pack_builder import parse_ass, parse_vtt
    from spoiler_lock.builder.subtitles import clean_subtitle_text, parse_cues

    assert clean_subtitle_text("<c>A</c> &amp; &quot;B&quot;&nbsp;&lt;重要台词&gt;") == 'A & "B" <重要台词>'

    vtt_raw = """\ufeffWEBVTT - Demo Subtitles
Kind: captions
Language: zh-CN

NOTE 这是注释块，应当被跳过
包含多行说明

STYLE
::cue { color: white; }

00:01.200 --> 00:03.500 align:start position:20%
<v 冈伦>欢迎来到实验室<00:00:02.100>！

10
00:01:05.000 --> 00:01:08.250
<c.yellow>红莉栖</c>：注意时间线变化。
"""
    vtt_lines = parse_vtt(vtt_raw)
    assert vtt_lines == ["欢迎来到实验室！", "红莉栖：注意时间线变化。"]
    cues = parse_cues("EP01.vtt", vtt_raw)
    assert [c.number for c in cues] == [1, 10]
    assert cues[0].start_ms == 1200 and cues[0].end_ms == 3500
    assert cues[1].start_ms == 65000 and cues[1].end_ms == 68250

    ass_raw = """[Events]
Format: Start, End, Style, Text
Comment: 0:00:00.00,0:00:01.00,Default,内部备注不要进正片
Dialogue: 0:00:01.00,0:00:03.00,Sign,{\\p1}m 0 0 l 100 0 100 100{\\p0}
Dialogue: 0:00:04.00,0:00:06.50,Default,{\\pos(100,200)\\p1}m 0 0 l 20 20{\\p0}真由理：嘟嘟噜！
"""
    ass_lines = parse_ass(ass_raw)
    assert ass_lines == ["真由理：嘟嘟噜！"]
    ass_cues = parse_cues("EP02.ass", ass_raw)
    assert len(ass_cues) == 1
    assert ass_cues[0].text == "真由理：嘟嘟噜！"
    assert ass_cues[0].start_ms == 4000 and ass_cues[0].end_ms == 6500


def test_pack_builder_with_vtt_end_to_end(tmp_path: Path) -> None:
    sub_dir = tmp_path / "vtt_subs"
    sub_dir.mkdir()
    (sub_dir / "EP01.vtt").write_text(
        "WEBVTT\n\n00:05.000 --> 00:08.000\n<v 阿澈>阿澈望向海面，灯塔今天亮了。\n",
        encoding="utf-8",
    )
    (sub_dir / "EP02.ass").write_text(
        "[Events]\n"
        "Format: Start, End, Style, Text\n"
        "Dialogue: 0:00:10.00,0:00:14.00,Sign,{\\p1}m 0 0 l 50 50{\\p0}\n"
        "Dialogue: 0:00:15.00,0:00:18.50,Default,岚舟：原来如此，你就是接班人。\n",
        encoding="utf-8",
    )
    builder = PackBuilder()
    pack = builder.build_from_dir(
        input_dir=sub_dir,
        pack_id="vtt_tide_demo",
        title="潮汐VTT测试",
        mode="heuristic",
        character_hints=["阿澈", "岚舟"],
    )
    assert pack.total_episodes == 2
    assert len(pack.facts) == 2
    assert pack.facts[0].revealed_at_ms == 8000
    assert "m 0 0" not in pack.facts[1].summary

    store = TemporalStore(tmp_path / "vtt.db")
    store.ingest_pack(pack)
    snap1 = store.get_graph_snapshot("vtt_tide_demo", 1)
    assert {n.name for n in snap1.nodes} == {"阿澈"}


def test_validate_pack_invariants_catches_timeline_regressions() -> None:
    import importlib.util
    from spoiler_lock.config import PROJECT_ROOT
    from spoiler_lock.schemas import (
        Entity,
        EpisodeFact,
        Foreshadowing,
        SpoilerPack,
        SpoilerTerm,
        TemporalEdge,
    )

    spec = importlib.util.spec_from_file_location("validate_packs", PROJECT_ROOT / "scripts" / "validate_packs.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    validate_invariants = mod.validate_pack_invariants

    valid_pack = SpoilerPack(
        pack_id="inv_demo",
        title="不变量测试",
        total_episodes=3,
        entities=[
            Entity(id="a", name="甲", role_type="character", revealed_at_ep=1),
            Entity(id="b", name="乙", role_type="character", revealed_at_ep=2),
        ],
        edges=[TemporalEdge(id="e1", source="a", target="b", relation="同伴", valid_from_ep=2)],
        facts=[EpisodeFact(id="f1", revealed_at_ep=2, summary="甲与乙相遇", entity_ids=["a", "b"])],
        spoiler_lexicon=[SpoilerTerm(term="神秘代号", revealed_at_ep=3, entity_id="b", category="identity")],
        foreshadowings=[
            Foreshadowing(
                id="fs1",
                title="信物",
                planted_ep=1,
                planted_desc="神秘徽章",
                resolved_ep=3,
                resolved_desc="属于乙",
            )
        ],
    )
    assert validate_invariants(valid_pack, "valid") == []

    # 1. 事实引用尚未登场实体
    bad_fact = valid_pack.model_copy(
        update={"facts": [EpisodeFact(id="f_bad", revealed_at_ep=1, summary="剧透事实", entity_ids=["b"])]}
    )
    assert any("尚未登场" in err for err in validate_invariants(bad_fact))

    # 2. 关系边早于目标实体登场
    bad_edge = valid_pack.model_copy(
        update={"edges": [TemporalEdge(id="e_bad", source="a", target="b", relation="宿敌", valid_from_ep=1)]}
    )
    assert any("早于目标实体" in err for err in validate_invariants(bad_edge))

    # 3. 重复实体 ID
    dup_ent = valid_pack.model_copy(
        update={
            "entities": [
                Entity(id="a", name="甲", role_type="character", revealed_at_ep=1),
                Entity(id="a", name="甲二号", role_type="character", revealed_at_ep=2),
            ]
        }
    )
    assert any("重复 ID" in err for err in validate_invariants(dup_ent))

    # 4. 伏笔埋设晚于回收
    bad_fs = valid_pack.model_copy(
        update={
            "foreshadowings": [
                Foreshadowing(
                    id="fs_bad",
                    title="倒错",
                    planted_ep=3,
                    planted_desc="后埋",
                    resolved_ep=2,
                    resolved_desc="先收",
                )
            ]
        }
    )
    assert any("埋设时刻晚于回收" in err for err in validate_invariants(bad_fs))

    # 5. 词条超出总集数
    bad_term = valid_pack.model_copy(
        update={"spoiler_lexicon": [SpoilerTerm(term="超纲词", revealed_at_ep=5, category="plot")]}
    )
    assert any("超出总集数" in err for err in validate_invariants(bad_term))


def test_auditor_hyphen_ascii_boundary_and_cli_audit_invariants(tmp_path: Path) -> None:
    import json
    from typer.testing import CliRunner
    from spoiler_lock.builder.pack_builder import AntiSpoilerPackAuditor, validate_pack_invariants
    from spoiler_lock.cli import app as cli_app
    from spoiler_lock.schemas import Entity, EpisodeFact, SpoilerPack, SpoilerTerm

    pack = SpoilerPack(
        pack_id="aud_hyphen",
        title="边界脱敏测试",
        total_episodes=2,
        entities=[Entity(id="a", name="主角", role_type="character", revealed_at_ep=1)],
        facts=[
            EpisodeFact(
                id="f1",
                revealed_at_ep=1,
                summary="主角收到了 CD-MailX 系统通知，随后测试了 d-mail。",
                entity_ids=["a"],
            )
        ],
        spoiler_lexicon=[SpoilerTerm(term="D-Mail", revealed_at_ep=2, category="plot")],
    )
    assert validate_pack_invariants(pack) == []
    cleaned, rep = AntiSpoilerPackAuditor().audit_and_clean(pack.model_copy(deep=True))
    assert rep.sanitized_count == 1
    assert cleaned.facts[0].summary == "主角收到了 CD-MailX 系统通知，随后测试了 [未揭晓实体]。"

    # 验证 CLI `audit` 命令同步捕获时间轴倒挂不变量并退出非零
    bad_dir = tmp_path / "bad_packs"
    bad_dir.mkdir()
    bad_pack = SpoilerPack(
        pack_id="bad_cli_inv",
        title="CLI 不变量拦截测试",
        total_episodes=2,
        entities=[
            Entity(id="a", name="甲", role_type="character", revealed_at_ep=1),
            Entity(id="b", name="乙", role_type="character", revealed_at_ep=2),
        ],
        facts=[EpisodeFact(id="f1", revealed_at_ep=1, summary="甲单独行动", entity_ids=["b"])],
    )
    (bad_dir / "bad.json").write_text(json.dumps(bad_pack.model_dump(), ensure_ascii=False), encoding="utf-8")
    runner = CliRunner()
    res = runner.invoke(cli_app, ["audit", str(bad_dir), "--json"])
    assert res.exit_code != 0
    payload = json.loads(res.stdout)
    assert payload["ok"] is False
    assert any("尚未登场" in msg for msg in payload["packs"][0]["findings"])


def test_heuristic_builder_ascii_word_boundary_and_openai_url_guard() -> None:
    """验证离线字幕构建的 ASCII 词边界隔离与 OpenAI 模式 URL 协议安全检查。"""
    import pytest
    from spoiler_lock.builder.pack_builder import PackBuilder, parse_sources
    from spoiler_lock.config import Settings

    episodes = parse_sources({
        "EP01.srt": "1\n00:00:01,000 --> 00:00:03,000\n旁白：大家只说了一句 hello world。\n",
        "EP02.srt": "1\n00:00:05,000 --> 00:00:07,000\nL：我已经掌握关键线索。\n",
    })
    pack = PackBuilder().build(
        episodes,
        pack_id="ascii_hint_boundary",
        title="边界构建测试",
        mode="heuristic",
        character_hints=["L"],
    )
    assert len(pack.entities) == 1
    assert pack.entities[0].name == "L"
    assert pack.entities[0].revealed_at_ep == 2
    assert pack.facts[0].entity_ids == []
    assert pack.facts[1].entity_ids == [pack.entities[0].id]

    bad_builder = PackBuilder(Settings(api_base="file:///etc/passwd", api_key="k"))
    with pytest.raises(ValueError, match="无效的 AI API 地址"):
        bad_builder.build(episodes, pack_id="bad_url_pack", title="非法地址", mode="openai")


def test_auditor_invariants_and_heuristic_edge_cases(tmp_path: Path) -> None:
    """验证零宽/全角伪装审计、大小写最早时刻去重、启发式候选过滤与新增不变量校验。"""
    import pytest
    from spoiler_lock.builder.pack_builder import (
        AntiSpoilerPackAuditor,
        PackBuilder,
        load_episode_cues,
        parse_ass,
        parse_srt,
        validate_pack_invariants,
    )
    from spoiler_lock.builder.subtitles import Cue
    from spoiler_lock.schemas import (
        Entity,
        EpisodeFact,
        Evidence,
        Foreshadowing,
        PlotEvent,
        SpoilerPack,
        SpoilerTerm,
        TemporalEdge,
    )

    # 1. 兼容旧函数 parse_srt / parse_ass 支持 BOM、零宽字符、嵌套 ASS 标签与非 Events 段过滤
    assert parse_srt("\ufeff1\n0:00:01,5 --> 0:00:03,000\n<i>甲&amp;乙\u200b</i>\n") == ["甲&乙"]
    assert parse_ass(
        "\ufeff[V4+ Styles]\nDialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,跳过\n"
        "[Events]\nDialogue: 0,0:00:03.00,0:00:04.00,Default,,0,0,0,,{\\t(0,1,{\\alpha&HFF&})}正文"
    ) == ["正文"]

    # 2. Auditor：零宽/全角伪装拦截 + 大小写最早时刻去重 + (1,0) 可见实体不被重复词表误伤
    pack = SpoilerPack(
        pack_id="aud_zw_nfkc",
        title="审计边界测试",
        total_episodes=4,
        entities=[
            Entity(id="hero", name="主角", role_type="character", revealed_at_ep=1, revealed_at_ms=0),
            Entity(id="boss", name="真凶路人", role_type="character", revealed_at_ep=4),
        ],
        facts=[
            EpisodeFact(
                id="f1",
                revealed_at_ep=1,
                entity_ids=["hero"],
                summary="主角收到 CD-MailX，遇到真\u200b凶路人，并测试了 ｄ－ｍａｉｌ。",
            ),
            EpisodeFact(
                id="f2",
                revealed_at_ep=2,
                entity_ids=["hero"],
                summary="第2集 d-mail 已经正常揭晓。",
            ),
        ],
        spoiler_lexicon=[
            SpoilerTerm(term="主角", revealed_at_ep=3, category="identity"),
            SpoilerTerm(term="d-mail", revealed_at_ep=2, category="plot"),
            SpoilerTerm(term="D-Mail", revealed_at_ep=4, category="plot"),
        ],
    )
    cleaned, rep = AntiSpoilerPackAuditor().audit_and_clean(pack)
    assert rep.sanitized_count == 2
    assert "主角" in cleaned.facts[0].summary
    assert "CD-MailX" in cleaned.facts[0].summary
    assert "真凶路人" not in cleaned.facts[0].summary
    assert "ｄ－ｍａｉｌ" not in cleaned.facts[0].summary
    assert cleaned.facts[0].summary.endswith("遇到[未揭晓实体],并测试了 [未揭晓实体]。")
    assert cleaned.facts[1].summary == "第2集 d-mail 已经正常揭晓。"

    # 3. PackBuilder 候选过滤：拒绝时间数字、URL，并大小写去重 hints
    ep_cues = {
        1: (
            "EP01.srt",
            [
                Cue(1, "10:30 集合", 1000, 2000, "EP01.srt"),
                Cue(2, "https://example.com/a", 2500, 3500, "EP01.srt"),
                Cue(3, "阿澈：灯塔亮了。", 4000, 5000, "EP01.srt"),
            ],
        )
    }
    assert PackBuilder._infer_candidates(ep_cues, []) == ["阿澈"]
    assert PackBuilder._infer_candidates(ep_cues, ["Alice", "alice", " Bob\u200b "]) == ["Alice", "Bob"]

    # 4. validate_pack_invariants 新增边界检查
    bad_ev_pack = SpoilerPack(
        schema_version=2,
        pack_id="inv_extra",
        title="扩展不变量",
        total_episodes=3,
        entities=[
            Entity(id="a", name=" ", revealed_at_ep=1),
            Entity(id="b", name="乙", revealed_at_ep=2),
        ],
        edges=[TemporalEdge(id="e1", source="a", target="b", relation=" ", valid_from_ep=2)],
        facts=[
            EpisodeFact(
                id="f1",
                revealed_at_ep=1,
                revealed_at_ms=1000,
                entity_ids=["a"],
                summary=" ",
                evidence=Evidence(source="EP01.srt", cue_ids=[1, 1], start_ms=3000, end_ms=2000),
            )
        ],
        foreshadowings=[
            Foreshadowing(
                id="fs1",
                title="伏笔",
                planted_ep=1,
                resolved_ep=5,
                planted_desc="埋",
                resolved_desc="收",
            ),
            Foreshadowing(
                id="fs2",
                title="哨兵",
                planted_ep=1,
                resolved_ep=4,
                resolved_ms=500,
                planted_desc="埋",
                resolved_desc="",
            ),
        ],
        events=[
            PlotEvent(
                id="ev1",
                kind="plot",
                revealed_at_ep=1,
                groups=[["甲"], ["乙"]],
                entity_ids=["b"],
            )
        ],
    )
    errs = validate_pack_invariants(bad_ev_pack)
    assert any("名称为空" in e for e in errs)
    assert any("relation 为空" in e for e in errs)
    assert any("summary 为空" in e for e in errs)
    assert any("cue_ids 存在重复或负数" in e for e in errs)
    assert any("证据时间区间无效" in e for e in errs)
    assert any("早于字幕证据结束" in e for e in errs)
    assert any("哨兵上限" in e for e in errs)
    assert any("未回收哨兵不能绑定毫秒位置" in e for e in errs)
    assert any("事件 ev1 引用了尚未登场的实体 b" in e for e in errs)

    # 5. load_episode_cues 对非法 UTF-8 文件给出清晰 ValueError
    bad_dir = tmp_path / "bad_utf8"
    bad_dir.mkdir()
    (bad_dir / "EP01.srt").write_bytes(b"\xff\xfe\x80\x81")
    with pytest.raises(ValueError, match="不是有效的 UTF-8 文本"):
        load_episode_cues(bad_dir)

