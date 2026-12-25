import json
import subprocess

import pytest

from spoiler_lock.builder.pack_builder import PackBuilder, parse_sources
from spoiler_lock.config import PROJECT_ROOT, Settings
from spoiler_lock.store.temporal_store import TemporalStore

SRT = "1\n00:00:01,000 --> 00:00:05,000\n小雨：下雨了。\n"
VALID = '{"facts":[{"summary":"下雨了","cue_ids":[1]}]}'


@pytest.mark.parametrize("reply", ["oops", "{}", '{"facts":[]}', VALID.replace("[1]", "[1,999]"),
                                    VALID.replace("[1]", "[999]")])
def test_no_partial_evidence_or_empty_pack(reply):
    builder = PackBuilder(llm_caller=lambda *_: reply)
    with pytest.raises(ValueError, match="EP01.srt 片段 1"):
        builder.build(parse_sources({"EP01.srt": SRT}), "demo", "示例", "openai", retries=0)
    assert not builder.actual_mode


def test_explicit_fallback_only():
    builder = PackBuilder(Settings(api_base="https://example.invalid/v1", api_key=""))
    data = parse_sources({"EP01.srt": SRT})
    with pytest.raises(ValueError, match="API_KEY"):
        builder.build(data, "demo", "示例", "openai")
    builder.build(data, "demo", "示例", "openai", allow_fallback=True)
    assert builder.actual_mode == "heuristic" and builder.warnings
    assert builder.coverage[1] == {"cues": 1, "cited": 1, "facts": 1}


def test_retry_resume_and_multisource(tmp_path):
    data = parse_sources({"EP01.srt": SRT, "EP01-b.srt": SRT.replace("小雨", "小风"),
                          "EP01.txt": "片尾才得知的结论"})
    calls = []

    def provider(_system, prompt):
        calls.append(prompt)
        if len(calls) == 1:
            raise RuntimeError("provider down")
        return VALID

    builder = PackBuilder(llm_caller=provider)
    for _ in range(2):
        pack = builder.build(data, "demo", "示例", "openai", checkpoint=tmp_path)
        assert len(calls) == 4
        assert {f.evidence.source for f in pack.facts} == {"EP01.srt", "EP01-b.srt", "EP01.txt"}
        assert all(f.evidence.cue_ids == [1] for f in pack.facts)
    pack = builder.build(data, "demo", "示例")
    assert next(f for f in pack.facts if f.evidence.source.endswith(".txt")).revealed_at_ms is None
    store = TemporalStore(tmp_path / "db")
    store.ingest_pack(pack)
    assert all("片尾" not in f.summary for f in store.search_facts("demo", 1, "片尾", position_ms=99999))


def test_audit_all_visible_surfaces(tmp_path):
    data = parse_sources({"EP01.srt": SRT + "2\n00:00:06,000 --> 00:00:09,000\n代号南星\n"})
    reply = {
        "entities": [{"name": n, "cue_ids": [1]} for n in ("小雨", "小风")],
        "facts": [{"summary": "下雨了", "tags": ["南星"], "cue_ids": [1]}],
        "edges": [{"source": "小雨", "target": "小风", "relation": "寻找南星", "cue_ids": [1]}],
        "foreshadowings": [{"key": "x", "action": "plant", "title": "南星", "desc": "南星是谁", "cue_ids": [1]}],
        "spoiler_terms": [{"term": "南星", "cue_ids": [2]}],
    }
    builder = PackBuilder(llm_caller=lambda *_: json.dumps(reply))
    pack = builder.build(data, "demo", "示例", "openai")
    assert builder.last_audit_report.sanitized_count == 4
    assert "南星" not in pack.facts[0].tags
    store = TemporalStore(tmp_path / "db")
    store.ingest_pack(pack)
    assert "南星" not in store.get_graph_snapshot("demo", 1, 5000).model_dump_json()


def test_extension_import_validation():
    subprocess.run(["node", "-e", """
    const validate = require('./extension/pack_validation');
    const assert = require('node:assert/strict');
    const packs = require('./extension/assets/packs_bundle.json');
    for (const p of Object.values(packs)) validate(p);
    for (const change of [
      p => p.pack_id = '__proto__', p => p.facts = [], p => p.entities = ['bad'],
      p => p.facts[0].revealed_at_ms = -1, p => p.facts[0].entity_ids = ['bad'],
      p => p.facts[0].evidence = {source:'a',cue_ids:[1],start_ms:9,end_ms:2},
      p => p.facts[0].summary = '圆神', p => p.foreshadowings[0].title = '圆神',
    ]) {
      const p = structuredClone(packs.madoka_magica);
      change(p);
      assert.throws(() => validate(p));
    }
    """], cwd=PROJECT_ROOT, check=True)


