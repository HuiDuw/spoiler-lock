"""Check the TV numbering, end-of-episode locks and never-revealed names in both engines."""
import asyncio
import json
import subprocess

import pytest
from fastapi import HTTPException

from spoiler_lock.builder.pack_builder import validate_pack_invariants
from spoiler_lock.config import PROJECT_ROOT
from spoiler_lock.danmaku.shield import DanmakuShield
from spoiler_lock.engine.guardrail import SpoilerGuardrail
from spoiler_lock.pack_review import review_pack
from spoiler_lock.schemas import DanmakuFilterRequest, SpoilerPack
from spoiler_lock.server.studio import _check_structure
from spoiler_lock.store.temporal_store import TemporalStore


CASES = [
    # pack, reveal episode, protected before completion, ordinary discussion at the same point
    ("madoka_magica", 10, "晓美焰反复重来", "晓美焰好帅"),
    ("re_zero", 3, "艾米莉亚", "银发少女好可爱"),
    ("re_zero", 6, "袭击昴的是蕾姆", "蕾姆好可爱"),
    ("re_zero", 9, "诅咒来自小狗", "这只小狗好可爱"),
    ("bocchi_the_rock", 8, "虹夏认出了吉他英雄", "波奇的吉他好听"),
    ("mygo_s1", 7, "为什么要演奏春日影", "爽世在听春日影"),
    ("oshinoko_s1", 1, "星野爱遇刺", "这集作画好看"),
    ("oshinoko_s1", 7, "黑川茜模仿星野爱", "黑川茜的演技真好"),
    ("chainsaw_man_s1", 10, "未来恶魔", "这集作画好棒"),
    ("chainsaw_man_s1", 11, "未来恶魔住进早川秋的右眼", "未来恶魔"),
    ("angel_beats", 5, "立华奏", "这个演奏好听"),
    ("angel_beats", 13, "音无的心脏", "天使的配音好听"),
    ("erased", 10, "八代老师就是凶手", "八代老师在教室"),
    ("link_click_s1", 11, "乔苓被附身", "乔苓的配音好听"),
    ("odd_taxi", 10, "三矢雪死了", "三矢雪的舞台"),
    ("odd_taxi", 11, "冒牌三矢雪", "小户川的车好看"),
    ("odd_taxi", 13, "人类视角", "小户川在开出租车"),
]


def load(pid):
    directory = "data" if pid in {"madoka_magica", "re_zero"} else "hub"
    return SpoilerPack.model_validate_json((PROJECT_ROOT / directory / "packs" / f"{pid}.json").read_bytes())


def node(script, rows):
    subprocess.run(["node", "-e", "const rows=JSON.parse(require('node:fs').readFileSync(0,'utf8'));\n" + script],
                   input=json.dumps(rows).encode(), cwd=PROJECT_ROOT, check=True)


def test_full_season_facts_and_two_engine_boundaries(tmp_path):
    store = TemporalStore(tmp_path / "editions.db")
    for pid in {row[0] for row in CASES}:
        pack = load(pid)
        assert not review_pack(pack)["issues"]
        assert {f.revealed_at_ep for f in pack.facts} == set(range(1, pack.total_episodes + 1))
        for row in [*pack.facts, *pack.events]:
            assert row.evidence.source.strip() and row.evidence.cue_ids == [row.revealed_at_ep]
            assert row.revealed_at_ms is None
        store.ingest_pack(pack)
        for episode in range(1, pack.total_episodes + 1):
            assert not store.get_facts_in_range(pid, episode, episode, 2_147_483_647)
            assert store.get_facts_in_range(pid, episode, episode)

    shield = DanmakuShield(store)
    checks = []
    for pid, ep, text, normal in CASES:
        for pos, expected in [(0, True), (2_147_483_647, True), (None, False)]:
            request = DanmakuFilterRequest(pack_id=pid, episode=ep, position_ms=pos,
                                            items=[{"text": text}, {"text": normal}])
            actual = asyncio.run(shield.filter_batch(request)).decisions
            assert [d.blocked for d in actual] == [expected, False], (pid, ep, pos, actual)
            checks.append([pid, ep, pos, text, normal, expected])
    node(r"""
      const assert = require("node:assert/strict"), fs = require("node:fs");
      const {StandaloneEngine} = require("./extension/textcnn_runtime");
      const {buildDossierSnapshot} = require("./extension/dossier_core");
      const packs = require("./extension/assets/packs_bundle.json");
      const engine = new StandaloneEngine();
      const data = fs.readFileSync("./extension/assets/textcnn_int8.bin");
      engine.loadModel(data.buffer.slice(data.byteOffset,data.byteOffset+data.byteLength),
        require("./extension/assets/textcnn_meta.json"));
      for (const [pid,ep,ms,text,normal,expected] of rows) {
        const p = packs[pid] ??= require(`./hub/packs/${pid}.json`);
        const results = engine.filterBatchStandalone(pid,ep,[{text},{text:normal}],packs,false,ms);
        assert.deepEqual(results.decisions.map(d=>d.blocked),[expected,false],JSON.stringify(results.decisions));
        const snap = buildDossierSnapshot(p,ep,ms);
        assert.equal(snap.facts.some(f=>f.revealed_at_ep===ep),!expected);
        if (expected) {
          assert.ok(!JSON.stringify(snap).includes(text),text);
          assert.ok(!engine.answerStandalone(pid,ep,text,packs,ms).answer.includes(text),text);
        }
      }
    """, checks)


