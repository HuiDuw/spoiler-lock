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

DEST = Path(__file__).resolve().parents[1] / "extension" / "assets" / "anime_index.json"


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


def build(raw):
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
    return {
        "source": "bangumi-data",
        "license": "CC BY 4.0",
        "sha256": hashlib.sha256(raw_bytes).hexdigest(),
        "items": sorted(rows.values(), key=lambda r: (r[2], r[0]), reverse=True),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--check", action="store_true", help="Compare the snapshot with the bundled index without writing")
    args = parser.parse_args()
    try:
        data = build(args.snapshot.read_bytes())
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
