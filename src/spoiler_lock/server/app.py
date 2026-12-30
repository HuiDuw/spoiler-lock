"""SpoilerLock FastAPI 后端服务。"""

from __future__ import annotations

from contextlib import asynccontextmanager
import logging
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

from spoiler_lock import __version__
from spoiler_lock.config import Settings, get_settings
from spoiler_lock.danmaku.shield import DanmakuShield, get_sample_danmakus
from spoiler_lock.engine.qa_engine import AntiSpoilerQAEngine
from spoiler_lock.schemas import (
    ArenaRequest,
    ArenaResponse,
    DanmakuFilterRequest,
    DanmakuFilterResponse,
    DanmakuItem,
    GraphSnapshot,
    PackSummary,
    QARequest,
    QAResponse,
    RecapRequest,
    RecapResponse,
)
from spoiler_lock.server.studio import BuildJobs, router as studio_router
from spoiler_lock.store.hybrid_retriever import build_embedder
from spoiler_lock.store.temporal_store import TemporalStore

_STATIC_DIR = Path(__file__).resolve().parent / "static"
_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}
_WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
_EXTENSION_PROBE = "/api/extension/check"
_EXTENSION_POSTS = {_EXTENSION_PROBE, "/api/danmaku/filter", "/api/qa", "/api/recap"}
_logger = logging.getLogger(__name__)


def _paired_extension(request: Request, extension_id: str) -> bool:
    """Only the selected browser origin may call the three player APIs locally."""
    if not extension_id or request.method != "POST" or request.url.path not in _EXTENSION_POSTS:
        return False
    if request.headers.getlist("origin") != [f"chrome-extension://{extension_id}"]:
        return False
    if not request.client or request.client.host not in _LOOPBACK_HOSTS:
        return False
    try:
        host = request.url.hostname
    except ValueError:
        return False
    return (
        host in _LOOPBACK_HOSTS
        and request.headers.get("sec-fetch-site", "").lower() in {"", "none"}
        and request.headers.get("content-type", "").split(";")[0].strip().lower() == "application/json"
    )


def _apply_security_headers(response) -> None:
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("X-Frame-Options", "DENY")


