"""Build an offline genre index from Wikidata and separately reviewed program guides.

SELECT DISTINCT ?item ?bangumi ?genre WHERE {
  ?item wdt:P5732 ?bangumi ; wdt:P136 ?genre .
}

No fuzzy matching or online requests. Keep only IDs and approved broad labels.
"""
import argparse
import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "extension" / "assets"
DEST = ASSETS / "anime_genres.json"
REVIEWS = ROOT / "data" / "catalog" / "genre_reviews.json"
GROUPS = {
    "奇幻": (15637301, 752321, 794912, 1188977, 98526245, 1080374, 132311, 326439),
    "科幻": (5366020, 174526, 904447, 1080374, 905770, 1077883, 468478, 24925),
    "冒险": (15712918, 56064758),
    "动作": (15637293, 343782),
    "机甲": (4292083,),
    "异世界": (53911753,),
    "喜剧": (15286013, 15712145, 15712927, 859369, 11298158, 7696995, 53094),
    "恋爱": (15637310, 15712145),
    "校园": (5366097,),
    "日常": (15428604, 2561438),
    "成长": (135684998,),
    "音乐": (116672077, 116672084),
    "运动": (2281511,),
    "悬疑": (15637305, 101240878, 142336013),
    "惊悚": (101240755, 12767035, 604725),
    "历史": (101240934, 629917),
    "剧情": (15637299, 15712927, 859369),
}
ALLOWED = {qid for ids in GROUPS.values() for qid in ids}


def entity(cell):
    match = re.fullmatch(r"https?://www\.wikidata\.org/entity/Q([1-9]\d{0,11})", cell.get("value", ""))
    if cell.get("type") != "uri" or not match:
        raise ValueError("Unexpected Wikidata entity")
    return int(match[1])


def build(raw, index):
    ids = {row[0] for row in index["items"]}
    by_id, by_item, genres = defaultdict(set), defaultdict(set), defaultdict(set)
    for row in json.loads(raw)["results"]["bindings"]:
        value = row["bangumi"]["value"]
        if row["bangumi"]["type"] != "literal" or not re.fullmatch(r"[1-9]\d{0,8}", value):
            continue
        sid, item = int(value), entity(row["item"])
        # Eliminate both directions of ambiguity before filtering the catalog or genres.
        by_item[item].add(sid)
        by_id[sid].add(item)
        if "/.well-known/genid/" in row["genre"]["value"]:  # Wikibase unknown value
            continue
        genre = entity(row["genre"])
        if genre in ALLOWED:
            genres[sid].add(genre)
    rows = []
    for sid in sorted(ids & genres.keys()):
        if len(by_id[sid]) != 1:
            continue
        item, = by_id[sid]
        if len(by_item[item]) == 1:
            rows.append([sid, item, sorted(genres[sid])])
    if not rows:
        raise ValueError("No usable genre links")
    return {
        "source": "Wikidata P5732/P136", "license": "CC0-1.0", "sha256": hashlib.sha256(raw).hexdigest(),
        "index_sha256": index["sha256"], "groups": GROUPS, "items": rows,
    }


def supplement(index, primary, reviews):
    """Require both a stable subject ID and an exact title for the reviewed edition."""
    titles = {row[0]: row[1] for row in index["items"]}
    known = {row[0] for row in primary["items"]}
    seen, rows = set(), []
    for review in reviews:
        if not isinstance(review, dict) or set(review) != {"id", "title", "source", "basis", "genres"}:
            raise ValueError("题材补录字段不完整或有额外字段")
        sid, tags = review["id"], review["genres"]
        if type(sid) is not int or sid in seen or review["title"] not in titles.get(sid, ()):
            raise ValueError(f"题材补录条目重复或版本不匹配：{sid}")
        seen.add(sid)
        if (not isinstance(tags, list) or not tags or any(not isinstance(g, str) or g not in GROUPS for g in tags)
                or len(tags) != len(set(tags))):
            raise ValueError(f"题材补录标签无效：{sid}")
        basis, source = review["basis"], review["source"]
        if not isinstance(basis, str) or not basis.strip() or len(basis) > 80:
            raise ValueError(f"题材补录缺少简短依据：{sid}")
        url = urlsplit(source) if isinstance(source, str) else None
        if (not url or url.scheme != "https" or not url.hostname or url.username is not None
                or url.password is not None or any(c.isspace() for c in source)):
            raise ValueError(f"题材补录来源地址无效：{sid}")
        # A later Wikidata snapshot may now cover this ID. Never merge or double count it.
        if sid not in known:
            rows.append([sid, [genre for genre in GROUPS if genre in tags]])
    return {"source": REVIEWS.relative_to(ROOT).as_posix(), "items": sorted(rows)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", nargs="?", type=Path, help="SPARQL JSON results, omit to reuse the bundled Wikidata rows")
    parser.add_argument("--check", action="store_true", help="Check the generated file without writing")
    args = parser.parse_args()
    index = json.loads((ASSETS / "anime_index.json").read_bytes())
    if args.snapshot:
        data = build(args.snapshot.read_bytes(), index)
    else:
        data = json.loads(DEST.read_bytes())
        if data["index_sha256"] != index["sha256"] or data["groups"] != {k: list(v) for k, v in GROUPS.items()}:
            raise SystemExit("番表或题材分组有变动，请提供 SPARQL JSON 重新构建")
    data["supplement"] = supplement(index, data, json.loads(REVIEWS.read_bytes()))
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"
    if args.check:
        if DEST.read_text(encoding="utf8") != text:
            raise SystemExit("题材索引已过期，请运行 python scripts/build_anime_genres.py")
    else:
        DEST.write_text(text, encoding="utf8", newline="\n")
    print(len(data["items"]), "Wikidata +", len(data["supplement"]["items"]), "supplemental,", DEST.stat().st_size, "bytes")
