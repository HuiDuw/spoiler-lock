"""Causal, request-local context for generic timed danmaku. No user or page history."""
from __future__ import annotations

from bisect import bisect_left
from functools import lru_cache
import json
import math
from pathlib import Path
import re
import unicodedata

CONFIG = json.loads(Path(__file__).with_name("context_features.json").read_bytes())
MODEL = Path(__file__).with_name("context_model.json")
LEAD = re.compile(CONFIG["lead"])
SIGNALS = {key: re.compile(pattern) for key, pattern in CONFIG["signals"].items()}
NUMBER = re.compile(r"第([0-9]{1,3}|[零〇一二两三四五六七八九十]{1,3})[集话回]|(?:ep|(?<![0-9]))([0-9]{1,3})(?=[集话])|ep([0-9]{1,3})(?![0-9])")
DIGITS = dict(zip("零一二三四五六七八九", "0123456789"), 〇="0", 两="2")


def clean(text):
    if not isinstance(text, str):
        return ""
    return re.sub(r"[\s\u200b-\u200f\ufeff]", "", unicodedata.normalize("NFKC", text).lower())[:96]


def episode_number(token):
    value = "".join(DIGITS.get(c, c) for c in token)
    if "十" not in value:
        return int(value)
    left, _, right = value.partition("十")
    return int(left or 1) * 10 + int(right or 0) if len(left) <= 1 and len(right) <= 1 and "十" not in right else 0


def prior_indices(times):
    """Sorted chronology, strict past, omit an entire tie if it straddles the cap."""
    ordered = [i for i, t in enumerate(times) if t is not None]
    ordered.sort(key=times.__getitem__)
    points = [times[i] for i in ordered]
    for i, at in zip(ordered, points):
        end = bisect_left(points, at)
        start = max(0, end - CONFIG["max_previous"])
        while 0 < start < end and points[start] == points[start - 1]:
            start += 1
        cutoff = max(at - CONFIG["window_ms"], at // 360000 * 360000)
        yield i, [j for j in ordered[start:end] if times[j] >= cutoff]


def describe(text, ep):
    value = clean(text)
    flags = {k for k, pattern in SIGNALS.items() if pattern.search(value)}
    numbers = [episode_number(a or b or c) for a, b, c in NUMBER.findall(value)]
    valid_ep = ep if isinstance(ep, int) and not isinstance(ep, bool) and ep > 0 else 0
    if valid_ep and any(n > valid_ep for n in numbers):
        flags.add("future_ep")
    elif valid_ep and any(0 < n <= valid_ep for n in numbers):
        flags.add("known_ep")
    if len(value) <= 8:
        flags.add("brief")
    return value, flags


def features(current, previous, *, temporal=True):
    text, flags = current
    out = set(flags)
    for a, b in CONFIG["links"]:
        if a in flags and b in flags:
            out.add(a + "+" + b)
    if not temporal:
        return out - {"future_ep", "known_ep"}
    event = bool({"change", "ending_event"} & flags)
    if "future_ep" in flags and event:
        out.add("future_event")
    if "known_ep" in flags and event:
        out.add("known_event")
    if "future_ep" in flags and "schedule" in flags:
        out.add("future_schedule")
    pairs = {text[i:i+2] for i in range(len(text)-1)}
    for other, cues in previous:
        if text == other:
            continue
        shared = any(other[i:i+2] in pairs for i in range(len(other)-1))
        if shared:
            out.add("shared")
        if {"ahead", "future_ep", "ending"} & cues and not {"hypothesis", "schedule", "meta"} & cues:
            if shared:
                out.add("shared_forecast")
            if not shared and not LEAD.fullmatch(other):
                continue
            if event and "brief" in flags:
                out.add("short_followup")
            if event and "continuation" in flags:
                out.add("linked_event")
        if "reaction" in cues and shared:
            out.add("echo_reaction")
        if "hint" in cues and shared:
            out.add("echo_hint")
    return out


@lru_cache(maxsize=1)
def load_model():
    return json.loads(MODEL.read_bytes())


def decide(flags, model):
    value = model["bias"] + sum(model["weights"].get(k, 0) for k in flags)
    grounded = flags & {"future_ep", "linked_event", "short_followup", "ahead+change",
                        "ahead+ending_event", "ending+ending_event", "shared_forecast"}
    if grounded and value >= model["high"] and not flags & {"hypothesis", "schedule", "meta", "reaction"}:
        return "MILD_HINT", value
    if (value <= model["low"] and flags & {"reaction", "meta", "known_ep", "schedule", "past"}
            and not flags & {"future_ep", "ending_event", "hint", "ending", "ahead", "prediction", "linked_event", "short_followup"}):
        return "SAFE", value
    return None


def classify(items, episode, *, use_history=False, model=None):
    """One batch must represent a single work and episode. Missing times abstain."""
    if not items:
        return {}
    model = model or load_model()
    times = [
        None
        if (
            not isinstance(row.video_time_sec, (int, float))
            or isinstance(row.video_time_sec, bool)
            or not math.isfinite(row.video_time_sec)
            or row.video_time_sec < 0
        )
        else int(row.video_time_sec * 1000 + 0.5)
        for row in items
    ]
    descriptions = [describe(row.text, episode) for row in items]
    result = {}
    windows = prior_indices(times) if use_history else ((i, ()) for i, t in enumerate(times) if t is not None)
    for i, past in windows:
        if not 4 <= len(descriptions[i][0]) < 96:
            continue
        decision = decide(features(descriptions[i], (descriptions[j] for j in past)), model)
        if decision:
            label, value = decision
            result[i] = label, round(1 / (1 + math.exp(-abs(value) / model["scale"])), 4)
    return result
