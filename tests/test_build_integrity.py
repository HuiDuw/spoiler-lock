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
