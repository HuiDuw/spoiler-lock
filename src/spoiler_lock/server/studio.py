"""Local editing and bounded, process-local extraction jobs."""

import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from dataclasses import asdict
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ValidationError

from spoiler_lock.builder.pack_builder import (
    AntiSpoilerPackAuditor, PackBuilder, _compute_span, parse_sources, valid_pack_id, validate_pack_invariants,
)
from spoiler_lock.schemas import (
    DanmakuFilterRequest, DanmakuItem, EpisodeFact, Millis, SpoilerPack, SpoilerTerm, moment,
)
from spoiler_lock.danmaku.shield import DanmakuShield

_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}
_MAX_SIMULATE_PACK_BYTES = 2_000_000


def _require_same_origin(request: Request) -> None:
    """拒绝来自跨站或非回环 Origin 的本地 Studio 写请求，防止 CSRF 滥用本机接口。"""
    if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
        return
    if (request.headers.get("sec-fetch-site") or "").lower() == "cross-site":
        raise HTTPException(403, "已拒绝跨站请求")
    origin = request.headers.get("origin")
    if origin:
        parsed = urlparse(origin)
        host = (parsed.hostname or "").lower()
        if origin.lower() == "null" or parsed.scheme not in {"http", "https"} or host not in _LOOPBACK_HOSTS:
            raise HTTPException(403, "已拒绝非本地来源的请求")


router = APIRouter(dependencies=[Depends(_require_same_origin)])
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
        if any(
            not name or not name.strip() or name in {".", ".."} or len(name) > 255
            or any(c in "/\\\x00" or ord(c) < 32 for c in name)
            for name in self.files
        ):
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


def _extract(data: Build, settings, episodes, builder=None):
    builder = builder or PackBuilder(settings)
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
    return _build(data, request.app.state.settings)


