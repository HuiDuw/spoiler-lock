"""Deterministic CPU trainer. No network, GPU, user identifiers or raw text in exports."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from training.real_data import PRIVATE, key
from eval.spoilerbench import fixtures, load
from spoiler_lock.danmaku.risk import DIM, features, score

SYNTHETIC = ROOT / "data/datasets/bili_spoiler_train.jsonl"
SCALE = 32


def examples(rows, seen):
    selected = {}
    for row in rows:
        if row.label not in {"safe", "hint", "critical", "blocked"}:
            raise ValueError("Need annotated, progress-independent rows")
        k = key(row.text)
        if not k or k in seen:
            raise ValueError("Empty or overlapping training/evaluation text")
        y = int(row.label != "safe")
        if k in selected and selected[k][1] != y:
            raise ValueError("Conflicting labels for the same normalized text")
        selected.setdefault(k, (row.text, y))
    if {y for _, y in selected.values()} != {0, 1}:
        raise ValueError("Both classes required")
    return list(selected.values())


def auxiliary(excluded):
    data = {}
    for line in SYNTHETIC.read_text(encoding="utf8").splitlines():
        row = json.loads(line)
        k = key(row["text"])
        if k and k not in excluded:
            data.setdefault(k, (row["text"], int(row["label"] > 0)))
    return list(data.values())


def fit(real, synthetic, *, vectorize=features):
    # Sparse full-batch logistic regression. Real comments dominate the objective.
    rows = real + synthetic
    y = np.array([label for _, label in rows], dtype=float)
    weight = np.ones(len(y))
    weight[:len(real)] += 0.6 * y[:len(real)]
    if synthetic:
        weight[len(real):] = 0.35 * len(real) / len(synthetic)
    weight /= weight.sum()
    rid, fid, val = np.array([(i, j, x) for i, (text, _) in enumerate(rows)
                              for j, x in vectorize(text).items()], dtype=np.int32).T
    w = np.zeros(DIM)
    bias = 0.0
    for _ in range(220):
        logits = bias + np.bincount(rid, w[fid] * val, minlength=len(y))
        error = (1 / (1 + np.exp(-logits)) - y) * weight
        grad = np.bincount(fid, error[rid] * val, minlength=DIM)
        w -= 0.6 * (grad + 0.006 * w)
        bias -= 0.6 * error.sum()
    q = np.clip(np.rint(w * SCALE), -127, 127).astype(np.int8)
    return {"format": 1, "scale": SCALE, "bias": round(bias * SCALE), "low": -14, "high": 32,
            "real": len(real), "synthetic": len(synthetic),
            "weights": base64.b64encode(q.tobytes()).decode("ascii")}


def metrics(pairs):
    tp = fp = fn = tn = 0
    for y, pred in pairs:
        tp += int(y and pred)
        fp += int(not y and pred)
        fn += int(y and not pred)
        tn += int(not y and not pred)
    return dict(tp=tp, fp=fp, fn=fn, tn=tn, f1=round(2*tp / max(1, 2*tp+fp+fn), 4))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--train", type=Path, default=PRIVATE / "train.json")
    parser.add_argument("--dev", type=Path, default=PRIVATE / "dev.json")
    parser.add_argument("--output", type=Path, default=PRIVATE / "risk_model.json")
    parser.add_argument("--real-only", action="store_true")
    args = parser.parse_args()
    train, dev = load(args.train), load(args.dev)
    reserved = {key(r.text) for r in fixtures()}
    for split in ("external", "held"):
        path = PRIVATE / f"{split}.json"
        if path.is_file():
            reserved.update(key(r.text) for r in load(path))
    dev_pairs = examples(dev, reserved)
    reserved.update(key(r.text) for r in dev)
    real = examples(train, reserved)
    reserved.update(key(text) for text, _ in real)
    model = fit(real, [] if args.real_only else auxiliary(reserved))
    weights = np.frombuffer(base64.b64decode(model["weights"]), dtype=np.int8).tolist()
    result = metrics((label, score(text, (model, weights)) >= 0) for text, label in dev_pairs)
    raw = (json.dumps(model, separators=(",", ":")) + "\n").encode()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(raw)
    print(json.dumps({"real": model["real"], "synthetic": model["synthetic"], "dev": result,
                      "sha256": hashlib.sha256(raw).hexdigest()}))


if __name__ == "__main__":
    main()
