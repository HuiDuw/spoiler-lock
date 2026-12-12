"""Conservative second opinion on residual generic classifier blocks in balanced mode."""
import base64
from array import array
from functools import lru_cache
import json
import math
from pathlib import Path

from spoiler_lock.danmaku.context import describe
from spoiler_lock.danmaku.risk import DIM, bucket, features, score
from spoiler_lock.danmaku.semantic import _key, _PUNCT

MODEL = Path(__file__).with_name("precision_model.json")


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


def release(text):
    loaded = load_model()
    if not loaded or not 4 <= len(text) <= 96:
        return None
    model, weights = loaded
    clean = _PUNCT.sub("", _key(text))
    # Use a fixed episode to detect ANY explicit episode reference, even without a timeline.
    flags = describe(clean, 1)[1]
    if flags.intersection(model["veto"]) or any(w in clean for w in model["preserve"]):
        return None
    if flags & {"ending", "prediction"} and not flags & {"hypothesis", "reaction", "meta", "schedule"}:
        return None
    if score(text) > model["risk_ceiling"]:
        return None
    vector = vectorize(text)
    # Never release a fully unknown phrase from intercept and padding alone.
    if not any(weights[i] < 0 and i not in {bucket("^"), bucket("$")} for i in vector):
        return None
    total = model["bias"] + sum(weights[i] * x for i, x in vector.items())
    if total > model["low"]:
        return None
    return round(1 / (1 + math.exp(total / model["scale"])), 4)
