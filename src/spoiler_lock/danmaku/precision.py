"""Conservative second opinion on residual generic classifier blocks in balanced mode."""
import base64
from array import array
from functools import lru_cache
import json
import math
from pathlib import Path
import re

from spoiler_lock.danmaku.context import describe
from spoiler_lock.danmaku.risk import DIM, _PADDING, bucket, features, score
from spoiler_lock.danmaku.semantic import _DATA, _features, _key, _PUNCT

MODEL = Path(__file__).with_name("precision_model.json")
_SPEECH = {key: re.compile(pattern) for key, pattern in _DATA["discourse"].items()}


@lru_cache(maxsize=1)
def load_model():
    model = json.loads(MODEL.read_bytes())
    return unpack(model)


def unpack(model):
    weights = array("b", base64.b64decode(model["weights"], validate=True))
    if model["format"] != 1 or len(weights) != DIM:
        raise ValueError("Invalid precision model")
    return model, weights


def vectorize(text):
    vector = features(text)
    for name in describe(text, 0)[1]:
        vector[bucket("cue:" + name)] = 3
    return vector


def _ordinary(clean, flags):
    """A second reading is limited to everyday idioms, open questions and viewer commentary."""
    if len(clean) > 36 or flags & {"future_ep", "known_ep", "change"}:
        return False
    tail = _SPEECH["ordinary"].sub("", clean)
    if _SPEECH["veto"].search(tail) or _features(tail) & {
        "death", "turn", "traitor", "reveal", "payoff", "knowing", "scarce", "last", "reader",
    }:
        return False
    remaining = describe(tail, 1)[1]
    if remaining & {"change", "prediction", "future_ep", "known_ep"}:
        return False
    if "hint" in remaining and ("剧透" not in tail or "弹幕" not in tail
                                or "hint" in describe(tail.replace("剧透", ""), 1)[1]):
        return False
    if "ending_event" in remaining:
        return (not remaining & {"ahead", "ending", "hint"}
                and bool(re.search(r"要是我|换成我|换作我|假如我|如果我", tail))
                and not re.search(r"被|真|了|以后", tail))
    if _SPEECH["question"].search(tail) or _SPEECH["commentary"].search(tail):
        return True
    return tail != clean and not remaining & {"ahead", "ending", "hint"}


def release(text):
    loaded = load_model()
    if not loaded or not 4 <= len(text) <= 96:
        return None
    model, weights = loaded
    clean = _PUNCT.sub("", _key(text))
    # Use a fixed episode to detect ANY explicit episode reference, even without a timeline.
    flags = describe(clean, 1)[1]
    veto = (flags.intersection(model["veto"]) or any(w in clean for w in model["preserve"])
            or (flags & {"ending", "prediction"} and not flags & {"hypothesis", "reaction", "meta", "schedule"}))
    second = not model.get("legacy") and _ordinary(clean, flags)
    if veto and not second:
        return None
    risk = score(text)
    if risk > (-4 if second else model["risk_ceiling"]):
        return None
    vector = vectorize(text)
    # Never release a fully unknown phrase from intercept and padding alone.
    if not any(weights[i] < 0 and i not in _PADDING for i in vector):
        return None
    total = model["bias"] + sum(weights[i] * x for i, x in vector.items())
    if total > model["low"] and not (second and total <= -32):
        return None
    return round(1 / (1 + math.exp(total / model["scale"])), 4)
