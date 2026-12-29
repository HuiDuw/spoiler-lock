"""Build the bundled title index from bangumi-data's dist/data.json (CC BY 4.0)."""

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "extension" / "assets" / "anime_index.json"
REVIEWS = ROOT / "data" / "catalog" / "schedule_reviews.json"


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


def clean(name):
    if not isinstance(name, str):
        return ""
    return "".join(c for c in name if unicodedata.category(c) not in ("Cc", "Cf")).strip()[:120].strip()


def moment(value):
    if not value or not isinstance(value, str):
        return ""
    iso_text = f"{value[:-1]}+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(iso_text)
    except ValueError as exc:
        raise ValueError(f"非法时间戳格式: {value!r}") from exc
    # 不带时区偏移的日期或墙上时间不得继承构建机本地时区
    if parsed.tzinfo is None:
        return parsed.date().isoformat()
    return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")


def _list_of_strings(mapping: dict, key: str) -> list[str]:
    val = mapping.get(key)
    return val if isinstance(val, list) else []


def reviewed_schedules(rows, reviews):
    """Apply corrections only to the exact edition and original pair of UTC timestamps."""
    if not isinstance(reviews, list):
        raise ValueError("放送核对清单必须是列表")
    changes = {}
    for review in reviews:
        if not isinstance(review, dict) or set(review) != {
            "id", "title", "previous", "premiere", "weekly", "basis", "source"
        }:
            raise ValueError("放送核对字段不完整或有额外字段")
        sid, previous = review["id"], review["previous"]
        if type(sid) is not int or sid in changes or sid not in rows or review["title"] not in rows[sid][1]:
            raise ValueError(f"放送核对条目重复或版本不匹配：{sid}")
        source, basis = review["source"], review["basis"]
        url = urlsplit(source) if isinstance(source, str) else None
        if (not isinstance(basis, str) or not basis.strip() or len(basis) > 120
                or not url or url.scheme != "https" or not url.hostname
                or url.username is not None or url.password is not None
                or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in source)):
            raise ValueError(f"放送核对缺少依据或来源无效：{sid}")
        row = rows[sid]
        original = row[2] + "T" + row[6] + "Z" if len(row) == 7 else row[2]
        if previous != [original, row[4]]:
            raise ValueError(f"放送来源已变化，请重新核对或移除旧修正：{sid}")
        premiere, weekly = review["premiere"], review["weekly"]
        for stamp in [premiere] if weekly == "" else [premiere, weekly]:
            if (not isinstance(stamp, str) or not re.fullmatch(r"(19|20)\d\d-\d\d-\d\dT\d\d:\d\dZ", stamp)
                    or moment(stamp) != stamp):
                raise ValueError(f"放送核对需要精确的 UTC 时间：{sid}")
        if (weekly and weekly < premiere) or (row[5] and (weekly or premiere)[:10] > row[5]):
            raise ValueError(f"首播、周播与结束日期顺序异常：{sid}")
        if previous == [premiere, weekly]:
            raise ValueError(f"来源已一致，请移除冗余放送修正：{sid}")
        corrected = [sid, row[1], premiere[:10], row[3], weekly, row[5], premiere[11:16]]
        if not weekly:
            corrected.append("once")  # A verified special, distinct from a missing broadcast time.
        changes[sid] = corrected
    return {**rows, **changes}


def build(raw, reviews=None):
    if not isinstance(raw, (bytes, bytearray)):
        raise ValueError("bangumi-data 快照输入必须是 bytes")
    raw_bytes = bytes(raw)
    try:
        payload = json.loads(raw_bytes)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"bangumi-data 快照不是合法 UTF-8 JSON: {exc}") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        raise ValueError("bangumi-data 快照缺少 items 列表")

    rows = {}
    for item in payload["items"]:
        if not isinstance(item, dict) or item.get("type") not in ("tv", "web"):
            continue
        raw_sites = item.get("sites")
        if not isinstance(raw_sites, list):
            continue
        sites = {}
        for s in raw_sites:
            if not isinstance(s, dict) or not isinstance(s.get("site"), str) or s.get("url"):
                continue
            sid_text = str(s.get("id", ""))
            if re.fullmatch(r"[1-9][0-9]{0,8}", sid_text):
                sites.setdefault(s["site"], sid_text)
        if "bangumi" not in sites:
            continue
        sid = int(sites["bangumi"])
        raw_names = item.get("titleTranslate")
        names = raw_names if isinstance(raw_names, dict) else {}
        main_title = item.get("title") if isinstance(item.get("title"), str) else ""
        titles = [
            *_list_of_strings(names, "zh-Hans"),
            main_title,
            *_list_of_strings(names, "zh-Hant"),
            *_list_of_strings(names, "en"),
        ]
        aliases = list(dict.fromkeys(name for t in titles if (name := clean(t))))
        if not aliases:
            continue
        broadcast = item.get("broadcast") if isinstance(item.get("broadcast"), str) else ""
        weekly = re.fullmatch(r"R/([^/]+)/P7D", broadcast)
        first_week = moment(weekly[1]) if weekly else ""
        weekly_str = first_week if "T" in first_week else ""
        start = moment(item.get("begin"))
        end_str = moment(item.get("end"))[:10]
        bili_id = int(sites.get("bilibili", 0))
        # 以下时间对应原始首播，而非流媒体平台上线时间
        if sid in rows:
            existing = rows[sid]
            existing[1] = list(dict.fromkeys(existing[1] + aliases))
            if not existing[2] and start:
                existing[2] = start[:10]
                if "T" in start and len(existing) == 6:
                    existing.append(start[11:16])
            if not existing[3] and bili_id:
                existing[3] = bili_id
            if not existing[4] and weekly_str:
                existing[4] = weekly_str
            if not existing[5] and end_str:
                existing[5] = end_str
            continue
        rows[sid] = [sid, aliases, start[:10], bili_id, weekly_str, end_str]
        # 可选的 UTC 首播钟点（用于第 3 列），番剧后续可能更改每周档期
        if "T" in start:
            rows[sid].append(start[11:16])
    if reviews is not None:
        rows = reviewed_schedules(rows, reviews)
    return {
        "source": "bangumi-data",
        "license": "CC BY 4.0",
        "sha256": hashlib.sha256(raw_bytes).hexdigest(),
        "items": sorted(rows.values(), key=lambda r: (r[2], r[0]), reverse=True),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--reviews", type=Path, default=REVIEWS, help="Reviewed schedule corrections for this snapshot")
    parser.add_argument("--check", action="store_true", help="Compare the snapshot with the bundled index without writing")
    args = parser.parse_args()
    try:
        reviews = json.loads(args.reviews.read_bytes())
        if not isinstance(reviews, list):
            raise ValueError("放送核对清单必须是列表")
        data = build(args.snapshot.read_bytes(), reviews)
        if not data["items"]:
            raise ValueError("No usable series")
        text = json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"
        if args.check:
            if not DEST.exists() or DEST.read_text(encoding="utf-8") != text:
                raise ValueError("番表与快照不一致，请核对来源后重新生成 anime_index.json")
        else:
            _atomic_write_text(DEST, text)
    except (OSError, ValueError) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    print(len(data["items"]), "series", DEST.stat().st_size, "bytes")
