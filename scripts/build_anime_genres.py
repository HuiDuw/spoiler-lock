"""Build an offline genre index from Wikidata and separately reviewed program guides.

SELECT DISTINCT ?item ?bangumi ?genre WHERE {
  ?item wdt:P5732 ?bangumi ; wdt:P136 ?genre .
}

No fuzzy matching or online requests. Keep only IDs and approved broad labels.
"""
import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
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
    "美食": (11080558,),
    "成长": (135684998,),
    "音乐": (116672077, 116672084),
    "运动": (2281511,),
    "悬疑": (15637305, 101240878, 142336013),
    "惊悚": (101240755, 12767035, 604725),
    "历史": (101240934, 629917),
    "剧情": (15637299, 15712927, 859369),
}
ALLOWED = {qid for ids in GROUPS.values() for qid in ids}


def _read_json_bytes(raw: bytes, label: str, expected_type: type):
    try:
        data = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{label} 不是合法 UTF-8 JSON: {exc}") from exc
    if not isinstance(data, expected_type):
        raise ValueError(f"{label} 顶层 JSON 必须是 {expected_type.__name__}，实际为 {type(data).__name__}")
    return data


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        tmp_path.write_text(text, encoding="utf-8", newline="\n")
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def entity(cell):
    if not isinstance(cell, dict):
        raise ValueError("Unexpected Wikidata entity")
    value = cell.get("value", "")
    if not isinstance(value, str):
        raise ValueError("Unexpected Wikidata entity")
    match = re.fullmatch(r"https?://www\.wikidata\.org/entity/Q([1-9]\d{0,11})", value)
    if cell.get("type") != "uri" or not match:
        raise ValueError("Unexpected Wikidata entity")
    return int(match[1])


def build(raw, index):
    if not isinstance(raw, (bytes, bytearray)):
        raise ValueError("SPARQL 快照输入必须是 bytes")
    if not isinstance(index, dict) or not isinstance(index.get("items"), list) or not isinstance(index.get("sha256"), str):
        raise ValueError("anime_index 数据结构无效")
    payload = _read_json_bytes(bytes(raw), "SPARQL 快照", dict)
    results = payload.get("results")
    bindings = results.get("bindings") if isinstance(results, dict) else None
    if not isinstance(bindings, list):
        raise ValueError("SPARQL 快照缺少 results.bindings 列表")

    ids = {row[0] for row in index["items"] if isinstance(row, list) and row and type(row[0]) is int}
    by_id, by_item, genres = defaultdict(set), defaultdict(set), defaultdict(set)
    for row in bindings:
        if not isinstance(row, dict):
            raise ValueError("SPARQL binding 行必须是对象")
        bgm_cell = row.get("bangumi")
        item_cell = row.get("item")
        genre_cell = row.get("genre")
        if not isinstance(bgm_cell, dict) or not isinstance(genre_cell, dict):
            raise ValueError("SPARQL binding 缺少 bangumi 或 genre 字段")
        value = bgm_cell.get("value")
        if bgm_cell.get("type") != "literal" or not isinstance(value, str) or not re.fullmatch(r"[1-9]\d{0,8}", value):
            continue
        sid, item = int(value), entity(item_cell)
        # 在过滤番表与题材前先消除双向歧义映射
        by_item[item].add(sid)
        by_id[sid].add(item)
        genre_val = genre_cell.get("value")
        if isinstance(genre_val, str) and "/.well-known/genid/" in genre_val:  # Wikibase unknown value
            continue
        genre = entity(genre_cell)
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
        "source": "Wikidata P5732/P136", "license": "CC0-1.0", "sha256": hashlib.sha256(bytes(raw)).hexdigest(),
        "index_sha256": index["sha256"], "groups": GROUPS, "items": rows,
    }


def supplement(index, primary, reviews):
    """Require both a stable subject ID and an exact title for the reviewed edition."""
    if not isinstance(index, dict) or not isinstance(index.get("items"), list):
        raise ValueError("anime_index 数据结构无效")
    if not isinstance(primary, dict) or not isinstance(primary.get("items"), list):
        raise ValueError("主题材索引数据结构无效")
    if not isinstance(reviews, list):
        raise ValueError("题材补录文件必须是列表")
    titles = {row[0]: row[1] for row in index["items"] if isinstance(row, list) and len(row) >= 2}
    known = {row[0] for row in primary["items"] if isinstance(row, list) and row}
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
                or url.password is not None or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in source)):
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
    try:
        index = _read_json_bytes((ASSETS / "anime_index.json").read_bytes(), "anime_index.json", dict)
        if args.snapshot:
            data = build(args.snapshot.read_bytes(), index)
        else:
            if not DEST.exists():
                raise ValueError(f"未找到现有题材索引文件: {DEST}，请提供 SPARQL JSON 重新构建")
            data = _read_json_bytes(DEST.read_bytes(), DEST.name, dict)
            if data.get("index_sha256") != index.get("sha256") or data.get("groups") != {k: list(v) for k, v in GROUPS.items()}:
                raise ValueError("番表或题材分组有变动，请提供 SPARQL JSON 重新构建")
        data["supplement"] = supplement(index, data, _read_json_bytes(REVIEWS.read_bytes(), REVIEWS.name, list))
        text = json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"
        if args.check:
            if not DEST.exists() or DEST.read_text(encoding="utf-8") != text:
                raise ValueError("题材索引已过期，请运行 python scripts/build_anime_genres.py")
        else:
            _atomic_write_text(DEST, text)
    except (OSError, ValueError) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    print(len(data["items"]), "Wikidata +", len(data["supplement"]["items"]), "supplemental,", DEST.stat().st_size, "bytes")
