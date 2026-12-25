"""Editorial checks beyond schema validation. Reports contain pointers, never plot text."""
from collections import Counter, defaultdict
from hashlib import sha256
import re
import unicodedata

from spoiler_lock.builder.pack_builder import AntiSpoilerPackAuditor, validate_pack_invariants
from spoiler_lock.danmaku.shield import match_event
from spoiler_lock.pack_coverage import fact_episodes, missing_ranges
from spoiler_lock.schemas import SpoilerPack, moment


def key(text):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text).casefold())


_FUTURE_REF_RE = re.compile(
    r"(?:第\s*([0-9]{1,4})\s*(?:集|话)|(?<![A-Za-z])EP\s*([0-9]{1,4})(?:\s*(?:集|话))?(?![A-Za-z0-9]))",
    re.I,
)


def passages(pack):
    for i, row in enumerate(pack.facts):
        yield f"/facts/{i}", row.revealed_at_ep, row.revealed_at_ms, row.summary
    for i, ent in enumerate(pack.entities):
        for j, row in enumerate(ent.profiles):
            yield f"/entities/{i}/profiles/{j}", row.revealed_at_ep, row.revealed_at_ms, row.summary
    for i, row in enumerate(pack.edges):
        yield f"/edges/{i}", row.valid_from_ep, row.valid_from_ms, row.relation + " " + row.evidence
    for i, row in enumerate(pack.foreshadowings):
        yield f"/foreshadowings/{i}/planted_desc", row.planted_ep, row.planted_ms, row.title + " " + row.planted_desc
        if row.resolved_desc.strip():
            yield f"/foreshadowings/{i}/resolved_desc", row.resolved_ep, row.resolved_ms, row.resolved_desc


def review_pack(pack: SpoilerPack) -> dict:
    issues = []

    def note(code, path, **details):
        issues.append({"code": code, "path": path, **details})

    errors = validate_pack_invariants(pack)
    _, audit = AntiSpoilerPackAuditor().audit_and_clean(pack.model_copy(deep=True))
    if errors:
        note("invariants", "/", count=len(errors))
    if audit.findings:
        note("future_terms", "/", count=len(audit.findings))
    covered = fact_episodes(pack)
    gaps = missing_ranges(pack.total_episodes, covered)
    if gaps:
        note("missing_episodes", "/facts", ranges=gaps)
    summaries = {}
    for i, fact in enumerate(pack.facts):
        text = key(fact.summary)
        path = f"/facts/{i}"
        if not text:
            note("empty_summary", path)
        elif text in summaries:
            note("duplicate_summary", path, other=summaries[text])
        else:
            # 保留首次出现的规范路径，避免空摘要入表或多次重复时指向链式偏移
            summaries[text] = path
        if not fact.evidence or not fact.evidence.source.strip():
            note("missing_source", path)
        elif fact.revealed_at_ms is not None and fact.evidence.end_ms is None:
            note("missing_end_time", path)

    names = defaultdict(dict)
    for i, ent in enumerate(pack.entities):
        ent_key = key(ent.name)
        if ent_key:
            names[ent_key].setdefault(i, f"/entities/{i}/name")
        for j, alias in enumerate(ent.aliases):
            alias_key = key(alias.alias)
            if alias_key:
                names[alias_key].setdefault(i, f"/entities/{i}/aliases/{j}")
    for owners in names.values():
        if len(owners) > 1:
            first, *others = owners.values()
            for path in others:
                note("shared_alias", path, other=first)

    points = {e.id: moment(e.revealed_at_ep, e.revealed_at_ms) for e in pack.entities}
    for i, event in enumerate(pack.events):
        # 避免未知实体 ID 触发 KeyError，同时不泄露具体 ID 或剧情文本
        if any(uid not in points for uid in event.entity_ids):
            note("event_unknown_cast", f"/events/{i}")
        event_point = moment(event.revealed_at_ep, event.revealed_at_ms)
        if any(uid in points and points[uid] > event_point for uid in event.entity_ids):
            note("event_before_cast", f"/events/{i}")
        groups = [{k for word in g if (k := key(word))} for g in event.groups]
        if any(terms & other for j, terms in enumerate(groups) for other in groups[j+1:]):
            note("overlapping_triggers", f"/events/{i}")

    event_indices = {e.id: i for i, e in enumerate(pack.events)}
    for path, ep, ms, text in passages(pack):
        hit = match_event(pack.events, text, ep, ms)
        if hit:
            note("possible_future_event", path, episode=ep, other=f"/events/{event_indices[hit.id]}")
        if any(int(g1 or g2) > ep for g1, g2 in _FUTURE_REF_RE.findall(text)):
            note("future_reference", path, episode=ep)
    if re.search(r"剧透.*(?:封锁|锁死|保护|严防|锁定).{4,}|真凶|大结局|团灭|身亡", pack.description):
        note("public_description", "/description")
    return {
        "pack_id": pack.pack_id, "episodes": pack.total_episodes, "fact_episodes": len(covered),
        "digest": sha256(pack.model_dump_json().encode()).hexdigest(),
        "counts": dict(Counter(row["code"] for row in issues)), "issues": issues,
    }
