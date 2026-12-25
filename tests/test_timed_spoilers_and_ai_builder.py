"""秒级防剧透时间轴、AI 字幕溯源构建器与浏览器端秒级/自定义知识包测试。"""

import asyncio
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from spoiler_lock.builder.pack_builder import AntiSpoilerPackAuditor, PackBuilder
from spoiler_lock.builder.subtitles import parse_cues, scenes
from spoiler_lock.config import PROJECT_ROOT, Settings
from spoiler_lock.danmaku.shield import DanmakuShield
from spoiler_lock.engine.qa_engine import AntiSpoilerQAEngine
from spoiler_lock.schemas import (
    DanmakuFilterRequest,
    DanmakuItem,
    Entity,
    EntityProfile,
    EpisodeFact,
    Foreshadowing,
    QARequest,
    SpoilerPack,
    SpoilerTerm,
    TemporalEdge,
)
from spoiler_lock.store.temporal_store import TemporalStore


def test_subtitles_parse_cues_and_scenes_preserve_tail() -> None:
    # 1. 无空行分隔的 SRT 也能正确切分并保留原始编号与片尾
    srt_compact = (
        "10\n00:00:01,000 --> 00:00:03,000\n<i>开场对白</i>\n"
        "11\n00:00:04,000 --> 00:00:06,500\n紧接下一句\n"
        "12\n00:01:30,000 --> 00:01:35,000\n片尾隐藏彩蛋\n"
    )
    cues = parse_cues("EP01.srt", srt_compact)
    assert [c.number for c in cues] == [10, 11, 12]
    assert cues[0].text == "开场对白"
    assert cues[2].end_ms == 95000

    chunks = list(scenes(cues, ai=False))
    assert len(chunks) == 2
    assert chunks[-1][-1].number == 12

    # 2. 重复字幕编号与结束早于开始报错
    with pytest.raises(ValueError):
        parse_cues("dup.srt", "1\n00:00:01,000 --> 00:00:02,000\nA\n1\n00:00:03,000 --> 00:00:04,000\nB\n")
    with pytest.raises(ValueError):
        parse_cues("bad.srt", "1\n00:00:05,000 --> 00:00:02,000\nA\n")


def test_subtitles_hardening_edge_cases() -> None:
    from spoiler_lock.builder.subtitles import clean_subtitle_text

    # 1. BOM、无尾换行、乱序时间轴、对白含 -->、上标数字与零宽/HTML 实体净化
    srt_edge = (
        "\ufeff\ufeff2\r\n"
        "00:00:10,000 --> 00:00:12,500\r\n"
        "路线\u200b选择：A --> B<br/>&#8203;&amp;&zwj; <i>结局</i>\r\n"
        "\r\n"
        "²\r\n"
        "00:00:02,000 --> 00:00:04,000\r\n"
        "前\u00ad置\u202e台词\u2028同一行"
    )
    srt_cues = parse_cues("edge.srt", srt_edge)
    assert [c.number for c in srt_cues] == [1, 2]
    assert srt_cues[0].start_ms == 2000 and srt_cues[0].text == "前置台词 同一行"
    # 上标数字 ² 不触发 int() 异常，仅作普通字符保留且自动编号为 1 不与 2 冲突
    assert srt_cues[1].start_ms == 10000 and srt_cues[1].text.startswith("路线选择：A --> B & 结局")

    # 2. 负时间戳在三种格式下均明确拒绝
    with pytest.raises(ValueError):
        parse_cues("neg.srt", "1\n-00:00:01,000 --> 00:00:02,000\n坏时间轴\n")
    with pytest.raises(ValueError):
        parse_cues("neg.srt", "1\n00:00:01,000 --> -00:00:02,000\n坏时间轴\n")
    with pytest.raises(ValueError):
        parse_cues("neg.ass", "Dialogue: 0,-0:00:01.00,0:00:02.00,Default,,0,0,0,,坏时间轴")
    with pytest.raises(ValueError):
        parse_cues("neg.vtt", "WEBVTT\n\n-00:01.000 --> 00:02.000\n坏时间轴")

    # 3. 嵌套 ASS {} 特效标签、\pbo 不误判为绘图模式、\p1\p0 同块切换、非 [Events] 段与 Comment 行
    ass_edge = (
        "\ufeff[V4+ Styles]\n"
        "Format: Start, End, Text\n"
        "Dialogue: 0:00:00.00,0:00:01.00,不应解析\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        "Comment: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,内部注释\n"
        "Dialogue: 0,0:00:08.00,0:00:09.00,Default,,0,0,0,,{\\t(0,100,{\\alpha&HFF&})\\pbo-5}后句台词\n"
        "Dialogue: 0,0:00:03.00,0:00:05.00,Default,,0,0,0,,{\\p1\\pos(0,0)}m 0 0 l 10 10{\\p1\\p0}前句台词"
    )
    ass_cues = parse_cues("edge.ass", ass_edge)
    assert [(c.start_ms, c.text) for c in ass_cues] == [(3000, "前句台词"), (8000, "后句台词")]
    assert clean_subtitle_text("{\\p1}m 0 0 l 50 50") == ""
    assert clean_subtitle_text("{\\b1}未闭合 {台词") == "未闭合 {台词"

    # 4. VTT 乱序、无尾换行、STYLE_01/REGION_A 标识符不被误删、实体编码零宽字符净化
    vtt_edge = (
        "\ufeffWEBVTT - Hardening\n\n"
        "STYLE\n::cue { color: red; }\n\n"
        "NOTE\n00:01.000 --> 00:02.000\n注释块里的时间轴\n\n"
        "STYLE_01\n00:09.000 --> 00:10.000\n第二句&#8203;&nbsp;台词\n\n"
        "REGION_A\n00:02.000 --> 00:04.000\n第一句\u200c台词"
    )
    vtt_cues = parse_cues("edge.vtt", vtt_edge)
    assert [(c.start_ms, c.text) for c in vtt_cues] == [(2000, "第一句台词"), (9000, "第二句 台词")]

    # 5. TXT 过滤纯零宽/控制符空行
    txt_cues = parse_cues("edge.txt", "\ufeff\u200b\n第一行正文\n\u200c\u200d\n")
    assert [c.text for c in txt_cues] == ["第一行正文"]


