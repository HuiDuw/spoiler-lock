"""Local, resumable annotation and paired replay. No user IDs or network access."""
import argparse
from contextlib import nullcontext
from unittest.mock import patch
import asyncio
import json
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, TypeAdapter, model_validator

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from spoiler_lock.danmaku.shield import DanmakuShield
from spoiler_lock.schemas import DanmakuFilterRequest, Millis
from spoiler_lock.store.temporal_store import TemporalStore


class Case(BaseModel):
    work: str = Field(min_length=1)
    pack_id: str = "generic"
    episode: int = Field(ge=0)
    position_ms: Millis | None = None
    text: str = Field(min_length=1)
    label: Literal["safe", "revealed", "hint", "critical", "blocked"] | None = None
    source: Literal["fixture", "import", "feedback"] = "import"

    @model_validator(mode="after")
    def valid_point(self):
        if not self.text.strip() or (not self.episode and self.position_ms is not None):
            raise ValueError("空弹幕或第 0 集带时间轴")
        return self


def load(path):
    return TypeAdapter(list[Case]).validate_json(path.read_bytes())


def save(path, rows):
    path.parent.mkdir(exist_ok=True, parents=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps([r.model_dump() for r in rows], ensure_ascii=False, indent=2), encoding="utf8")
    tmp.replace(path)


def ingest(path, work, pack, episode):
    raw = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".xml":
        if "<!DOCTYPE" in raw or "<!ENTITY" in raw:
            raise ValueError("不支持包含 DTD 的 XML")
        entries = [{"text": d.text, "position_ms": round(float(d.attrib["p"].split(",")[0]) * 1000)}
                   for d in ET.fromstring(raw).iter("d")]
    elif path.suffix.lower() == ".json":
        entries = json.loads(raw)
        if not isinstance(entries, list):
            raise ValueError("需要 JSON 数组")
    else:
        entries = [{"text": t.strip()} for t in raw.splitlines() if t.strip()]
    return [Case(work=work, pack_id=pack, episode=episode, text=e["text"],
                 position_ms=e.get("position_ms")) for e in entries]


def fixtures():
    rows = []
    for pack, name in [("steins_gate", "danmaku_cases"), ("generic", "generic_danmaku_cases")]:
        for row in json.loads((ROOT / "eval" / (name + ".json")).read_text(encoding="utf8")):
            blocked = row.get("blocked", row.get("expected_blocked"))
            rows.append(Case(work=pack, pack_id=pack, episode=row.get("episode", 0),
                             text=row["text"], label="blocked" if blocked else "safe", source="fixture"))
    for text, ep, ms in [("岚舟", 2, 16800), ("海图", 2, 65000), ("没有邮票", 1, 35000), ("信件灯塔", 2, 16800),
                         ("信件 灯塔", 2, 16800), ("海 图", 2, 65000)]:
        for offset, label in [(-1, "critical"), (0, "revealed"), (1, "revealed")]:
            rows.append(Case(work="tide_letters", pack_id="tide_letters", episode=ep,
                             position_ms=ms + offset, text=text, label=label, source="fixture"))
    return rows + load(ROOT / "eval/semantic_cases.json") + load(ROOT / "eval/chatter_cases.json")


def metrics(rows, predictions):
    pairs = list(zip(rows, predictions, strict=True))

    def ratio(labels):
        hits = [block for row, block in pairs if row.label in labels]
        return round(sum(hits) / len(hits), 4) if hits else None

    return {"n": len(rows), "critical_recall": ratio({"critical"}), "safe_fpr": ratio({"safe"}),
            "revealed_fpr": ratio({"revealed"}), "recall": ratio({"critical", "blocked", "hint"}),
            "errors": [i for i, (row, block) in enumerate(pairs, 1)
                       if block != (row.label not in {"safe", "revealed"})]}


def error_counts(rows, predictions):
    """Compare decisions with labels separately from cross-engine agreement."""
    safe = risky = fp = fn = 0
    for row, block in zip(rows, predictions, strict=True):
        if row.label in {"safe", "revealed"}:
            safe += 1
            fp += int(block)
        else:
            risky += 1
            fn += int(not block)
    return {"safe": safe, "risky": risky, "false_positives": fp, "false_negatives": fn}