def test_outside_edition_is_never_a_fact_or_a_future_episode(tmp_path):
    store = TemporalStore(tmp_path / "edition.db")
    shield = DanmakuShield(store)
    checks = []
    for pid in ("oshinoko_s1", "link_click_s1"):
        pack = load(pid)
        store.ingest_pack(pack)
        hidden = {t.term for t in pack.spoiler_lexicon if t.category == "outside_edition"}
        assert hidden
        for ep in (pack.total_episodes, pack.total_episodes + 1, 999):
            assert {t.term for t in store.get_future_spoiler_terms(pid, ep)} == hidden
            visible = store.get_graph_snapshot(pid, ep).model_dump_json()
            for word in hidden:
                assert word not in visible
                assert not any(word in f.summary for f in store.search_facts(pid, ep, word))
                safe, report = SpoilerGuardrail().audit(word, pid, ep, store)
                assert not report.passed and word not in safe and word not in str(report.violations)
                req = DanmakuFilterRequest(pack_id=pid, episode=ep, items=[{"text": word}])
                decision = asyncio.run(shield.filter_batch(req)).decisions[0]
                assert decision.blocked and decision.reason == "命中本版未揭晓信息"
                checks.append([pid, ep, word])
    node(r"""
      const assert = require("node:assert/strict");
      const {StandaloneEngine} = require("./extension/textcnn_runtime");
      const {buildDossierSnapshot} = require("./extension/dossier_core");
      const engine = new StandaloneEngine();
      for (const [pid,ep,word] of rows) {
        const pack = require(`./hub/packs/${pid}.json`), packs = {[pid]:pack};
        assert.ok(engine.getFutureTerms(pack,ep).some(t=>t.term===word));
        const d = engine.filterBatchStandalone(pid,ep,[{text:word}],packs).decisions[0];
        assert.ok(d.blocked && d.reason==="命中本版未揭晓信息");
        assert.ok(!JSON.stringify(buildDossierSnapshot(pack,ep)).includes(word));
        assert.ok(!engine.answerStandalone(pid,ep,word,packs).answer.includes(word));
        assert.ok(!engine.recapStandalone(pid,1,ep,packs).summary.includes(word));
      }
    """, checks)


def test_outside_edition_rejects_invalid_sentinels_and_collisions(tmp_path):
    store = TemporalStore(tmp_path / "invalid.db")
    pack = load("oshinoko_s1")
    _check_structure(pack)
    rows = []
    for change in ({"category": "plot"}, {"revealed_at_ms": 0}, {"entity_id": "aqua"},
                   {"revealed_at_ep": 11}, {"revealed_at_ep": 13}, {"term": "阿库亚"},
                   {"term": " ｍｅｍＣＨＯ "}, {"term": "三色应援棒"}, {"term": pack.title}):
        bad = pack.model_copy(deep=True)
        outside = bad.spoiler_lexicon.pop()
        assert outside.category == "outside_edition"
        bad.spoiler_lexicon.insert(0, outside.model_copy(update=change))
        assert validate_pack_invariants(bad)
        with pytest.raises(HTTPException):
            _check_structure(bad)
        with pytest.raises(ValueError):
            store.ingest_pack(bad)
        rows.append(bad.model_dump())
    node(r"""
      const validate = require("./extension/pack_validation");
      for (const pack of rows) require("node:assert/strict").throws(()=>validate(pack),/知识包无效/);
    """, rows)