def test_second_level_end_to_end_qa_graph_and_danmaku(tmp_path: Path) -> None:
    pack = SpoilerPack(
        pack_id="timed_demo",
        title="秒级测试番",
        total_episodes=3,
        entities=[
            Entity(
                id="hero",
                name="主角",
                revealed_at_ep=1,
                revealed_at_ms=5000,
                profiles=[
                    EntityProfile(revealed_at_ep=1, revealed_at_ms=5000, summary="普通学生。"),
                    EntityProfile(revealed_at_ep=2, revealed_at_ms=120000, summary="第2集两分钟时觉醒异能。"),
                ],
            ),
            Entity(
                id="spy",
                name="黑衣卧底",
                revealed_at_ep=2,
                revealed_at_ms=120000,
                profiles=[EntityProfile(revealed_at_ep=2, revealed_at_ms=120000, summary="第2集两分钟才登场的卧底。")],
            ),
        ],
        edges=[
            TemporalEdge(
                id="e1",
                source="hero",
                target="spy",
                relation="两分钟时正面交锋",
                valid_from_ep=2,
                valid_from_ms=120000,
            )
        ],
        facts=[
            EpisodeFact(
                id="f1",
                revealed_at_ep=2,
                revealed_at_ms=30000,
                entity_ids=["hero"],
                summary="第2集第30秒主角在教室复习。",
            ),
            EpisodeFact(
                id="f2",
                revealed_at_ep=2,
                revealed_at_ms=120000,
                entity_ids=["hero", "spy"],
                summary="第2集第120秒黑衣卧底破窗而入暴露真实企图。",
            ),
        ],
        foreshadowings=[
            Foreshadowing(
                id="fs1",
                title="窗外黑影",
                planted_ep=2,
                planted_ms=25000,
                resolved_ep=2,
                resolved_ms=120000,
                planted_desc="第2集25秒窗外闪过黑影。",
                resolved_desc="120秒确认是黑衣卧底。",
            )
        ],
        spoiler_lexicon=[
            SpoilerTerm(term="黑衣卧底", revealed_at_ep=2, revealed_at_ms=120000, category="identity")
        ],
    )

    store = TemporalStore(tmp_path / "timed.db")
    store.ingest_pack(pack)

    # 1. 正在看第2集第45秒：看不到120秒才登场的“黑衣卧底”与伏笔真相
    snap_45s = store.get_graph_snapshot("timed_demo", 2, position_ms=45000)
    assert {n.id for n in snap_45s.nodes} == {"hero"}
    assert len(snap_45s.edges) == 0
    assert snap_45s.foreshadowings[0].status == "open"
    assert snap_45s.foreshadowings[0].resolved_desc is None

    # 2. 第2集第130秒：自动解锁“黑衣卧底”、关系边与伏笔真相
    snap_130s = store.get_graph_snapshot("timed_demo", 2, position_ms=130000)
    assert {n.id for n in snap_130s.nodes} == {"hero", "spy"}
    assert len(snap_130s.edges) == 1
    assert snap_130s.foreshadowings[0].status == "resolved"

    # 3. 问答与护栏按毫秒锁死
    settings = Settings(llm_mode="mock", db_path=str(tmp_path / "timed.db"))
    qa = AntiSpoilerQAEngine(store=store, settings=settings)
    r_45s = asyncio.run(qa.answer(QARequest(pack_id="timed_demo", episode=2, position_ms=45000, query="主角遇到谁了？")))
    assert "黑衣卧底" not in r_45s.answer
    assert "教室复习" in r_45s.answer

    r_130s = asyncio.run(qa.answer(QARequest(pack_id="timed_demo", episode=2, position_ms=130000, query="主角遇到谁了？")))
    assert "黑衣卧底" in r_130s.answer

    # 4. 弹幕在同一个分片内按各自的 video_time_sec 动态判定
    shield = DanmakuShield(store=store, settings=settings)
    dm_res = asyncio.run(
        shield.filter_batch(
            DanmakuFilterRequest(
                pack_id="timed_demo",
                episode=2,
                position_ms=45000,
                items=[
                    DanmakuItem(id="early", text="黑衣卧底终于来了！", video_time_sec=50.0),
                    DanmakuItem(id="late", text="黑衣卧底终于来了！", video_time_sec=130.0),
                ],
            )
        )
    )
    assert dm_res.decisions[0].blocked is True
    assert dm_res.decisions[1].blocked is False


