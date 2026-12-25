"""Episode-level fact counts are independent of terms, event rules and benchmark accuracy."""

import json

from typer.testing import CliRunner

from spoiler_lock.cli import app
from spoiler_lock.config import PROJECT_ROOT
from spoiler_lock.pack_coverage import coverage_totals, fact_episodes, missing_ranges
from spoiler_lock.schemas import SpoilerPack


def test_noncontiguous_fact_coverage():
    raw = json.loads((PROJECT_ROOT / "data/packs/steins_gate.json").read_bytes())
    pack = SpoilerPack.model_validate(raw)
    pack.facts = [pack.facts[0].model_copy(update={"revealed_at_ep": n}) for n in [3, 3, 5, 6, 8]]
    assert fact_episodes(pack) == {3, 5, 6, 8}
    assert missing_ranges(10, fact_episodes(pack)) == [[1, 2], [4, 4], [7, 7], [9, 10]]
    assert missing_ranges(3, {1, 2, 3}) == []
    assert missing_ranges(9999, set()) == [[1, 9999]]
    assert coverage_totals([])["percent"] == 0
    assert coverage_totals([(10, 4), (2, 2)]) == {
        "episodes": 12, "fact_episodes": 6, "percent": 50.0, "packs_with_facts_every_episode": 1,
    }


def test_coverage_matches_all_pack_files_and_cli_outputs():
    assets = PROJECT_ROOT / "extension/assets"
    registry = json.loads((assets / "registry.json").read_bytes())["packs"]
    counts = json.loads((assets / "pack_coverage.json").read_bytes())
    assert counts.keys() == {entry["sha256"] for entry in registry}
    assert all(isinstance(v, int) for v in counts.values())  # No episode IDs or spoiler text.
    runner = CliRunner()

    def run(*args):
        result = runner.invoke(app, [*args, "--json"])
        assert result.exit_code == 0, result.output
        return json.loads(result.stdout)

    listed = run("list-packs")
    assert listed["coverage"] == run("doctor")["coverage"] == run("benchmark", "--fast")["coverage"]
    gaps = run("list-packs", "--gaps")
    assert gaps["packs"] == [row for row in listed["packs"] if row["missing_fact_ranges"]]
    for entry in registry:
        folder = "data" if entry["builtin"] else "hub"
        raw = json.loads((PROJECT_ROOT / folder / "packs" / f"{entry['id']}.json").read_bytes())
        covered = {fact["revealed_at_ep"] for fact in raw["facts"]}
        row = next(r for r in listed["packs"] if r["pack_id"] == entry["id"])
        assert row["fact_episodes"] == counts[entry["sha256"]] == len(covered)
        missing = {n for start, end in row["missing_fact_ranges"] for n in range(start, end + 1)}
        assert missing == set(range(1, raw["total_episodes"] + 1)) - covered


def test_coverage_edge_boundaries():
    import pytest

    assert missing_ranges(0, set()) == []
    assert missing_ranges(-3, {1, 2}) == []
    assert missing_ranges(5, {-2, 0, 2, 6, 99}) == [[1, 1], [3, 5]]
    assert coverage_totals([(0, 0)]) == {
        "episodes": 0, "fact_episodes": 0, "percent": 0.0, "packs_with_facts_every_episode": 0,
    }
    for bad in [(-1, 0), (5, -1), (5, 6)]:
        with pytest.raises(ValueError, match="无效的覆盖统计"):
            coverage_totals([bad])
