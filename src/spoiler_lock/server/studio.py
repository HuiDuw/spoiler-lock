"""Stateless editing. Only explicit AI requests leave the local server."""

from dataclasses import asdict
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ValidationError

from spoiler_lock.builder.pack_builder import (
    AntiSpoilerPackAuditor, PackBuilder, _compute_span, parse_sources, valid_pack_id,
)
from spoiler_lock.schemas import EpisodeFact, SpoilerPack, moment

router = APIRouter()
STATIC = Path(__file__).parent / "static"


@router.get("/studio", include_in_schema=False)
def studio():
    return FileResponse(STATIC / "studio.html")


@router.get("/api/studio/config")
def config(request: Request):
    cfg = request.app.state.settings
    return {"host": urlparse(cfg.api_base).hostname, "model": cfg.model}


class Sources(BaseModel):
    files: dict[str, str] = Field(min_length=1, max_length=200)

    def parse(self):
        if sum(len(text) for text in self.files.values()) > 10_000_000:
            raise HTTPException(413, "字幕总长度超过 1000 万字符，请分批导入")
        if any(not name or len(name) > 255 or any(c in name for c in "/\\\x00") for name in self.files):
            raise HTTPException(422, "请只提交文件名")
        try:
            return parse_sources(self.files)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc


class Build(Sources):
    pack_id: str
    title: str = Field(max_length=160)
    mode: Literal["heuristic", "openai"] = "heuristic"
    character_hints: list[str] = Field(default_factory=list, max_length=200)
    allow_fallback: bool = False


class Regenerate(Build):
    fact: EpisodeFact


class Export(Sources):
    pack: SpoilerPack
    approved: list[str]


def _extract(data: Build, request: Request, episodes):
    builder = PackBuilder(request.app.state.settings)
    try:
        pack = builder.build(episodes, data.pack_id, data.title, data.mode, data.character_hints,
                             allow_fallback=data.allow_fallback)
    except ValidationError as exc:
        raise HTTPException(422, "生成的数据格式有误，请检查字幕时间或模型输出") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return pack, builder


@router.post("/api/studio/build")
def build(data: Build, request: Request):
    episodes = data.parse()
    pack, builder = _extract(data, request, episodes)
    return {
        "pack": pack, "mode": builder.actual_mode, "warnings": builder.warnings,
        "findings": builder.last_audit_report.findings, "coverage": builder.coverage,
        "cues": [asdict(c) for _, cues in episodes.values() for c in cues],
    }


def _index(episodes):
    return {(ep, c.source, c.number): c for ep, (_, cues) in episodes.items() for c in cues}


def _evidence(fact, index):
    ev = fact.evidence
    if not ev or len(set(ev.cue_ids)) != len(ev.cue_ids):
        raise HTTPException(422, f"{fact.id} 缺少证据或编号重复")
    try:
        cues = [index[fact.revealed_at_ep, ev.source, n] for n in ev.cue_ids]
    except KeyError as exc:
        raise HTTPException(422, f"{fact.id} 字幕来源、集数或编号不匹配") from exc
    if _compute_span(cues) != (ev.start_ms, ev.end_ms):
        raise HTTPException(422, f"{fact.id} 引用时间与原字幕不一致")
    return sorted(cues, key=lambda c: (c.start_ms, c.number))


@router.post("/api/studio/reextract")
def reextract(data: Regenerate, request: Request):
    """Only the cited lines may reach the provider. Preserve the original evidence envelope."""
    cues = _evidence(data.fact, _index(data.parse()))
    pack, builder = _extract(data, request, {data.fact.revealed_at_ep: (cues[0].source, cues)})
    return {"summary": "\n".join(f.summary for f in pack.facts),
            "tags": list(dict.fromkeys(t for f in pack.facts for t in f.tags)),
            "mode": builder.actual_mode, "warnings": builder.warnings,
            "findings": builder.last_audit_report.findings}


def _check_structure(pack: SpoilerPack):
    def require(ok, error):
        if not ok:
            raise HTTPException(422, error)

    def at(ep, ms):
        require(ep <= pack.total_episodes, "集数超出知识包范围")
        return moment(ep, ms)

    require(valid_pack_id(pack.pack_id) and pack.title.strip() and pack.facts, "请检查知识包 ID、标题和事实")
    for rows in [pack.entities, pack.facts, pack.edges, pack.foreshadowings]:
        require(len({r.id for r in rows if r.id.strip()}) == len(rows), "缺失或重复的条目 ID")
    entities = {e.id: at(e.revealed_at_ep, e.revealed_at_ms) for e in pack.entities}
    for e in pack.entities:
        require(e.name.strip() and all(a.alias.strip() for a in e.aliases)
                and all(p.summary.strip() for p in e.profiles), "空角色名、别名或档案")
        for part in e.aliases + e.profiles:
            at(part.revealed_at_ep, part.revealed_at_ms)
    for term in pack.spoiler_lexicon:
        at(term.revealed_at_ep, term.revealed_at_ms)
        require(term.term.strip() and (term.entity_id is None or term.entity_id in entities), "无效词条")
    for edge in pack.edges:
        at(edge.valid_from_ep, edge.valid_from_ms)
        require(edge.source in entities and edge.target in entities and edge.relation.strip(), "无效关系")
        require(edge.valid_to_ep is None or edge.valid_from_ep <= edge.valid_to_ep <= pack.total_episodes,
                "关系时间有误")
    for fs in pack.foreshadowings:
        require(fs.title.strip() and fs.planted_desc.strip() and fs.resolved_ep <= pack.total_episodes + 1
                and at(fs.planted_ep, fs.planted_ms) <= moment(fs.resolved_ep, fs.resolved_ms), "伏笔时间或描述有误")
    for fact in pack.facts:
        point = at(fact.revealed_at_ep, fact.revealed_at_ms)
        require(fact.summary.strip() and all(t.strip() for t in fact.tags), f"{fact.id} 摘要或标签为空")
        require(all(e in entities and entities[e] <= point for e in fact.entity_ids),
                f"{fact.id} 关联角色不存在或尚未登场")
        require(fact.evidence and point >= moment(fact.revealed_at_ep, fact.evidence.end_ms),
                f"{fact.id} 解锁早于字幕结束，纯文本只能在集末解锁")


@router.post("/api/studio/export")
def export(data: Export):
    pack = data.pack
    _check_structure(pack)
    if set(data.approved) != {f.id for f in pack.facts}:
        raise HTTPException(422, "请逐条确认全部事实")
    episodes = data.parse()
    if set(episodes) != {f.revealed_at_ep for f in pack.facts} or max(episodes) != pack.total_episodes:
        raise HTTPException(422, "字幕集数与知识包不一致")
    index = _index(episodes)
    for fact in pack.facts:
        _evidence(fact, index)
    _, report = AntiSpoilerPackAuditor().audit_and_clean(pack.model_copy(deep=True))
    if report.findings:
        raise HTTPException(422, "请先修改：" + report.findings[0].split("，已脱敏")[0])
    return pack
