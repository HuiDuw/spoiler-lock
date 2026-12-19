"""Paired balanced-mode replay. Only reviewed candidates passing all checks get a private ZIP."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import sys
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from eval.context_report import replay
from eval.spoilerbench import load, fixtures
from training.train_precision import REAL, TIMED, PRIVATE
from training.train_context import fit, folds
from training.train_risk import metrics
from spoiler_lock.danmaku.precision import MODEL
from spoiler_lock.danmaku.context import load_model as context_model
from spoiler_lock.danmaku.shield import DanmakuShield
from spoiler_lock.store.temporal_store import TemporalStore
from scripts.build_semantic import render
from scripts.build_extension_zip import _should_include

ENGINES = ("python", "extension")


def summarize(before, after):
    output = {}
    for engine in ENGINES:
        a, b = before[engine], after[engine]
        lost = sum(y and was and not now for (y, was), (_, now) in zip(a, b, strict=True))
        added = sum(not y and not was and now for (y, was), (_, now) in zip(a, b, strict=True))
        output[engine] = dict(before=metrics(a), after=metrics(b), lost=lost, new_false_positives=added)
    for title, values in (("before", before), ("after", after)):
        output[title + "_differences"] = sum(p != q for p, q in zip(*values.values(), strict=True))
    output["new_differences"] = sum(a == b and c != d for a, b, c, d in
                                    zip(*before.values(), *after.values(), strict=True))
    return output


def passed(result):
    return not result["new_differences"] and all(
        not result[e]["lost"] and not result[e]["new_false_positives"] for e in ENGINES)


def bundle(model, target):
    folder = ROOT / "extension"
    with ZipFile(target, "w", compression=ZIP_DEFLATED) as archive:
        for path in sorted(folder.rglob("*")):
            if path.is_file() and _should_include(path.relative_to(folder)):
                if path.name == "semantic_data.js":
                    archive.writestr(path.name, render(model))
                else:
                    archive.write(path, path.relative_to(folder))


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--candidate", action="store_true", help="Compare local candidate against current policy")
    group.add_argument("--discourse", action="store_true", help="Compare current policy against v0.10")
    group.add_argument("--adjudicated", action="store_true", help="Use two independent reviews and adjudication")
    args = parser.parse_args()
    shield = DanmakuShield(TemporalStore(PRIVATE / "eval.db"))
    try:
        await run(shield, args)
    finally:
        await shield.llm.aclose()


async def run(shield, args):
    packaged = json.loads(MODEL.read_bytes())
    baseline = packaged if args.candidate else None
    if args.discourse or args.adjudicated:
        baseline = dict(packaged, legacy=True)
    source = PRIVATE / ("candidate.json" if args.candidate else "precision_model.json")
    if not args.candidate and source.read_bytes() != MODEL.read_bytes():
        raise ValueError("Packaged weights differ from reproduction")
    model = json.loads(source.read_bytes())
    if baseline is None:
        model["legacy"] = True
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    if not getattr(shield.l2_scorer, "available", False):
        raise ValueError("ONNX required")
    results = {}

    async def compare(name, rows, context=None):
        variant = "episode" if context else "off"
        pairs = [await replay(shield, rows, "balanced", variant, context, m) for m in [baseline, model]]
        results[name] = summarize(*pairs)
        print(name, [(e, results[name][e]["before"]["fp"], results[name][e]["after"]["fp"],
                      "lost", results[name][e]["lost"]) for e in ENGINES])
        return pairs

    pooled = [{k: [] for k in ENGINES} for _ in range(2)]
    if args.adjudicated:
        from training.review_context import adjudicated, status
        rows = adjudicated(TIMED)
    else:
        rows = json.loads((TIMED / "timed.json").read_bytes())
    for work, train, test in folds(rows):
        pair = await compare(work, test, fit(train))
        for group, batch in zip(pooled, pair, strict=True):
            for engine in ENGINES:
                group[engine].extend(batch[engine])
    results["timed"] = summarize(*pooled)
    for split in ("dev", "held", "external"):
        await compare(split, [r.model_dump() for r in load(REAL / f"{split}.json")])
    await compare("generic_fixtures", [r.model_dump() for r in fixtures() if r.pack_id == "generic"])
    if args.candidate:
        from training.feedback import reviewed_pairs
        from training.train_precision import reserved
        from training.real_data import key
        feedback = reviewed_pairs(PRIVATE, reserved() | {key(r.text) for r in load(REAL / "train.json")})
        raw = (PRIVATE / "feedback_review.json").read_bytes()
        if model.get("review_sha256") != hashlib.sha256(raw).hexdigest() or len(feedback) != model["reviewed"]:
            raise ValueError("Review changed. Train the candidate again")
        rows = [dict(text=r["item"]["text"], episode=r["item"]["episode"], ms=r["item"]["position_ms"],
                     label="safe" if r["label"] == "s" else "blocked")
                for r in json.loads(raw) if r["label"] != "x"]
        await compare("feedback_training_replay", rows, context_model())
    report = dict(sha256=digest, train=model["train"], hard=model["hard"], reviewed=model["reviewed"],
                  baseline="0.42.0" if args.candidate else "0.10.0" if baseline else "0.9.0", splits=results)
    output = PRIVATE / ("candidate_metrics.json" if args.candidate else "precision_metrics.json")
    if args.discourse or args.adjudicated:
        output = PRIVATE / ("adjudicated_metrics.json" if args.adjudicated else "discourse_metrics.json")
        report["timed_labels"] = status(TIMED) if args.adjudicated else "AI"
        report["policy_sha256"] = hashlib.sha256(MODEL.with_name("semantic.json").read_bytes()).hexdigest()
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf8", newline="\n")
    if not all(passed(result) for result in results.values()):
        raise ValueError("Regression in replay. Inspect the local report before using this candidate")
    if args.candidate:
        # The review fingerprint is private metadata and is not used by the runtime.
        model.pop("review_sha256")
        target = PRIVATE / f"extension-{digest[:12]}.zip"
        bundle(model, target)
        print("Local extension", target)


if __name__ == "__main__":
    asyncio.run(main())
