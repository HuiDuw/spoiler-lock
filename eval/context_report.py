"""End-to-end leave-one-work-out replay. No raw comments in the exported report."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from training.timed_data import INDEX, PRIVATE
from training.train_context import controls, fit, folds, metrics
from spoiler_lock.danmaku.context import MODEL, classify
from spoiler_lock.danmaku.shield import DanmakuShield
from spoiler_lock.danmaku.precision import unpack
from spoiler_lock.schemas import DanmakuFilterRequest
from spoiler_lock.store.temporal_store import TemporalStore


async def replay(shield, rows, mode, variant, model, precision=None):
    # Historical v0.9 reports must not use later release policies.
    loaded = unpack(precision) if precision else None
    batches, predictions, context = [], [], []
    for row in rows:
        window = row.get("history", [])
        items = [dict(text=t, video_time_sec=ms / 1000 if ms is not None else None) for ms, t in [*window, [row.get("ms"), row["text"]]]]
        batch = dict(pack_id="generic", items=items, risk_mode=mode, position_ms=0 if "ms" in row else None,
                     episode=row["episode"] if variant in {"context", "episode"} else 0, use_context=variant != "off",
                     use_history=variant == "context")
        batches.append(batch)
        request = DanmakuFilterRequest(**batch)
        with (patch("spoiler_lock.danmaku.context.load_model", return_value=model),
              patch("spoiler_lock.danmaku.precision.load_model", return_value=loaded)):
            output = await shield.filter_batch(request)
            verdicts = classify(request.items, request.episode, use_history=request.use_history) if request.use_context else {}
            context.append(verdicts.get(len(items) - 1, (None,))[0])
        predictions.append(output.decisions[-1].blocked)
    node = subprocess.run(["node", "eval/replay.js"], cwd=ROOT, capture_output=True, check=True,
                          input=json.dumps(dict(model=model, precision=precision, batches=batches, audit=True)).encode())
    js = json.loads(node.stdout)
    if context != js["context"]:
        raise ValueError(f"Context mismatch {rows[0]['work']} / {mode} / {variant}")
    browser = [batch[-1] for batch in js["predictions"]]
    return {engine: [(r["label"] != "safe", p) for r, p in zip(rows, values, strict=True)]
            for engine, values in [("python", predictions), ("extension", browser)]}


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reviewed", action="store_true", help="Replay locally reviewed labels and weights")
    reviewed = parser.parse_args().reviewed
    dataset = PRIVATE / ("reviewed.json" if reviewed else "timed.json")
    weights = PRIVATE / "reviewed_model.json" if reviewed else MODEL
    output = PRIVATE / ("reviewed_metrics.json" if reviewed else "context_metrics.json")
    rows = json.loads(dataset.read_bytes())
    if fit(rows) != json.loads(weights.read_bytes()):
        raise ValueError("Re-trained weights differ from reference model")
    shield = DanmakuShield(TemporalStore(PRIVATE / "bench.db"))
    if not getattr(shield.l2_scorer, "available", False):
        raise ValueError("ONNX model required")
    modes = ("protect", "balanced")
    variants = ("off", "text", "episode", "context")
    engines = ["python", "extension"]
    pooled = {mode: {k: {e: [] for e in engines} for k in variants} for mode in modes}

    def summarize(pairs):
        return {**{e: metrics(pairs[e]) for e in engines},
                "differences": sum(a != b for a, b in zip(*pairs.values(), strict=True))}
    report = {"annotations": hashlib.sha256((dataset if reviewed else INDEX).read_bytes()).hexdigest(),
              "weights": hashlib.sha256(weights.read_bytes()).hexdigest(),
              "training_controls": len(list(controls())), "folds": {}}
    for work, train, test in folds(rows):
        models = {"off": None, "text": fit(train, False), "context": fit(train)}
        # Mask only the history at inference, preserving the same trained episode model.
        models["episode"] = models["context"]
        entry = report["folds"][work] = {"train": len(train), "test": len(test),
                                         "episodes": len({r["title"] for r in test})}
        for mode in modes:
            entry[mode] = {}
            for variant in variants:
                pairs = await replay(shield, test, mode, variant, models[variant])
                if variant == "off":
                    baseline = pairs
                for engine in engines:
                    for a, b in zip(baseline[engine], pairs[engine], strict=True):
                        if mode == "protect" and a[1] and not b[1]:
                            raise ValueError("Lost an existing block")
                    pooled[mode][variant][engine].extend(pairs[engine])
                for a, b, c, d in zip(*baseline.values(), *pairs.values(), strict=True):
                    if a == b and c != d:
                        raise ValueError("New cross-engine mismatch")
                entry[mode][variant] = summarize(pairs)
    report["pooled"] = {m: {k: summarize(v) for k, v in groups.items()} for m, groups in pooled.items()}
    print("pooled", report["pooled"])
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf8", newline="\n")


if __name__ == "__main__":
    asyncio.run(main())
