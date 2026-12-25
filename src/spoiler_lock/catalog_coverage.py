"""Validate the bundled season and genre snapshots without network access."""

import json
from pathlib import Path


def genre_coverage(assets: Path) -> dict:
    index = json.loads((assets / "anime_index.json").read_bytes())
    genres = json.loads((assets / "anime_genres.json").read_bytes())
    if (not isinstance(index, dict) or not isinstance(genres, dict)
            or not isinstance(index.get("items"), list) or not isinstance(genres.get("groups"), dict)
            or not isinstance(genres.get("items"), list)):
        raise ValueError("题材索引与番表不匹配，请重新生成 anime_genres.json")
    raw_subjects = []
    for row in index["items"]:
        if not isinstance(row, list) or not row:
            raise ValueError("题材索引存在重复、未知或无效的编号")
        raw_subjects.append(row[0])
    subjects = set(raw_subjects)
    if len(subjects) != len(raw_subjects):
        raise ValueError("题材索引存在重复、未知或无效的编号")
    index_sha = index.get("sha256")
    if not subjects or not isinstance(index_sha, str) or not index_sha or genres.get("index_sha256") != index_sha:
        raise ValueError("题材索引与番表不匹配，请重新生成 anime_genres.json")
    groups = genres["groups"]
    if not groups or any(not isinstance(name, str) or not isinstance(qids, list) for name, qids in groups.items()):
        raise ValueError("题材索引存在重复、未知或无效的编号")
    try:
        allowed = {qid for group in groups.values() for qid in group}
    except TypeError as exc:
        raise ValueError("题材索引存在重复、未知或无效的编号") from exc
    tagged, works = set(), set()
    for entry in genres["items"]:
        if not isinstance(entry, list) or len(entry) != 3:
            raise ValueError("题材索引存在重复、未知或无效的编号")
        sid, work, tags = entry
        try:
            valid = (
                sid in subjects and sid not in tagged and work not in works
                and isinstance(tags, list) and bool(tags)
                and len(tags) == len(set(tags)) and allowed.issuperset(tags)
            )
        except TypeError as exc:
            raise ValueError("题材索引存在重复、未知或无效的编号") from exc
        if not valid:
            raise ValueError("题材索引存在重复、未知或无效的编号")
        tagged.add(sid)
        works.add(work)
    if not tagged:
        raise ValueError("题材索引为空")
    wikidata = len(tagged)
    supplement = genres.get("supplement")
    if not isinstance(supplement, dict) or not isinstance(supplement.get("items"), list):
        raise ValueError("题材补录存在重复、未知或无效的编号或标签")
    for entry in supplement["items"]:
        if not isinstance(entry, list) or len(entry) != 2:
            raise ValueError("题材补录存在重复、未知或无效的编号或标签")
        sid, labels = entry
        if (sid not in subjects or sid in tagged or not isinstance(labels, list) or not labels
                or any(not isinstance(label, str) for label in labels)
                or len(labels) != len(set(labels)) or not set(labels) <= groups.keys()):
            raise ValueError("题材补录存在重复、未知或无效的编号或标签")
        tagged.add(sid)
    return {
        "subjects": len(subjects),
        "tagged": len(tagged),
        "wikidata": wikidata,
        "supplemented": len(tagged) - wikidata,
        "groups": len(groups),
        "percent": round(100 * len(tagged) / len(subjects), 1),
    }
