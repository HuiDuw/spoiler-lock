"""Mine false positives on training data only. All outputs stay in eval/private/."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from eval.spoilerbench import fixtures, load
from training.real_data import PRIVATE as REAL, key
from training.timed_data import PRIVATE as TIMED
from training.train_risk import fit, examples
from spoiler_lock.danmaku.precision import vectorize
from spoiler_lock.danmaku.shield import DanmakuShield
from spoiler_lock.schemas import DanmakuFilterRequest
from spoiler_lock.store.temporal_store import TemporalStore

PRIVATE = ROOT / "eval/private/precision"


def reserved():
    texts = {key(r.text) for r in fixtures()}
    for name in ("dev", "held", "external"):
        texts.update(key(r.text) for r in load(REAL / f"{name}.json"))
    texts.update(key(r["text"]) for r in json.loads((TIMED / "timed.json").read_bytes()))
    return texts


async def mine(shield, pairs):
    request = DanmakuFilterRequest(risk_mode="balanced", items=[dict(text=t) for t, _ in pairs])
    with patch("spoiler_lock.danmaku.precision.load_model", return_value=None):
        result = await shield.filter_batch(request)
    return [pair for pair, d in zip(pairs, result.decisions, strict=True)
            if not pair[1] and d.blocked and d.stage == "L2_ONNX_MODEL"]


def train(pairs, hard, feedback):
    # Count residual false positives three times and confirmed corrections four times.
    model = fit(pairs + hard * 2 + feedback * 4, [], vectorize=vectorize)
    del model["real"], model["synthetic"], model["high"]
    model.update(train=len(pairs), hard=len(hard), reviewed=len(feedback),
                 low=-40, risk_ceiling=-24,
                 veto=["future_ep", "known_ep", "hint", "ahead", "change", "ending_event"],
                 preserve=["会被", "将要", "注定", "后悔", "结局", "剧透", "反转", "幕后", "黑手", "反派", "内鬼", "别粉", "预警",
                           "便当", "刀", "才明白", "才知道", "一定会", "将会", "揭晓", "真凶"])
    return model


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reviewed", action="store_true", help="Add locally reviewed corrections")
    args = parser.parse_args()
    PRIVATE.mkdir(exist_ok=True, parents=True)
    pairs = examples(load(REAL / "train.json"), reserved())
    shield = DanmakuShield(TemporalStore(PRIVATE / "train.db"))
    if not getattr(shield.l2_scorer, "available", False):
        raise ValueError("ONNX model required for mining")
    try:
        hard = await mine(shield, pairs)
    finally:
        await shield.llm.aclose()
    feedback = []
    if args.reviewed:
        from training.feedback import reviewed_pairs
        feedback = reviewed_pairs(PRIVATE, reserved() | {key(t) for t, _ in pairs})
    model = train(pairs, hard, feedback)
    if args.reviewed:
        model["review_sha256"] = hashlib.sha256((PRIVATE / "feedback_review.json").read_bytes()).hexdigest()
    path = PRIVATE / ("candidate.json" if args.reviewed else "precision_model.json")
    raw = (json.dumps(model, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
    path.write_bytes(raw)
    print("train", len(pairs), "hard", len(hard), "reviewed", len(feedback),
          "sha256", hashlib.sha256(raw).hexdigest())


if __name__ == "__main__":
    asyncio.run(main())
