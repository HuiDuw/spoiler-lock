"""Guard against incomplete pack revisions and accidental publication of author notes."""
import json

from fastapi.testclient import TestClient
from typer.testing import CliRunner

from spoiler_lock.cli import app
from spoiler_lock.config import PROJECT_ROOT, Settings
from spoiler_lock.pack_review import review_pack
from spoiler_lock.schemas import SpoilerPack
from spoiler_lock.server.app import create_app


DEEP = ["monster", "fullmetal_alchemist_brotherhood", "death_note"]


def test_review_priority_packs_and_episode_sources():
    files = [PROJECT_ROOT / "hub/packs" / (pid + ".json") for pid in DEEP]
    result = CliRunner().invoke(app, ["review-packs", "--json", "--strict", *map(str, files)])
    assert result.exit_code == 0, result.output
    report = json.loads(result.stdout)
    assert report["needs_review"] == 0 and report["checked"] == 3
    assert sum(row["fact_episodes"] for row in report["packs"]) == 175
    for path in files:
        pack = SpoilerPack.model_validate_json(path.read_bytes())
        for f in pack.facts:
            assert f.evidence.cue_ids == [f.revealed_at_ep]
            assert f.revealed_at_ms is None
        assert len(pack.events) >= 7
    all_rows = CliRunner().invoke(app, ["review-packs", "--json"])
    assert all_rows.exit_code == 0
    for row in json.loads(all_rows.stdout)["packs"]:
        assert not {"invariants", "future_reference", "public_description", "future_terms"} & row["counts"].keys(), row


def test_review_pointers_are_spoiler_free_and_read_only(tmp_path):
    pack = SpoilerPack.model_validate_json((PROJECT_ROOT / "hub/packs/monster.json").read_bytes())
    first, second = pack.facts[:2]
    first.summary = "第9集才出现的内容，图书馆起火！"
    second.summary = first.summary.replace("！", "")
    first.evidence = None
    pack.entities[0].aliases.append(pack.entities[1].aliases[0])
    pack.events[-1].groups[1].append(pack.events[-1].groups[0][0])
    before = pack.model_dump_json()
    report = review_pack(pack)
    assert {"duplicate_summary", "missing_source", "shared_alias", "overlapping_triggers",
            "possible_future_event", "future_reference"} <= report["counts"].keys()
    assert "/facts/0" in {issue["path"] for issue in report["issues"]}
    assert pack.model_dump_json() == before
    file = tmp_path / "local.json"
    file.write_text(before, encoding="utf8")
    result = CliRunner().invoke(app, ["review-packs", str(file), "--json", "--strict"])
    assert result.exit_code == 1 and json.loads(result.stdout)["needs_review"] == 1
    assert "图书馆" not in result.stdout and "约翰" not in result.stdout


def test_only_neutral_metadata_is_returned_to_viewers(tmp_path):
    data = json.loads((PROJECT_ROOT / "hub/packs/death_note.json").read_bytes())
    data["description"] = "作者内部说明包含未揭晓情节"
    (tmp_path / "death_note.json").write_text(json.dumps(data), encoding="utf8")
    with TestClient(create_app(Settings(db_path=str(tmp_path / "local.db"), packs_dir=str(tmp_path)))) as client:
        res = client.get("/api/packs")
        assert res.status_code == 200 and "作者内部说明" not in res.text
        assert res.json()[0]["total_episodes"] == 37
        for episode, visible in [(23, False), (24, True)]:
            result = client.post("/api/danmaku/filter", json={
                "pack_id": "death_note", "episode": episode, "items": [{"text": "十三日规则是假的"}],
            })
            assert result.json()["decisions"][0]["blocked"] is not visible