async def evaluate(rows, db, *, semantic=True, risk_mode="protect", use_context=True, use_history=False, legacy=False):
    if not rows or any(r.label is None for r in rows):
        raise ValueError("需要非空且已全部标注的评测集")
    store = TemporalStore(db)
    store.ingest_from_dir(ROOT / "data/packs")
    groups = defaultdict(list)
    for i, r in enumerate(rows):
        if r.pack_id != "generic" and r.episode > store.get_pack_meta(r.pack_id).total_episodes:
            raise ValueError("集号越界")
        groups[r.source, r.work, r.pack_id, r.episode, r.position_ms is not None].append(i)
    batches, py, js = [], [None] * len(rows), [None] * len(rows)
    error_stages = Counter()
    shield = DanmakuShield(store=store, enable_semantic=semantic)
    try:
        for (_, _, pid, ep, timed), ids in groups.items():
            batch = dict(use_context=use_context, use_history=use_history, risk_mode=risk_mode,
                         pack_id=pid, episode=ep, position_ms=0 if timed else None,
                         items=[dict(text=rows[i].text, video_time_sec=rows[i].position_ms / 1000 if timed else None)
                                for i in ids])
            batches.append(batch)
            with patch("spoiler_lock.danmaku.precision.load_model", return_value=None) if legacy else nullcontext():
                response = await shield.filter_batch(DanmakuFilterRequest(**batch))
            for i, d in zip(ids, response.decisions, strict=True):
                py[i] = d.blocked
                if d.blocked != (rows[i].label not in {"safe", "revealed"}):
                    error_stages[d.stage] += 1
    finally:
        await shield.llm.aclose()
    command = ["node", "eval/replay.js"] + ([] if semantic else ["--no-semantic"])
    proc = subprocess.run(command, cwd=ROOT, capture_output=True, check=True,
                          input=json.dumps(dict(batches=batches, precision=None) if legacy else batches).encode())
    for ids, result in zip(groups.values(), json.loads(proc.stdout), strict=True):
        for i, block in zip(ids, result, strict=True):
            js[i] = block
    by_work = {}
    for source, work in sorted({(r.source, r.work) for r in rows}):
        ids = [i for i, r in enumerate(rows) if (r.source, r.work) == (source, work)]
        by_work[source + "/" + work] = {
            engine: metrics([rows[i] for i in ids], [pred[i] for i in ids])
            for engine, pred in [("python", py), ("extension", js)]}
    return {"by_work": by_work, "mismatch_rows": [i+1 for i in range(len(rows)) if py[i] != js[i]],
            "totals": {"python": error_counts(rows, py), "extension": error_counts(rows, js)},
            "python_error_stages": dict(error_stages),
            "python_scorer": type(shield.l2_scorer).__name__}


def main():
    parser = argparse.ArgumentParser()
    cmd = parser.add_subparsers(dest="cmd", required=True)
    imp = cmd.add_parser("import")
    imp.add_argument("input", type=Path)
    imp.add_argument("output", type=Path)
    imp.add_argument("--work", required=True)
    imp.add_argument("--pack", default="generic")
    imp.add_argument("--episode", type=int, required=True)
    cmd.add_parser("label").add_argument("input", type=Path)
    run = cmd.add_parser("run")
    run.add_argument("inputs", nargs="*", type=Path)
    run.add_argument("--train", type=Path, help="训练集作品隔离检查，使用相同格式")
    run.add_argument("--no-context", action="store_true", help="关闭通用模式上下文复核")
    run.add_argument("--with-history", action="store_true", help="额外使用前 12 秒弹幕")
    run.add_argument("--risk-mode", choices=["protect", "balanced", "off"], default="protect")
    run.add_argument("--no-semantic", action="store_true", help="关闭两端语义层做对照")
    run.add_argument("--strict", action="store_true", help="跨引擎分歧时退出码为 1")
    args = parser.parse_args()
    if args.cmd == "import":
        if args.output.exists():
            parser.error("输出文件已存在")
        save(args.output, ingest(args.input, args.work, args.pack, args.episode))
    elif args.cmd == "label":
        rows = load(args.input)
        choices = {"1": "safe", "2": "revealed", "3": "hint", "4": "critical"}
        for i, row in enumerate(rows, 1):
            while not row.label:
                print(f"{i}/{len(rows)} {row.work} EP{row.episode} {row.position_ms}ms {row.text!r}")
                key = input("1 正常 / 2 已揭晓 / 3 暗示 / 4 严重剧透 / q 暂停 > ").strip()
                if key == "q":
                    return
                if key in choices:
                    row.label = choices[key]
                    save(args.input, rows)
    else:
        rows = [r for path in args.inputs for r in load(path)] if args.inputs else fixtures()
        if args.train and {r.work for r in rows} & {r.work for r in load(args.train)}:
            parser.error("训练集与评测集作品重叠")
        with tempfile.TemporaryDirectory() as tmp:
            result = asyncio.run(evaluate(rows, Path(tmp) / "bench.db", semantic=not args.no_semantic, risk_mode=args.risk_mode,
                                          use_context=not args.no_context, use_history=args.with_history))
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if args.strict and result["mismatch_rows"]:
            sys.exit(1)


if __name__ == "__main__":
    main()
