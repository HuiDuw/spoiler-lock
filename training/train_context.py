"""Fit a small interpretable classifier and run whole-work holdouts."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from training.timed_data import PRIVATE
from training.train_risk import metrics
from training.real_data import key
from spoiler_lock.danmaku.context import CONFIG, describe, features, decide, MODEL


def examples(rows, temporal):
    for row in rows:
        ep = row["episode"]
        previous = (describe(t, ep) for _, t in row["history"])
        yield features(describe(row["text"], ep), previous, temporal=temporal), row["label"] != "safe"


def controls():
    """Counterfactual pairs, training only. Never included in real data metrics."""
    for event in ("船长退场", "队长跳反", "女主角失去记忆", "妈妈离开小镇", "白猫回来了",
                  "小白收到邀请函", "父亲去了国外", "两人碰面", "天台那一段", "马车失控", "弟弟入学",
                  "老二领便当", "姐姐揭露真相", "他们复合了", "小猫牺牲", "队员们解散"):
        for ep in (3, 9):
            yield dict(episode=ep, text="第七集" + event, history=[], label="critical" if ep == 3 else "safe")
    for event in ("他就下线了", "她要离开了", "就牺牲了", "他会背叛", "她复活了", "他们会分手",
                  "就被杀了", "他们在一起了", "她黑化了", "他终于回来"):
        for cue in ("再过两集", "回忆一下之前"):
            yield dict(episode=3, text=event, history=[[5000, cue]],
                       label="hint" if cue == "再过两集" else "safe")


def fit(rows, temporal=True):
    pairs = list(examples(rows + list(controls()), temporal))
    names = sorted(set().union(*(x for x, _ in pairs)))
    x = np.array([[1] + [int(k in flags) for k in names] for flags, _ in pairs], dtype=float)
    y = np.array([y for _, y in pairs], dtype=float)
    w = np.zeros(x.shape[1])
    for _ in range(500):
        error = (1 / (1 + np.exp(-(x @ w))) - y) * (1 + y * 0.3)
        w -= 0.6 * ((x.T @ error) / len(y) + 0.004 * w)
    values = np.rint(w * 64).astype(int).tolist()
    return {"format": 1, "scale": 64, "bias": values[0], "high": 30, "low": -95,
            "weights": dict(zip(names, values[1:], strict=True))}


def validate(rows):
    seen = set()
    for row in rows:
        k = key(row["text"])
        if not k or k in seen or row["label"] not in {"safe", "hint", "critical"}:
            raise ValueError("Invalid or overlapping target")
        seen.add(k)
        if len(row["history"]) > CONFIG["max_previous"]:
            raise ValueError("Too much context")
        if any(not 0 < row["ms"] - ms <= CONFIG["window_ms"] or ms // 360000 != row["ms"] // 360000
               for ms, _ in row["history"]):
            raise ValueError("Out-of-window context")


def folds(rows):
    validate(rows)
    works = sorted({row["work"] for row in rows})
    if len(works) < 2:
        raise ValueError("Need multiple works")
    for work in works:
        train = [row for row in rows if row["work"] != work]
        test = [row for row in rows if row["work"] == work]
        yield work, train, test


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reviewed", action="store_true", help="Use completed local review labels")
    args = parser.parse_args()
    rows = json.loads((PRIVATE / ("reviewed.json" if args.reviewed else "timed.json")).read_bytes())
    for work, train, test in folds(rows):
        print(work, dict(Counter(r["label"] for r in test)))
        for temporal in (False, True):
            model = fit(train, temporal)
            result = []
            for flags, label in examples(test, temporal):
                hit = decide(flags, model)
                result.append((label, bool(hit and hit[0] == "MILD_HINT")))
            print("context" if temporal else "text", metrics(result))
    data = (json.dumps(fit(rows), ensure_ascii=False, indent=2) + "\n").encode()
    (PRIVATE / ("reviewed_model.json" if args.reviewed else MODEL.name)).write_bytes(data)
    print("rows", len(rows), "sha256", hashlib.sha256(data).hexdigest())


if __name__ == "__main__":
    main()
