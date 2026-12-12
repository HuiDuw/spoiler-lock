"""Shared inference features for a small, quantized, generic-language risk classifier."""
from __future__ import annotations

import base64
from functools import lru_cache
import json
from pathlib import Path
import math
from array import array

from spoiler_lock.danmaku.semantic import _features, _key, _PUNCT, _DATA

DIM = 32768
MODEL = Path(__file__).with_name("risk_model.json")


def bucket(name: str) -> int:
    # FNV-1a over Unicode scalar values, identical to the JS for-of loop.
    value = 2166136261
    for ch in name:
        value = ((value ^ ord(ch)) * 16777619) & 0xffffffff
    return value % DIM


def features(text: str) -> dict[int, int]:
    clean = _PUNCT.sub("", _key(text))[:96]
    padded = "^" + clean + "$"
    result = {bucket(padded[i:i+n]): 1 for n in (1, 2, 3) for i in range(len(padded)-n+1)}
    for item in _features(clean):
        name = "/".join(item) if isinstance(item, tuple) else item
        result[bucket("concept:" + name)] = 3
    for name, phrases in _DATA["signals"].items():
        if any(word in clean for word in phrases):
            result[bucket("signal:" + name)] = 4
    return result


@lru_cache(maxsize=1)
def load_model():
    model = json.loads(MODEL.read_bytes())
    weights = array("b", base64.b64decode(model["weights"], validate=True))
    if model["format"] != 1 or len(weights) != DIM:
        raise ValueError("Invalid risk classifier")
    return model, weights


_PADDING = {bucket("^"), bucket("$")}


def score(text, loaded=None):
    model, weights = loaded or load_model()
    return _dot(model, weights, features(text))


def _dot(model, weights, vector):
    return model["bias"] + sum(weights[i] * x for i, x in vector.items())


def review(text: str, blocked: bool):
    """Abstain between thresholds. Only review the generic model's own prediction."""
    if len(text) > 96:
        return None
    model, weights = load_model()
    vector = features(text)
    total = _dot(model, weights, vector)
    risk = total >= model["high"]
    if risk == blocked:
        return None
    clean = _PUNCT.sub("", _key(text))
    if risk:
        if ("剧透" in clean or _features(clean) & {"ordinary", "food", "guess", "deny", "request"}
                or any(word in clean for word in _DATA["uncertain"])):
            return None
    elif total > model["low"] or any(word in clean for word in _DATA["preserve"]):
        return None
    elif sum(weights[i] * x for i, x in vector.items() if i not in _PADDING and weights[i] < 0) > -12:
        # The intercept and padding alone are not evidence that an unseen phrase is safe.
        return None
    confidence = 1 / (1 + math.exp(-abs(total) / model["scale"]))
    return ("MILD_HINT" if risk else "SAFE", round(confidence, 4))