def _build(data, settings, builder=None, episodes=None):
    episodes = data.parse() if episodes is None else episodes
    pack, builder = _extract(data, settings, episodes, builder)
    return {
        "usage": {"calls": builder.calls, "cache_hits": builder.cache_hits, "tokens": builder.tokens},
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
    pack, builder = _extract(data, request.app.state.settings, {data.fact.revealed_at_ep: (cues[0].source, cues)})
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
    for rows in [pack.entities, pack.facts, pack.edges, pack.foreshadowings, pack.events]:
        require(len({r.id for r in rows if r.id.strip()}) == len(rows), "缺失或重复的条目 ID")
    entities = {e.id: at(e.revealed_at_ep, e.revealed_at_ms) for e in pack.entities}
    for e in pack.entities:
        require(e.name.strip() and all(a.alias.strip() for a in e.aliases)
                and all(p.summary.strip() for p in e.profiles), "空角色名、别名或档案")
        for part in e.aliases + e.profiles:
            at(part.revealed_at_ep, part.revealed_at_ms)
    for term in pack.spoiler_lexicon:
        # validate_pack_invariants checks the one-past-the-end boundary for outside_edition.
        if term.category != "outside_edition":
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
    for event in pack.events:
        point = at(event.revealed_at_ep, event.revealed_at_ms)
        require(all(e in entities and entities[e] <= point for e in event.entity_ids),
                f"{event.id} 关联角色不存在或尚未登场")
    invariant_errors = validate_pack_invariants(pack)
    if invariant_errors:
        raise HTTPException(422, invariant_errors[0])


@router.post("/api/studio/export")
def export(data: Export):
    if set(data.approved) != {f.id for f in data.pack.facts}:
        raise HTTPException(422, "请逐条确认全部事实")
    return _verify(data)


def _verify(data):
    pack = data.pack
    _check_structure(pack)
    episodes = data.parse()
    if set(episodes) != {f.revealed_at_ep for f in pack.facts} or max(episodes) != pack.total_episodes:
        raise HTTPException(422, "字幕集数与知识包不一致")
    index = _index(episodes)
    for fact in pack.facts:
        _evidence(fact, index)
    for event in pack.events:
        _evidence(event, index)
    _, report = AntiSpoilerPackAuditor().audit_and_clean(pack.model_copy(deep=True))
    if report.findings:
        raise HTTPException(422, "请先修改：" + report.findings[0].split("，已脱敏")[0])
    return pack


class _JobCancelled(Exception):
    """构建任务被主动取消或服务关闭时用于协同中止提取流程。"""


class BuildJobs:
    """One isolated cache per random job ID. Never expose credentials, prompts or server paths."""

    def __init__(self, settings):
        self.settings = settings
        self.pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="studio")
        self.lock = Lock()
        self.jobs = {}
        self._closed = False

    def close(self):
        with self.lock:
            self._closed = True
            for job in self.jobs.values():
                job["cancelled"] = True
                future = job.get("future")
                if future is not None:
                    future.cancel()
            self.jobs.clear()
        self.pool.shutdown(wait=False, cancel_futures=True)

    def _prune(self):
        now = time.monotonic()
        for key, job in list(self.jobs.items()):
            if job["state"] in ("done", "failed") and now - job.get("updated", 0) > 1800:
                del self.jobs[key]

    def _get(self, key):
        self._prune()
        if key not in self.jobs:
            raise HTTPException(404, "任务已过期，请重新构建")
        return self.jobs[key]

    def submit(self, data=None, key=None):
        episodes = None
        if not key:
            if not valid_pack_id(data.pack_id) or not data.title.strip():
                raise HTTPException(422, "请检查知识包 ID 和标题")
            episodes = data.parse()
        with self.lock:
            if self._closed:
                raise HTTPException(503, "服务正在关闭，无法提交任务")
            self._prune()
            is_new = key is None
            if key:
                job = self._get(key)
                if job["state"] != "failed":
                    raise HTTPException(409, "只有失败的任务可以续跑")
                previous_error = job.get("error")
                previous_updated = job.get("updated", time.monotonic())
            else:
                if len(self.jobs) >= 8:
                    raise HTTPException(429, "任务队列已满，请清理已完成任务")
                key = secrets.token_urlsafe(24)
                job = self.jobs[key] = dict(data=data, cache={}, calls=0, tokens=0)
                previous_error = None
                previous_updated = time.monotonic()
            job.update(
                state="queued", done=0, total=0, error=None, result=None,
                cancelled=False, updated=time.monotonic(), future=None,
            )
            try:
                future = self.pool.submit(self._run, job, episodes)
            except RuntimeError as exc:
                if is_new:
                    self.jobs.pop(key, None)
                else:
                    job.update(state="failed", error=previous_error, updated=previous_updated)
                raise HTTPException(503, "服务正在关闭，无法提交任务") from exc
            job["future"] = future
            return {"id": key}

    def _run(self, job, episodes=None):
        with self.lock:
            if self._closed or job.get("cancelled"):
                job.update(state="failed", error="任务已取消", updated=time.monotonic(), future=None)
                return
            job.update(state="running", updated=time.monotonic())

        builder = PackBuilder(self.settings)
        builder.scene_cache = job["cache"]

        def progress(done, total):
            with self.lock:
                if self._closed or job.get("cancelled"):
                    raise _JobCancelled()
                job.update(done=done, total=total, updated=time.monotonic())

        builder.progress = progress
        try:
            result = _build(job["data"], self.settings, builder, episodes=episodes)
        except _JobCancelled:
            with self.lock:
                job.update(
                    state="failed", error="任务已取消", updated=time.monotonic(), future=None,
                    calls=job["calls"] + builder.calls, tokens=job["tokens"] + builder.tokens,
                )
        except Exception as exc:
            error = exc.detail if isinstance(exc, HTTPException) else "提取失败，请核对模型配置及字幕"
            with self.lock:
                job.update(
                    state="failed", error=error, updated=time.monotonic(), future=None,
                    calls=job["calls"] + builder.calls, tokens=job["tokens"] + builder.tokens,
                )
        else:
            with self.lock:
                if self._closed or job.get("cancelled"):
                    job.update(
                        state="failed", error="任务已取消", updated=time.monotonic(), future=None,
                        calls=job["calls"] + builder.calls, tokens=job["tokens"] + builder.tokens,
                    )
                    return
                result["input"] = job["data"].model_dump()
                result["usage"]["calls"] += job["calls"]
                result["usage"]["tokens"] += job["tokens"]
                job.update(state="done", result=result, data=None, cache={}, updated=time.monotonic(), future=None)

    def status(self, key):
        with self.lock:
            job = self._get(key)
            return {k: job.get(k) for k in ("state", "done", "total", "error", "result")}

    def cancel(self, key):
        with self.lock:
            job = self._get(key)
            if job["state"] not in ("queued", "running"):
                raise HTTPException(409, "只有排队或运行中的任务可以取消")
            job["cancelled"] = True
            job["updated"] = time.monotonic()
            future = job.get("future")
            if future is not None and future.cancel():
                job.update(state="failed", error="任务已取消", future=None)
            return {"id": key, "cancelled": True, "state": job["state"]}

    def remove(self, key):
        with self.lock:
            job = self._get(key)
            if job["state"] == "queued":
                future = job.get("future")
                if future is None or not future.cancel():
                    raise HTTPException(409, "任务运行中，请先取消")
            elif job["state"] == "running":
                raise HTTPException(409, "任务运行中，请先取消")
            job["cancelled"] = True
            del self.jobs[key]