def test_ai_builder_cue_grounding_and_auditor(tmp_path: Path) -> None:
    sub_dir = tmp_path / "ai_subs"
    sub_dir.mkdir()
    (sub_dir / "EP01.srt").write_text(
        "1\n00:00:10,000 --> 00:00:15,000\n主角：今天天气真好。\n"
        "2\n00:00:20,000 --> 00:00:25,000\n神秘人：其实我来自未来。\n"
        "3\n00:02:00,000 --> 00:02:05,000\n主角：那封信是谁寄的？\n"
        "4\n00:03:00,000 --> 00:03:08,000\n神秘人：真相揭晓，寄信人就是未来的你，代号X。\n",
        encoding="utf-8",
    )

    def fake_llm(_sys: str, _usr: str) -> str:
        # 模拟真实分场响应，不能引用其他场景的编号。
        if "[#1]" in _usr:
            return json.dumps({
                "entities": [{"name": "主角", "summary": "开场登场", "cue_ids": [1]},
                             {"name": "神秘人", "cue_ids": [2]}],
                "facts": [{"summary": "开场时主角还没遇见代号X。", "cue_ids": [1]}],
                "edges": [{"source": "主角", "target": "神秘人", "relation": "对话", "cue_ids": [2]}],
            })
        if "[#3]" in _usr:
            return json.dumps({
                "facts": [{"summary": "两分钟时主角追问神秘信件。", "cue_ids": [3]}],
                "foreshadowings": [{"key": "letter", "action": "plant", "title": "神秘信件",
                                    "desc": "追问寄信人", "cue_ids": [3]}],
            })
        return json.dumps({
            "facts": [{"summary": "信件的真相揭晓。", "cue_ids": [4]}],
            "foreshadowings": [{"key": "letter", "action": "resolve", "desc": "寄信人是未来的自己", "cue_ids": [4]}],
            "spoiler_terms": [{"term": "代号X", "category": "identity", "entity_name": "神秘人", "cue_ids": [4]}],
        })

    builder = PackBuilder(llm_caller=fake_llm)
    pack = builder.build_from_dir(
        input_dir=sub_dir,
        pack_id="ai_demo",
        title="AI测试番",
        mode="openai",
        character_hints=["主角", "神秘人"],
    )

    assert len(pack.facts) == 3
    assert pack.facts[-1].evidence.cue_ids == [4]
    assert pack.facts[0].revealed_at_ms == 15000
    assert pack.facts[0].evidence is not None
    assert pack.facts[0].evidence.cue_ids == [1]
    assert pack.facts[1].evidence is not None
    assert pack.facts[1].evidence.cue_ids == [3]
    assert pack.facts[1].revealed_at_ms == 125000

    # 第15秒的事实里提前泄露了第188秒才出现的“代号X”，应被二阶段毫秒级审计清洗
    assert "代号X" not in pack.facts[0].summary
    assert builder.last_audit_report is not None
    assert builder.last_audit_report.sanitized_count >= 1

    # 伏笔记录了准确的毫秒级埋设与回收时间
    assert len(pack.foreshadowings) == 1
    assert pack.foreshadowings[0].planted_ms == 125000
    assert pack.foreshadowings[0].resolved_ms == 188000


