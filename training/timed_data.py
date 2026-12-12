"""Rebuild the timed corpus locally. The public index contains no comment text."""
import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
import sys
import time
import unicodedata
from urllib.parse import quote
from urllib.request import urlopen
from urllib.error import HTTPError
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from training.real_data import CONTACT, LABELS, key
from spoiler_lock.danmaku.context import prior_indices

PRIVATE = ROOT / "eval/private/context"
INDEX = ROOT / "data/datasets/timed_annotations.json"
SOURCES = {
    "dream": "mzjj-coder/The-Story-of-the-Stone/74d33e4b4d1f396fe0c70e7b2566df7464a7b3a0/弹幕数据/hebing_data.csv",
    "fanren": "WK-Zhang886/fanren-data-analysis/01333326201d05ccb1946e6e3551dcf854e558c3/代码/Python/数据分析-项目/bilibili_danmaku.csv",
    "hacks": "vosmokesaji/newsub-hacks-bili-danmaku-archive/a523edc0d56ef9c70e5d9f06b15e037ae5487537/calibration/S01E{:02d}/aligned.xml",
}


def fetch(name, part, digest):
    url = "https://raw.githubusercontent.com/" + quote(SOURCES[name].format(part))
    for attempt in range(3):
        try:
            with urlopen(url, timeout=90) as response:
                raw = response.read(55_000_000)
            break
        except HTTPError as exc:
            if exc.code not in {429, 502, 503, 504} or attempt == 2:
                raise
            time.sleep(min(90, int(exc.headers.get("Retry-After", "20"))))
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError(f"Source drift: {name} #{part}")
    if name == "hacks":
        for row in ElementTree.fromstring(raw).iter("d"):
            yield [str(part), row.attrib["p"].split(",")[0], row.text]
    else:
        columns = ("期数", "发布时间", "弹幕内容") if name == "dream" else ("title", "time_sec", "text")
        for row in csv.DictReader(io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8-sig", newline="")):
            yield [row[k] for k in columns]


def source_rows(name, spec):
    for i, sha in enumerate(spec["sha256"], 1):
        yield from fetch(name, i, sha)


def windows(name, spec, rows):
    """Use original row offsets as keys and keep strictly preceding comments only."""
    targets = dict(zip(spec["indices"], spec["labels"], strict=True))
    if len(targets) != len(spec["indices"]) or min(targets) < 0:
        raise ValueError("Duplicate or negative offset")
    selected, groups = {}, {}
    for i, row in enumerate(rows):
        title, sec, text = row
        if i in targets:
            selected[i] = [i, *row]
        if not text or CONTACT.search(unicodedata.normalize("NFKC", text)):
            continue
        ms = int(float(sec) * 1000 + 0.5)
        if not 0 <= ms <= 2147483000:
            raise ValueError("Invalid playback time")
        groups.setdefault(title, []).append((i, ms, text))
    raw = json.dumps([selected[i] for i in targets], ensure_ascii=False).encode()
    if hashlib.sha256(raw).hexdigest() != spec["targets"]:
        raise ValueError("Incorrect target ordering")
    result = []
    for title, group in groups.items():
        for index, past in prior_indices([r[1] for r in group]):
            offset, ms, text = group[index]
            if offset not in targets or targets[offset] == "x":
                continue
            history = [[group[j][1], group[j][2]] for j in past]
            # Arc-local episode labels do not identify a global episode number.
            result.append(dict(work=name, title=title, episode=int(title) if title.isdigit() else 0,
                               ms=ms, text=text, label=LABELS[targets[offset]], history=history))
    if len(result) != len(targets) - spec["labels"].count("x"):
        raise ValueError("Missing or sensitive target")
    return result


def build(reader=source_rows):
    result = []
    seen = set()
    for name, spec in json.loads(INDEX.read_bytes()).items():
        rows = windows(name, spec, reader(name, spec))
        for row in rows:
            k = key(row["text"])
            if not k or k in seen:
                raise ValueError("Duplicate normalized target")
            seen.add(k)
        print(name, len(rows), "targets in", len({r["title"] for r in rows}), "episodes")
        result.extend(rows)
    PRIVATE.mkdir(parents=True, exist_ok=True)
    target = PRIVATE / "timed.json"
    target.write_text(json.dumps(result, ensure_ascii=False), encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", required=True, action="store_true", help="Fetch pinned CSV/XML in memory")
    parser.parse_args()
    build()