def create_app(settings: Settings | None = None) -> FastAPI:
    """构建并初始化 FastAPI 应用实例，方便测试注入自定义配置。"""
    cfg = settings or get_settings()
    store = TemporalStore(cfg.db_path, embedder=build_embedder(cfg))
    store.ingest_from_dir(cfg.packs_dir)
    if cfg.hub_packs_dir and Path(cfg.hub_packs_dir).exists():
        store.ingest_from_dir(cfg.hub_packs_dir)
    ingested_on_init = True
    qa_engine = AntiSpoilerQAEngine(store=store, settings=cfg)
    danmaku_shield = DanmakuShield(store=store, settings=cfg)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        nonlocal ingested_on_init
        if ingested_on_init:
            # 紧随 create_app 初始化的首次启动无需立刻重复扫描同批目录
            ingested_on_init = False
        else:
            store.ingest_from_dir(cfg.packs_dir)
            if cfg.hub_packs_dir and Path(cfg.hub_packs_dir).exists():
                store.ingest_from_dir(cfg.hub_packs_dir)
        try:
            yield
        finally:
            _app.state.jobs.close()
            await qa_engine.llm.aclose()
            await danmaku_shield.llm.aclose()

    app = FastAPI(
        title="SpoilerLock API",
        version=__version__,
        description="进度锁死型防剧透动漫伴看与 B 站弹幕防剧透引擎",
        lifespan=lifespan,
    )
    app.state.store = store
    app.state.qa_engine = qa_engine
    app.state.danmaku_shield = danmaku_shield
    app.state.settings = cfg
    app.state.jobs = BuildJobs(cfg)
    app.include_router(studio_router)
    app.mount('/studio-assets', StaticFiles(directory=_STATIC_DIR / 'studio'), name='studio-assets')

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next):
        if request.url.path.startswith("/api/") and request.method in _WRITE_METHODS:
            reject_detail: str | None = None
            if _paired_extension(request, cfg.extension_id):
                pass
            elif request.url.path == _EXTENSION_PROBE:
                reject_detail = "未允许此扩展，请从扩展设置复制启动命令。"
            elif (request.headers.get("sec-fetch-site") or "").strip().lower() == "cross-site":
                reject_detail = "已拒绝跨站请求"
            else:
                origin = (request.headers.get("origin") or "").strip()
                if origin:
                    if origin.lower() == "null":
                        reject_detail = "已拒绝非本地来源的请求"
                    else:
                        try:
                            parsed_origin = urlparse(origin)
                        except ValueError:
                            parsed_origin = None
                        origin_host = (parsed_origin.hostname or "").lower() if parsed_origin else ""
                        if (
                            parsed_origin is None
                            or parsed_origin.scheme not in {"http", "https"}
                            or origin_host not in _LOOPBACK_HOSTS
                        ):
                            reject_detail = "已拒绝非本地来源的请求"
            if reject_detail is not None:
                denied = JSONResponse(status_code=403, content={"detail": reject_detail})
                _apply_security_headers(denied)
                return denied
        response = await call_next(request)
        _apply_security_headers(response)
        return response

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        _logger.exception("未处理的内部异常: %s", type(exc).__name__)
        return JSONResponse(status_code=500, content={"detail": "服务内部错误"})

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "llm_mode": cfg.llm_mode}

    @app.post(_EXTENSION_PROBE)
    async def check_extension() -> dict[str, str | int]:
        """Exercise the same origin policy as real requests, without running a model."""
        return {"status": "ok", "llm_mode": cfg.llm_mode, "extension_api": 1}

    @app.get("/api/stats/summary")
    async def stats_summary() -> dict:
        return {
            "version": __version__,
            "llm_mode": cfg.llm_mode,
            "embedding_mode": cfg.embedding_mode,
            "int8_ready": bool(getattr(danmaku_shield.l2_scorer, "available", False)),
            **store.get_stats_summary(),
        }

    @app.get("/", include_in_schema=False)
    async def index():
        index_file = _STATIC_DIR / "index.html"
        if not index_file.exists():
            raise HTTPException(status_code=404, detail="前端页面缺失")
        return FileResponse(index_file)

    @app.get("/api/packs", response_model=list[PackSummary])
    async def list_packs() -> list[PackSummary]:
        # Freeform descriptions are author notes and may name the very twists being protected.
        return [p.model_copy(update={"description": f"全 {p.total_episodes} 集 · 按观看进度解锁"})
                for p in store.list_packs()]

    @app.get("/api/packs/{pack_id}/graph", response_model=GraphSnapshot)
    async def get_graph(
        pack_id: str,
        position_ms: int | None = Query(default=None, ge=0, le=2147483647),
        episode: int = Query(default=1, ge=1, description="当前观影集数进度"),
    ) -> GraphSnapshot:
        try:
            return store.get_graph_snapshot(pack_id, episode, position_ms)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail="未找到指定的知识包") from exc

    @app.post("/api/qa", response_model=QAResponse)
    async def ask_qa(req: QARequest) -> QAResponse:
        try:
            return await qa_engine.answer(req)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail="未找到指定的知识包或请求参数无效") from exc

    @app.post("/api/qa/stream")
    async def ask_qa_stream(req: QARequest) -> StreamingResponse:
        try:
            store.get_pack_meta(req.pack_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail="未找到指定的知识包") from exc
        return StreamingResponse(
            qa_engine.stream_answer(req),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.post("/api/arena", response_model=ArenaResponse)
    async def compare_arena(req: ArenaRequest) -> ArenaResponse:
        try:
            return await qa_engine.compare_arena(req)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail="未找到指定的知识包或请求参数无效") from exc

    @app.post("/api/recap", response_model=RecapResponse)
    async def build_recap(req: RecapRequest) -> RecapResponse:
        try:
            return await qa_engine.recap(req)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail="未找到指定的知识包或请求参数无效") from exc

    @app.post("/api/danmaku/filter", response_model=DanmakuFilterResponse)
    async def filter_danmaku(req: DanmakuFilterRequest) -> DanmakuFilterResponse:
        try:
            result = await danmaku_shield.filter_batch(req)
            for decision in result.decisions:
                if decision.blocked:
                    decision.text = ""
                    decision.reason = "已隐藏可能的剧透"
                    decision.matched_terms = []
            return result
        except ValueError as exc:
            raise HTTPException(status_code=404, detail="未找到指定的知识包或请求参数无效") from exc

    @app.get("/api/danmaku/samples", response_model=list[DanmakuItem])
    async def danmaku_samples(pack_id: str = Query(default="steins_gate")) -> list[DanmakuItem]:
        return get_sample_danmakus(pack_id, store=store)

    return app


app = create_app()
