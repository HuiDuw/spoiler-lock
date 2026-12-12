"""Build the bundled title index from bangumi-data's dist/data.json (CC BY 4.0)."""

import argparse
import hashlib
import json
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

DEST = Path(__file__).resolve().parents[1] / "extension" / "assets" / "anime_index.json"


def clean(name):
    return "".join(c for c in name if unicodedata.category(c) not in ("Cc", "Cf")).strip()[:120].strip()


def moment(value):
    if not value:
        return ""
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")


def build(raw):
    rows = {}
    for item in json.loads(raw)["items"]:
        if item["type"] not in ("tv", "web"):
            continue
        sites = {s["site"]: str(s["id"]) for s in item["sites"]
                 if re.fullmatch("[1-9][0-9]{0,8}", str(s.get("id", ""))) and not s.get("url")}
        if "bangumi" not in sites:
            continue
        sid = int(sites["bangumi"])
        names = item.get("titleTranslate", {})
        titles = [*names.get("zh-Hans", []), item["title"], *names.get("zh-Hant", []), *names.get("en", [])]
        aliases = list(dict.fromkeys(name for t in titles if (name := clean(t))))
        if not aliases:
            continue
        weekly = re.fullmatch(r"R/([^/]+)/P7D", item.get("broadcast", ""))
        start = moment(item.get("begin"))
        # These refer to the original broadcast, not to availability on a streaming platform.
        if sid in rows:
            rows[sid][1] = list(dict.fromkeys(rows[sid][1] + aliases))
            continue
        rows[sid] = [sid, aliases, start[:10], int(sites.get("bilibili", 0)),
                     moment(weekly[1]) if weekly else "", moment(item.get("end"))[:10]]
    return {"source": "bangumi-data", "license": "CC BY 4.0",
            "sha256": hashlib.sha256(raw).hexdigest(),
            "items": sorted(rows.values(), key=lambda r: (r[2], r[0]), reverse=True)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    args = parser.parse_args()
    data = build(args.snapshot.read_bytes())
    if not data["items"]:
        raise ValueError("No usable series")
    DEST.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8", newline="\n")
    print(len(data["items"]), "series", DEST.stat().st_size, "bytes")
