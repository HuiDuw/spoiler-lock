"""Offline nearest-prototype retrieval and time-local event completion."""
from __future__ import annotations

import json
import math
import re
import unicodedata
from bisect import bisect_right
from pathlib import Path

from spoiler_lock.schemas import moment

_DATA = json.loads(Path(__file__).with_name("semantic.json").read_text(encoding="utf8"))
# Whole comments only. Patterns share a restricted vocabulary with the browser.
_CHATTER = re.compile("(?:" + "|".join(_DATA["generic_chatter"].values()) + ")[啊呢呀?!~。…]*", re.I | re.ASCII)
_SCENE_CHATTER = re.compile("(?:" + _DATA["scene_chatter"] + ")[?]*")
_KNOWN_CHATTER = re.compile(_DATA["known_chatter"])
_WORDS = {word: key for key, words in _DATA["concepts"].items() for word in words}
_TOKENS = re.compile("|".join(map(re.escape, sorted(_WORDS, key=len, reverse=True))))
_SYNONYMS = {word: group for group in _DATA["synonyms"] for word in group}
_ACTIONS = {kind: {word for seed in seeds for word in _SYNONYMS.get(seed, [seed])}
            for kind, seeds in _DATA["actions"].items()}
_SEPARATORS = re.compile(r"[\s·•・._~*/\\|+\-—♡❤⭐★☆#@]+")
_PUNCT = re.compile(r"[,，。!、:;「」“”‘’'\"()【】\[\]]+")


def is_chatter(compact: str) -> bool:
    return isinstance(compact, str) and len(compact) <= 48 and _CHATTER.fullmatch(compact) is not None


def _key(text):
    if not isinstance(text, str):
        return ""
    return _SEPARATORS.sub("", unicodedata.normalize("NFKC", text).lower())


def _features(text):
    """Binary concept features plus ordered pairs within a 16-character gap."""
    result = set()
    last, end = None, 0
    for hit in _TOKENS.finditer(text):
        key = _WORDS[hit.group()]
        result.add(key)
        if last and last != key and hit.start() - end <= 16:
            result.add((last, key))
        last, end = key, hit.end()
    return result


_PROTOTYPES = [(_features(_key(text)), label, reason)
               for label, reason, text in _DATA["prototypes"]]


def _retrieve(text, uncertain):
    features = _features(text)
    if len(features) < 3:
        return None
    best = negative = 0.0
    decision = None
    for sample, label, reason in _PROTOTYPES:
        similarity = len(features & sample) / math.sqrt(len(features) * len(sample))
        if label == "SAFE":
            negative = max(negative, similarity)
        elif similarity > best:
            best = similarity
            decision = (label, reason, round(similarity, 4))
    # Only exact negative feature sets can override a noisy model prediction.
    if negative == 1 and best <= 1 - _DATA["min_margin"] and len(text) <= 24:
        return "SAFE", "日常讨论或猜测，与安全示例一致", 0.9
    if not uncertain and best >= _DATA["min_similarity"] and best - negative >= _DATA["min_margin"]:
        return decision
    return None


def _matcher(key):
    if re.fullmatch("[a-z0-9_]+", key):
        return re.compile(rf"(?<![a-z0-9_]){key}(?![a-z0-9_])").search
    return lambda text: key and key in text


def _groups(event):
    for group in event.groups:
        keys = dict.fromkeys(_key(alias) for word in group for alias in _SYNONYMS.get(word, [word]))
        yield [(key, _matcher(key)) for key in keys]


class SemanticGuard:
    """One per batch. No comment history or state shared across progress changes."""

    def __init__(self, episode, terms, events, facts):
        self.episode = episode
        unique = {(_key(t.term), moment(t.revealed_at_ep, t.revealed_at_ms)) for t in terms}
        self.terms = [(key, _matcher(key), when) for key, when in unique
                      if len(key) >= 2 and when[0] >= episode]
        self.unlocks = {}
        self.cast = {_key(t.term) for t in terms if t.category in ("future_entity", "future_alias")}
        for key, when in unique:
            if len(key) >= 2:
                self.unlocks[key] = max(when, self.unlocks.get(key, when))
        self.events = [(e, list(_groups(e))) for e in events]
        self.scenes = {}
        for ms, summary, ids in (facts or ()):
            if not isinstance(ms, (int, float)) or isinstance(ms, bool) or not math.isfinite(ms) or ms < 0:
                continue
            # Multiple scenes ending together make the reference ambiguous.
            self.scenes[ms] = None if ms in self.scenes else (_key(summary), ids)
        self.times = sorted(self.scenes)

    def _scene(self, at):
        if isinstance(at, (int, float)) and not isinstance(at, bool) and math.isfinite(at) and at >= 0:
            i = bisect_right(self.times, at) - 1
            if i >= 0 and at - self.times[i] <= _DATA["context_ms"]:
                return self.scenes[self.times[i]]
        return None

    def check(self, text, at):
        if not isinstance(text, str):
            return None
        key = _key(text)
        point = moment(self.episode, at)
        revealed = key in self.unlocks and point >= self.unlocks[key]
        if key != text.lower():
            for term, matches, when in self.terms:
                if point < when and matches(key):
                    return "HARD_SPOILER", "符号分隔的未解锁词条", 0.96
        clean = _PUNCT.sub("", key)
        scene = self._scene(at) if self.times else None
        uncertain = any(word in clean for word in _DATA["uncertain"])
        for event, groups in self.events:
            matches = [next((word for word, hit in group if hit(key)), None) for group in groups]
            if point >= moment(event.revealed_at_ep, event.revealed_at_ms):
                if all(matches):
                    residual = clean
                    for word in matches:
                        residual = residual.replace(word, "", 1)
                    for word in _DATA["connectors"]:
                        residual = residual.replace(word, "")
                    revealed |= not residual
                continue
            if uncertain:
                continue
            if all(matches):
                return "HARD_SPOILER", "未揭晓事件的同义表达", 0.94
            if matches.count(None) != 1:
                continue
            if not scene:
                continue
            summary, ids = scene
            if not any(hit(summary) for _, hit in groups[matches.index(None)]):
                continue
            location = (event.kind == "plot" and any(ref in clean for ref in _DATA["references"])
                        and any(rel in clean for rel in _DATA["relations"]))
            person = (event.kind in _ACTIONS
                      and len(groups) == 2 and len(ids) == 1 and event.entity_ids == ids
                      and clean.startswith(tuple(_DATA["pronouns"]))
                      and any(word in _ACTIONS[event.kind] for word in matches))
            if location or person:
                return "HARD_SPOILER", "结合刚揭晓的场景指向未来事件", 0.9
        if revealed:
            return "SAFE", "仅复述已解锁词条或事件", 0.96
        if self.cast and len(clean) <= 64 and (match := _KNOWN_CHATTER.fullmatch(clean)):
            # The entire sentence must be accounted for, including any song title.
            if match[1] in self.cast and all(
                word in self.unlocks and point >= self.unlocks[word] for word in match.groups() if word
            ):
                return "SAFE", "仅讨论已登场人物和已解锁内容", 0.93
        if scene and _SCENE_CHATTER.fullmatch(clean):
            return "SAFE", "当前场景中的物品位置或来源提问", 0.9
        return _retrieve(clean, uncertain)