def test_extension_pack_validation_parity_and_boundaries():
    """校验全部 36 个知识包均通过 JS 校验器，并覆盖时间戳/控制字符/重复 ID/畸形事件等边界。"""
    subprocess.run(["node", "-e", """
    const fs = require('node:fs');
    const path = require('node:path');
    const assert = require('node:assert/strict');
    const validate = require('./extension/pack_validation');

    const loaded = [];
    for (const dir of ['hub/packs', 'data/packs']) {
      for (const file of fs.readdirSync(dir)) {
        if (!file.endsWith('.json')) continue;
        const pack = JSON.parse(fs.readFileSync(path.join(dir, file), 'utf8'));
        validate(pack);
        loaded.push(pack);
      }
    }
    assert.equal(loaded.length, 36);

    const base = loaded.find(p => p.pack_id === 'madoka_magica');
    const baseEventPack = {
      pack_id: 'event_demo',
      title: '事件测试',
      description: '含合法制表与换行\\t\\n',
      total_episodes: 3,
      schema_version: 2,
      entities: [
        { id: 'e1', name: '甲', role_type: 'character', revealed_at_ep: 1 },
        { id: 'e2', name: '乙', role_type: 'character', revealed_at_ep: 3 },
      ],
      facts: [{ id: 'f1', revealed_at_ep: 1, summary: '开场事件。' }],
      events: [{
        id: 'ev1',
        kind: 'plot',
        revealed_at_ep: 1,
        groups: [['甲'], ['出发']],
        entity_ids: ['e1'],
        evidence: { source: 'EP01.srt', cue_ids: [1], start_ms: 0, end_ms: 1000 },
      }],
    };
    validate(structuredClone(baseEventPack));
    // 省略 facts[0].entity_ids 时兼容补全为空数组；显式 null 则拒绝
    const omitted = structuredClone(baseEventPack);
    validate(omitted);
    assert.deepEqual(omitted.facts[0].entity_ids, []);

    for (const bad of [null, [], 'demo', 42]) {
      assert.throws(() => validate(bad));
    }

    const mutations = [
      p => p.total_episodes = Number.MAX_SAFE_INTEGER,
      p => p.description = 123,
      p => p.description = '坏\\u0000字符',
      p => p.title = '标题\\u202e覆写',
      p => p.aliases = [''],
      p => p.aliases = ['   '],
      p => p.aliases = ['好\\u0007坏'],
      p => p.entities = null,
      p => p.entities[0].role_type = 'god',
      p => p.entities[0].id = ' e1 ',
      p => p.entities.push({ id: 'e1 ', name: '重复', revealed_at_ep: 1 }),
      p => p.entities[0].aliases = [{ alias: '   ', revealed_at_ep: 1 }],
      p => p.entities[0].aliases = [{ alias: 'x\\u001f', revealed_at_ep: 1 }],
      p => p.spoiler_lexicon = [{ term: '空', revealed_at_ep: 1, category: 123 }],
      p => p.facts[0].revealed_at_ms = 2147483648,
      p => p.facts[0].revealed_at_ms = -5,
      p => p.facts[0].revealed_at_ms = 1.5,
      p => p.facts[0].revealed_at_ms = NaN,
      p => p.facts[0].revealed_at_ms = Infinity,
      p => p.facts[0].revealed_at_ms = '100',
      p => p.facts[0].tags = null,
      p => p.facts[0].entity_ids = null,
      p => p.facts[0].evidence = [],
      p => p.facts[0].evidence = { source: 'EP01.srt', cue_ids: [1e25] },
      p => p.facts[0].evidence = { source: 'EP01.srt', cue_ids: [1], start_ms: 0, end_ms: 2147483648 },
      p => p.edges = [{ id: 'ed1', source: 'e1', target: 'e1', relation: '同事', valid_from_ep: 1, evidence: false }],
      p => p.foreshadowings = [{ id: 'fs1', title: '伏笔', planted_ep: 1, resolved_ep: 2, planted_desc: '埋下', resolved_desc: 123 }],
      p => p.schema_version = 1,
      p => p.events[0].id = ' ev1 ',
      p => p.events[0].kind = null,
      p => p.events[0].groups = [['单组']],
      p => p.events[0].groups = [['甲'], ['']],
      p => p.events[0].groups = [['甲'], ['坏\\u2066词']],
      p => p.events[0].entity_ids = ['e2'], // 事件引用尚未登场实体
      p => p.events[0].revealed_at_ms = 500, // 早于 evidence.end_ms=1000
      p => { p.events[0].revealed_at_ms = 1000; p.events[0].evidence = null; },
      p => { p.events[0].evidence.cue_ids = [1, 1]; },
    ];
    for (const mutate of mutations) {
      const clone = structuredClone(baseEventPack);
      mutate(clone);
      assert.throws(() => validate(clone), mutate.toString());
    }
    // 确认 madoka_magica 也拒绝超大时间戳与控制字符
    const m1 = structuredClone(base);
    m1.facts[0].revealed_at_ms = 2147483648;
    assert.throws(() => validate(m1));
    const m2 = structuredClone(base);
    m2.facts[0].summary = '正常文本\\u0008控制符';
    assert.throws(() => validate(m2));
    """], cwd=PROJECT_ROOT, check=True)
