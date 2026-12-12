"""Reconstruct local-only real comments from pinned sources and annotation indices."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys
import unicodedata
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from eval.spoilerbench import Case, fixtures, save

PRIVATE = ROOT / "eval/private/real"
INDEX = ROOT / "data/datasets/real_annotations.json"
MYGO = "https://huggingface.co/datasets/wybxc/mygo-danmaku/resolve/873d023060f46a6c835c66e2d6dac72e6c807020/data/"
JEV = "https://raw.githubusercontent.com/meetchen/jev-danmaku-filter/7ac0e31861d8f65ebb90902f5dfc0d829ab1bc20/scripts/verify-labeled.mjs"
FILES = {
    "mygo-train.parquet": (MYGO + "train-00000-of-00001.parquet",
                           "2b0ed988f38c89e32364c4e77a7c2ec803c3514b5af6d2135efb49d8acbf9cc4"),
    "mygo-test.parquet": (MYGO + "test-00000-of-00001.parquet",
                          "4d3fa14ab1a988c2021a71287ba4127c2c67f338504e96f3bd64744002ca23a4"),
    "verify.txt": (JEV, "04c49df7ac3f841d07013cc52847438a983d38c761b80d90b7c67ef8fbd362de"),
}
LABELS = {"s": "safe", "h": "hint", "c": "critical", "x": None}
CONTACT = re.compile(r"@|https?[:/]|www\.|微信|加群|qq群|群号|手机号|\d{6}", re.I)


def key(text):
    return re.sub(r"[\W_]", "", unicodedata.normalize("NFKC", text).lower())


def verify(name, raw):
    if name == "verify.txt":
        raw = raw.decode("utf-8-sig").replace("\r\n", "\n").strip().encode()
    if hashlib.sha256(raw).hexdigest() != FILES[name][1]:
        raise ValueError(f"Source checksum mismatch: {name}")


def sources(download):
    PRIVATE.mkdir(parents=True, exist_ok=True)
    for name, (url, _) in FILES.items():
        path = PRIVATE / name
        if not path.exists() and download:
            with urlopen(url, timeout=60) as response:
                raw = response.read(4_000_000)
            verify(name, raw)
            path.write_bytes(raw)
        if not path.is_file():
            raise FileNotFoundError(f"{path} missing. See training/README.md for --download.")
        verify(name, path.read_bytes())


def external():
    # Parse only literal labels as data. Never import or run the external script.
    body = (PRIVATE / "verify.txt").read_text(encoding="utf-8-sig")
    rows = [Case(work="白色巨塔", episode=0, text=text, label="blocked" if y == "1" else "safe")
            for text, y in re.findall(r"\['([^']+)',([01])\]", body)]
    if len(rows) != 29:
        raise ValueError("Unexpected external test set")
    return rows


def texts(split):
    import duckdb

    path = PRIVATE / f"mygo-{split}.parquet"
    with duckdb.connect() as db:
        return [r[0] for r in db.execute(
            "SELECT text FROM read_parquet(?, file_row_number=true) ORDER BY file_row_number",
            [str(path)]).fetchall()]


def reconstruct(spec, source, seen):
    selected = [(i, source[i]) for i in spec["indices"]]
    digest = hashlib.sha256(json.dumps(selected, ensure_ascii=False).encode()).hexdigest()
    if digest != spec["sha256"]:
        raise ValueError("Annotation index mismatch")
    rows = []
    for (_, text), label in zip(selected, spec["labels"], strict=True):
        k = key(text)
        if not k or k in seen or CONTACT.search(unicodedata.normalize("NFKC", text)):
            raise ValueError("Duplicate or potentially identifying row")
        seen.add(k)
        if LABELS[label]:
            rows.append(Case(work="MyGO", episode=0, text=text, label=LABELS[label]))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true", help="Fetch missing pinned public files")
    args = parser.parse_args()
    sources(args.download)
    index = json.loads(INDEX.read_bytes())
    test = external()
    seen = {key(r.text) for r in test + fixtures()}
    validation = texts("test")
    dev = reconstruct(index["dev"], validation, seen)
    held = reconstruct(index["held"], validation, seen)
    train = reconstruct(index["train"], texts("train"), seen)
    for split, rows in [("train", train), ("dev", dev), ("held", held), ("external", test)]:
        save(PRIVATE / f"{split}.json", rows)
        print(split, len(rows), dict(Counter(r.label for r in rows)))


if __name__ == "__main__":
    main()