def test_browser_standalone_second_level_unlock(tmp_path: Path) -> None:
    node_bin = shutil.which("node")
    assert node_bin is not None
    runtime_path = (PROJECT_ROOT / "extension" / "textcnn_runtime.js").as_posix()
    bin_path = (PROJECT_ROOT / "extension" / "assets" / "textcnn_int8.bin").as_posix()
    meta_path = (PROJECT_ROOT / "extension" / "assets" / "textcnn_meta.json").as_posix()

    custom_bundle = {
        "custom_timed": {
            "pack_id": "custom_timed",
            "title": "自定义秒级番",
            "total_episodes": 2,
            "entities": [
                {
                    "id": "boss",
                    "name": "幕后黑手",
                    "revealed_at_ep": 1,
                    "revealed_at_ms": 90000,
                    "aliases": [],
                    "profiles": [{"revealed_at_ep": 1, "revealed_at_ms": 90000, "summary": "90秒才揭晓身份。"}],
                }
            ],
            "facts": [
                {"id": "cf1", "revealed_at_ep": 1, "revealed_at_ms": 30000, "entity_ids": [], "summary": "30秒主角在喝茶。"},
                {"id": "cf2", "revealed_at_ep": 1, "revealed_at_ms": 90000, "entity_ids": ["boss"], "summary": "90秒幕后黑手现身。"},
            ],
            "spoiler_lexicon": [
                {"term": "幕后黑手", "revealed_at_ep": 1, "revealed_at_ms": 90000, "category": "identity"}
            ],
        }
    }

    script = f"""
const fs = require('fs');
const assert = require('assert');
const {{ StandaloneEngine }} = require({json.dumps(runtime_path)});
const engine = new StandaloneEngine();
const binBuf = fs.readFileSync({json.dumps(bin_path)});
const meta = JSON.parse(fs.readFileSync({json.dumps(meta_path)}, 'utf8'));
engine.loadModel(binBuf.buffer.slice(binBuf.byteOffset, binBuf.byteOffset + binBuf.byteLength), meta);
const packs = {json.dumps(custom_bundle, ensure_ascii=False)};

const dmRes = engine.filterBatchStandalone('custom_timed', 1, [
  {{ id: 'd1', text: '幕后黑手终于登场了', video_time_sec: 40 }},
  {{ id: 'd2', text: '幕后黑手终于登场了', video_time_sec: 100 }}
], packs, false, 40000);
assert.strictEqual(dmRes.decisions[0].blocked, true);
assert.strictEqual(dmRes.decisions[1].blocked, false);

const qaEarly = engine.answerStandalone('custom_timed', 1, '幕后黑手是谁？', packs, 40000);
assert(!qaEarly.answer.includes('90秒幕后黑手现身'));

const qaLate = engine.answerStandalone('custom_timed', 1, '幕后黑手是谁？', packs, 100000);
assert(qaLate.answer.includes('90秒幕后黑手现身'));
console.log('STANDALONE_TIMED_OK');
"""
    proc = subprocess.run(
        [node_bin, "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    assert "STANDALONE_TIMED_OK" in proc.stdout
