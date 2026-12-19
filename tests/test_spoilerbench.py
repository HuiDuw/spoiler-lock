import json
import asyncio

from eval.spoilerbench import Case, error_counts, evaluate, fixtures, ingest, load, save
from spoiler_lock.builder.pack_builder import parse_sources
from spoiler_lock.config import PROJECT_ROOT
from spoiler_lock.schemas import SpoilerPack
from spoiler_lock.server.studio import _evidence, _index


def test_error_counts_separate_wrong_agreement_from_accuracy():
    rows = [Case(work="sample", episode=1, label=label, text="private")
            for label in ("safe", "revealed", "critical", "blocked", "hint")]
    assert error_counts(rows, [False, True, False, True, False]) == {
        "safe": 2, "risky": 3, "false_positives": 1, "false_negatives": 2,
    }


def test_annotation_and_timing(tmp_path):
    source = tmp_path / "danmaku.xml"
    source.write_text('<i><d p="2.345,1,25,0,0,0,private,123">哈哈哈</d></i>', encoding="utf8")
    rows = ingest(source, "短片", "generic", 1)
    assert rows[0].position_ms == 2345 and not rows[0].label
    rows[0].label = "safe"
    target = tmp_path / "rows.json"
    save(target, rows)
    assert load(target) == rows and "private" not in target.read_text(encoding="utf8")
    report = asyncio.run(evaluate(rows, tmp_path / "bench.db"))
    assert report["by_work"]["import/短片"]["extension"]["safe_fpr"] == 0
    assert not report["mismatch_rows"]


def test_sample_pack_has_complete_citations(tmp_path):
    data = PROJECT_ROOT / "data"
    files = {p.name: p.read_text(encoding="utf8") for p in (data / "examples/tide_letters").glob("*.srt")}
    index = _index(parse_sources(files))
    pack = SpoilerPack.model_validate_json((data / "packs/tide_letters.json").read_bytes())
    assert set(index) == {(f.revealed_at_ep, c.source, c.number) for f in pack.facts for c in _evidence(f, index)}
    assert all(f.revealed_at_ms == f.evidence.end_ms is not None for f in pack.facts)
    report = asyncio.run(evaluate([r for r in fixtures() if r.work == pack.pack_id], tmp_path / "sample.db"))
    assert all(not m["errors"] for m in report["by_work"]["fixture/tide_letters"].values())
    bundle = json.loads((PROJECT_ROOT / "extension/assets/packs_bundle.json").read_bytes())
    assert bundle == {p.stem: json.loads(p.read_bytes()) for p in (data / "packs").glob("*.json")}
