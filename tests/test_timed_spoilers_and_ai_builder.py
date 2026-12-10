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
        # 故意混入捏造编号 999，以及在第15秒的早期事实里提前剧透了188秒才出现的“代号X”
        return json.dumps(
            {
                "entities": [
                    {"name": "主角", "aliases": [], "summary": "开场登场", "cue_ids": [1]},
                    {"name": "神秘人", "aliases": ["代号X"], "summary": "188秒揭露代号", "cue_ids": [2, 4]},
                ],
                "facts": [
                    {"summary": "开场时主角还没遇见代号X。", "tags": ["开场"], "entity_names": ["主角"], "cue_ids": [1]},
                    {"summary": "两分钟时主角追问神秘信件。", "tags": ["伏笔"], "entity_names": ["主角"], "cue_ids": [3, 999]},
                    {"summary": "这条完全捏造编号的幻觉应被丢弃。", "tags": ["幻觉"], "entity_names": ["主角"], "cue_ids": [999]},
                ],
                "edges": [
                    {"source": "主角", "target": "神秘人", "relation": "未来对话", "cue_ids": [2]}
                ],
                "foreshadowings": [
                    {"key": "letter", "action": "plant", "title": "神秘信件", "desc": "追问寄信人", "cue_ids": [3]},
                    {"key": "letter", "action": "resolve", "title": "神秘信件", "desc": "寄信人是未来的自己", "cue_ids": [4]},
                ],
                "spoiler_terms": [
                    {"term": "代号X", "category": "identity", "entity_name": "神秘人", "cue_ids": [4]}
                ],
            },
            ensure_ascii=False,
        )

    builder = PackBuilder(llm_caller=fake_llm)
    pack = builder.build_from_dir(
        input_dir=sub_dir,
        pack_id="ai_demo",
        title="AI测试番",
        mode="openai",
        character_hints=["主角", "神秘人"],
    )

    # 捏造 cue_ids=[999] 的第3条事实必须被丢弃，只保留2条真实溯源事实
    assert len(pack.facts) == 2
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
