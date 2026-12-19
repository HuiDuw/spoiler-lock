"""Build a small, auditable genre index from a Wikidata SPARQL JSON result.

SELECT DISTINCT ?item ?bangumi ?genre WHERE {
  ?item wdt:P5732 ?bangumi ; wdt:P136 ?genre .
}

No title matching or online requests. Keep only IDs and approved broad labels.
"""
import argparse
import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path


ASSETS = Path(__file__).resolve().parents[1] / "extension" / "assets"
DEST = ASSETS / "anime_genres.json"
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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, help="SPARQL JSON results")
    data = build(parser.parse_args().snapshot.read_bytes(), json.loads((ASSETS / "anime_index.json").read_bytes()))
    DEST.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf8", newline="\n")
    print(len(data["items"]), "subjects,", DEST.stat().st_size, "bytes")