@router.post("/api/studio/jobs", status_code=202)
def start_job(data: Build, request: Request):
    return request.app.state.jobs.submit(data)


@router.get("/api/studio/jobs/{key}")
def job_status(key: str, request: Request):
    return request.app.state.jobs.status(key)


@router.post("/api/studio/jobs/{key}/retry", status_code=202)
def retry_job(key: str, request: Request):
    return request.app.state.jobs.submit(key=key)


@router.post("/api/studio/jobs/{key}/cancel")
def cancel_job(key: str, request: Request):
    return request.app.state.jobs.cancel(key)


@router.delete("/api/studio/jobs/{key}")
def forget_job(key: str, request: Request):
    request.app.state.jobs.remove(key)
    return {"removed": True}


@router.post("/api/studio/check")
def quality(data: Export):
    pack = _verify(data)
    total = sum(len(cues) for _, cues in data.parse().values())
    cited = {(f.evidence.source, n) for f in pack.facts for n in f.evidence.cue_ids}
    approved_set = set(data.approved)
    return {"facts": len(pack.facts), "events": len(pack.events),
            "timed": sum(f.revealed_at_ms is not None for f in pack.facts),
            "approved": sum(f.id in approved_set for f in pack.facts),
            "cited": len(cited), "total": total}


class Simulation(BaseModel):
    enable_semantic: bool = True
    pack: SpoilerPack
    text: str = Field(min_length=1, max_length=500)
    episode: int = Field(ge=1)
    position_ms: Millis | None = None


class DraftStore:
    """Read-only projection of an unpublished draft. Never replace the viewer's pack."""

    def __init__(self, pack):
        self.pack = pack

    def get_pack_meta(self, _):
        return self.pack

    def get_timed_scenes(self, _, episode):
        return [(f.revealed_at_ms, f.summary, f.entity_ids) for f in self.pack.facts
                if f.revealed_at_ep == episode and f.revealed_at_ms is not None]

    def get_events(self, _):
        return self.pack.events

    def get_future_spoiler_terms(self, _, episode: int, position_ms: int | None = None) -> list[SpoilerTerm]:
        cutoff = moment(episode, position_ms)
        terms = list(self.pack.spoiler_lexicon)
        for e in self.pack.entities:
            terms.append(SpoilerTerm(
                term=e.name, revealed_at_ep=e.revealed_at_ep, revealed_at_ms=e.revealed_at_ms,
                category="future_entity", entity_id=e.id,
            ))
            for a in e.aliases:
                terms.append(SpoilerTerm(
                    term=a.alias, revealed_at_ep=a.revealed_at_ep, revealed_at_ms=a.revealed_at_ms,
                    category="future_alias", entity_id=e.id,
                ))
        return [t for t in terms if moment(t.revealed_at_ep, t.revealed_at_ms) > cutoff]


@router.post("/api/studio/simulate")
async def simulate(data: Simulation, request: Request):
    if not data.text.strip():
        raise HTTPException(422, "请输入弹幕内容")
    if data.episode > data.pack.total_episodes or not valid_pack_id(data.pack.pack_id):
        raise HTTPException(422, "作品或集数无效")
    if len(data.pack.model_dump_json()) > _MAX_SIMULATE_PACK_BYTES:
        raise HTTPException(413, "草稿知识包过大，请精简后再模拟")
    state = request.app.state
    shield = DanmakuShield(DraftStore(data.pack), state.settings, state.danmaku_shield.l2_scorer,
                           enable_semantic=data.enable_semantic)
    try:
        result = await shield.filter_batch(DanmakuFilterRequest(
            pack_id=data.pack.pack_id, episode=data.episode, position_ms=data.position_ms,
            items=[DanmakuItem(text=data.text)],
        ))
    finally:
        await shield.llm.aclose()
    decision = result.decisions[0]
    for event in data.pack.events:
        if decision.reason == f"命中未揭晓事件 {event.id}":
            terms = " + ".join(" / ".join(group) for group in event.groups)
            when = "集末" if event.revealed_at_ms is None else f"{event.revealed_at_ms / 1000:.3f} 秒"
            decision.reason = f"命中组合「{terms}」，第 {event.revealed_at_ep} 集 {when} 解锁"
            break
    return decision
