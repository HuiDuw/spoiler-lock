"""Validate the bundled season and genre snapshots without network access."""

import json
from pathlib import Path


def genre_coverage(assets: Path) -> dict:
    index = json.loads((assets / "anime_index.json").read_bytes())
    genres = json.loads((assets / "anime_genres.json").read_bytes())
    subjects = {row[0] for row in index["items"]}
    if not subjects or not index["sha256"] or genres["index_sha256"] != index["sha256"]:
        raise ValueError("题材索引与番表不匹配，请重新生成 anime_genres.json")
    allowed = {qid for group in genres["groups"].values() for qid in group}
    tagged, works = set(), set()
    for sid, work, tags in genres["items"]:
        if sid not in subjects or sid in tagged or work in works or not tags or not allowed.issuperset(tags):
            raise ValueError("题材索引存在重复、未知或无效的编号")
        tagged.add(sid)
        works.add(work)
    if not tagged:
        raise ValueError("题材索引为空")
    wikidata = len(tagged)
    for sid, labels in genres["supplement"]["items"]:
        if (sid not in subjects or sid in tagged or not labels or not isinstance(labels, list)
                or len(labels) != len(set(labels)) or not set(labels) <= genres["groups"].keys()):
            raise ValueError("题材补录存在重复、未知或无效的编号或标签")
        tagged.add(sid)
    return {
        "subjects": len(subjects),
        "tagged": len(tagged),
        "wikidata": wikidata,
        "supplemented": len(tagged) - wikidata,
        "groups": len(genres["groups"]),
        "percent": round(100 * len(tagged) / len(subjects), 1),
    }
