"""Compare policies on reconstructed local splits; no comment text in the report."""
import asyncio
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from eval.spoilerbench import evaluate, load
from training.real_data import PRIVATE, INDEX, key
from training.train_risk import metrics
from spoiler_lock.danmaku.risk import MODEL


async def compare():
    if (PRIVATE / "risk_model.json").read_bytes() != MODEL.read_bytes():
        raise ValueError("Reproduction differs from packaged weights")
    result = {"model_sha256": hashlib.sha256(MODEL.read_bytes()).hexdigest(),
              "index_sha256": hashlib.sha256(INDEX.read_bytes()).hexdigest(), "splits": {}}
    seen = {key(r.text) for r in load(PRIVATE / "train.json")}
    for split in ["dev", "held", "external"]:
        rows = load(PRIVATE / f"{split}.json")
        keys = {key(r.text) for r in rows}
        if keys & seen or len(keys) != len(rows):
            raise ValueError("Duplicate or overlapping evaluation rows")
        seen.update(keys)
        report = result["splits"][split] = {"n": len(rows), "work": rows[0].work}
        for mode in ["off", "protect", "balanced"]:
            replay = await evaluate(rows, PRIVATE / "report.db", risk_mode=mode, legacy=True)
            if replay["mismatch_rows"] or replay["python_scorer"] != "OnnxDanmakuScorer":
                raise ValueError(f"Need matching ONNX and JS decisions for {split}/{mode}")
            group, = replay["by_work"].values()
            scores = group["python"]
            errors = set(scores["errors"])
            pairs = [(r.label != "safe", (r.label != "safe") != (i in errors)) for i, r in enumerate(rows, 1)]
            if mode == "off":
                original = pairs
            elif mode == "protect" and any(a[1] and not b[1] for a, b in zip(original, pairs, strict=True)):
                raise ValueError("Protect mode weakened an existing block")
            report[mode] = {**metrics(pairs), "critical_recall": scores["critical_recall"]}
        print(split, report)
    (PRIVATE / "report.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n",
                                         encoding="utf8", newline="\n")


if __name__ == "__main__":
    asyncio.run(compare())
