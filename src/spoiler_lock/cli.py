"""SpoilerLock 命令行工具（基于 Typer + Rich）。"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

import typer
import uvicorn
from pydantic import ValidationError
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from spoiler_lock import __version__
from spoiler_lock.builder.pack_builder import (
    AntiSpoilerPackAuditor,
    PackBuilder,
    valid_pack_id,
    validate_pack_invariants,
)
from spoiler_lock.catalog_coverage import genre_coverage
from spoiler_lock.config import PROJECT_ROOT, get_settings
from spoiler_lock.danmaku.onnx_scorer import OnnxDanmakuScorer
from spoiler_lock.engine.qa_engine import AntiSpoilerQAEngine
from spoiler_lock.pack_coverage import coverage_totals, fact_episodes, missing_ranges
from spoiler_lock.schemas import QARequest, RecapRequest, SpoilerPack
from spoiler_lock.store.temporal_store import TemporalStore

app = typer.Typer(
    name="spoiler-lock",
    help="SpoilerLock：进度锁死型防剧透动漫伴看与 B 站弹幕防剧透引擎",
    no_args_is_help=True,
)
console = Console()


def _load_store(include_hub: bool = False, pack_id: str | None = None) -> TemporalStore:
    import json

    settings = get_settings()
    store = TemporalStore(settings.db_path)
    store.ingest_from_dir(settings.packs_dir)
    hub_dir = PROJECT_ROOT / "hub" / "packs"
    if include_hub and hub_dir.exists():
        store.ingest_from_dir(hub_dir)
    elif pack_id and valid_pack_id(pack_id) and hub_dir.exists():
        candidate = hub_dir / f"{pack_id}.json"
        if candidate.is_file():
            pack = SpoilerPack.model_validate(json.loads(candidate.read_text(encoding="utf-8")))
            store.ingest_pack(pack)
    return store


@app.command("init-db")
def init_db(
    include_hub: bool = typer.Option(False, "--include-hub", help="同时导入 hub/packs 下的全部可选知识包"),
) -> None:
    """初始化本地 SQLite 数据库并导入所有知识包。"""
    settings = get_settings()
    store = TemporalStore(settings.db_path)
    count = store.ingest_from_dir(settings.packs_dir)
    if include_hub:
        hub_dir = PROJECT_ROOT / "hub" / "packs"
        if hub_dir.exists():
            count += store.ingest_from_dir(hub_dir)
    console.print(f"[green]已成功初始化数据库并导入 {count} 个时间切片知识包 -> {settings.db_path}[/green]")


@app.command("ask")
def ask(
    query: str = typer.Argument(..., help="想向动漫伴看助手提问的问题"),
    pack: str = typer.Option("steins_gate", "--pack", "-p", help="知识包 ID"),
    ep: int = typer.Option(..., "--ep", "-e", min=1, help="已看完集数（指定 --at-sec 时表示正在观看的集数）"),
    at_sec: float | None = typer.Option(None, "--at-sec", min=0.0, help="正在观看该集时的播放秒数（秒级解锁）"),
    no_mask: bool = typer.Option(False, "--no-mask", help="关闭实体盲化调试开关"),
    leaky_demo: bool = typer.Option(False, "--leaky-demo", help="模拟管不住嘴的大模型以演示护栏拦截"),
    include_hub: bool = typer.Option(False, "--include-hub", help="加载全部 Knowledge Hub 可选知识包"),
) -> None:
    """在严格锁死观影集数或播放秒数的前提下进行防剧透问答。"""
    settings = get_settings()
    store = _load_store(include_hub=include_hub, pack_id=pack)
    engine = AntiSpoilerQAEngine(store=store, settings=settings)

    async def _run_ask():
        try:
            position_ms = round(at_sec * 1000) if at_sec is not None else None
            req = QARequest(
                pack_id=pack,
                episode=ep,
                position_ms=position_ms,
                query=query,
                enable_masking=not no_mask,
                simulate_leaky_llm=leaky_demo,
            )
            return await engine.answer(req)
        finally:
            await engine.llm.aclose()

    try:
        resp = asyncio.run(_run_ask())
    except (ValueError, ValidationError) as exc:
        typer.echo(f"参数或知识包错误：{exc}", err=True)
        raise typer.Exit(code=1) from exc

    pos_tag = f" ({at_sec:.1f}s)" if at_sec is not None else ""
    title = f"SpoilerLock · {pack} · 锁定进度 EP{resp.episode:02d}{pos_tag} · 耗时 {resp.latency_ms}ms"
    console.print(Panel(resp.answer, title=title, border_style="yellow" if resp.guardrail_report.passed else "red"))


@app.command("recap")
def recap(
    pack: str = typer.Option("steins_gate", "--pack", "-p", help="知识包 ID"),
    from_ep: int = typer.Option(1, "--from-ep", min=1, help="起始集数"),
    to_ep: int = typer.Option(..., "--to-ep", min=1, help="已看完集数（指定 --at-sec 时表示正在观看的集数）"),
    at_sec: float | None = typer.Option(None, "--at-sec", min=0.0, help="当前集播放秒数（秒级解锁）"),
    include_hub: bool = typer.Option(False, "--include-hub", help="加载全部 Knowledge Hub 可选知识包"),
) -> None:
    """生成严格按集数和秒数锁死的无剧透前情提要（Recap）。"""
    settings = get_settings()
    store = _load_store(include_hub=include_hub, pack_id=pack)
    engine = AntiSpoilerQAEngine(store=store, settings=settings)

    async def _run_recap():
        try:
            position_ms = round(at_sec * 1000) if at_sec is not None else None
            return await engine.recap(
                RecapRequest(pack_id=pack, from_ep=from_ep, to_ep=to_ep, position_ms=position_ms)
            )
        finally:
            await engine.llm.aclose()

    try:
        resp = asyncio.run(_run_recap())
    except (ValueError, ValidationError) as exc:
        typer.echo(f"参数或知识包错误：{exc}", err=True)
        raise typer.Exit(code=1) from exc
    console.print(
        Panel(
            resp.summary,
            title=f"SpoilerLock Recap · 《{resp.title}》 EP{resp.from_ep:02d}~EP{resp.to_ep:02d}",
            border_style="green",
        )
    )

    if not resp.guardrail_report.passed:
        console.print("[red]第三层护栏已阻断违规输出，触发细节：[/red]")
        for v in resp.guardrail_report.violations:
            console.print(f"  - {v}")

    if resp.active_characters:
        console.print(f"[cyan]已解锁角色 ({len(resp.active_characters)})：[/cyan]" + "、".join(c.name for c in resp.active_characters))
    if resp.open_foreshadowings:
        console.print(f"[yellow]待解伏笔 ({len(resp.open_foreshadowings)})：[/yellow]")
        for fs in resp.open_foreshadowings:
            console.print(f"  - {fs.title}")


@app.command("graph")
def graph(
    pack: str = typer.Option("steins_gate", "--pack", "-p", help="知识包 ID"),
    ep: int = typer.Option(..., "--ep", "-e", min=1, help="已看完集数（指定 --at-sec 时表示正在观看的集数）"),
    at_sec: float | None = typer.Option(None, "--at-sec", min=0.0, help="正在观看该集时的播放秒数（秒级解锁）"),
    include_hub: bool = typer.Option(False, "--include-hub", help="加载全部 Knowledge Hub 可选知识包"),
) -> None:
    """查看截至指定集数或播放秒数已解锁的角色、关系与伏笔状态。"""
    store = _load_store(include_hub=include_hub, pack_id=pack)
    position_ms = round(at_sec * 1000) if at_sec is not None else None
    try:
        snap = store.get_graph_snapshot(pack, ep, position_ms)
    except ValueError as exc:
        typer.echo(f"参数或知识包错误：{exc}", err=True)
        raise typer.Exit(code=1) from exc

    pos_tag = f" ({at_sec:.1f}s)" if at_sec is not None else ""
    console.print(f"\n[bold yellow]《{snap.title}》截至 EP{snap.episode:02d}/{snap.total_episodes}{pos_tag} 知识快照[/bold yellow]")

    node_table = Table(title="已登场实体与别名")
    node_table.add_column("ID", style="cyan")
    node_table.add_column("名称", style="bold white")
    node_table.add_column("已解锁别名", style="green")
    for n in snap.nodes:
        node_table.add_row(n.id, n.name, ", ".join(n.aliases) or "-")
    console.print(node_table)

    edge_table = Table(title="当前有效人物关系")
    edge_table.add_column("来源")
    edge_table.add_column("目标")
    edge_table.add_column("关系", style="yellow")
    edge_table.add_column("生效集数")
    for e in snap.edges:
        edge_table.add_row(e.source, e.target, e.relation, f"EP{e.valid_from_ep}+")
    console.print(edge_table)

    fs_table = Table(title="伏笔追踪状态")
    fs_table.add_column("伏笔")
    fs_table.add_column("状态")
    for fs in snap.foreshadowings:
        st = f"[green]EP{fs.resolved_ep} 已回收[/green]" if fs.status == "resolved" else f"[yellow]EP{fs.planted_ep} 埋设·未回收[/yellow]"
        fs_table.add_row(fs.title, st)
    console.print(fs_table)


@app.command("serve")
def serve(
    host: str = typer.Option("127.0.0.1", "--host", help="监听地址"),
    port: int = typer.Option(8000, "--port", help="监听端口"),
    include_hub: bool = typer.Option(False, "--include-hub", help="同时加载 hub/packs 下的全部可选知识包"),
    extension_id: str = typer.Option("", "--extension-id", help="仅允许这个浏览器扩展 ID 使用本机弹幕、问答和回顾"),
) -> None:
    """启动 FastAPI 服务与世界线防剧透交互工作台。"""
    if extension_id and not re.fullmatch(r"[a-p]{32}", extension_id):
        raise typer.BadParameter("请从扩展的引擎设置复制 32 位扩展 ID。", param_hint="--extension-id")
    settings = get_settings()
    if extension_id:
        settings.extension_id = extension_id
    if host.strip().lower() not in {"127.0.0.1", "localhost", "::1", "[::1]"}:
        if settings.extension_id:
            raise typer.BadParameter("启用扩展连接时，请仅监听本机回环地址。", param_hint="--host")
        console.print(
            f"[bold yellow]安全警告：服务监听在非回环地址 {host}:{port}，且接口默认无鉴权。"
            "请勿直接暴露至公网，或置于受控反向代理/防火墙后使用。[/bold yellow]"
        )
    host = "::1" if host == "[::1]" else host
    display = "[::1]" if host == "::1" else host
    application = "spoiler_lock.server.app:app"
    if include_hub or settings.extension_id:
        from spoiler_lock.server.app import create_app

        if include_hub:
            settings.hub_packs_dir = str(PROJECT_ROOT / "hub" / "packs")
        application = create_app(settings)
    console.print(f"启动 SpoilerLock 工作台 http://{display}:{port}", markup=False)
    if settings.extension_id:
        console.print(f"已允许本机扩展 {settings.extension_id} 连接", markup=False)
    else:
        console.print("如需连接浏览器扩展，请从弹窗的引擎设置复制带有 --extension-id 的启动命令。")
    uvicorn.run(application, host=host, port=port, reload=False)


@app.command("build-pack")
def build_pack(
    input_dir: Path = typer.Option(..., "--input", "-i", help="分集字幕(.srt/.ass/.vtt)或剧情文本(.txt)所在目录"),
    pack_id: str = typer.Option(..., "--pack-id", "-p", help="生成的知识包英文 ID（如 madoka_magica）"),
    title: str = typer.Option(..., "--title", "-t", help="番剧中文名称（如 魔法少女小圆）"),
    output: Path | None = typer.Option(None, "--output", "-o", help="输出 JSON 路径，默认写入 data/packs/<pack_id>.json"),
    characters: str = typer.Option("", "--characters", "-c", help="可选：逗号分隔的核心角色名列表，用于锚定人物"),
    llm: bool = typer.Option(False, "--llm", help="按场景调用已配置的 OpenAI 兼容服务"),
    allow_fallback: bool = typer.Option(False, "--allow-fallback", help="AI 提取失败时允许整包改用离线方式"),
    retries: int = typer.Option(1, "--retries", min=0, max=5, help="每个失败片段的重试次数"),
    checkpoint: Path | None = typer.Option(None, "--checkpoint", help="复用已校验的 AI 场景结果，目录含剧情文本"),
) -> None:
    """从本地分集字幕或剧情文本目录自动构建标准 SpoilerPack 知识包。"""
    settings = get_settings()
    builder = PackBuilder(settings=settings)
    char_list = [c.strip() for c in characters.split(",") if c.strip()] if characters else []
    mode = "openai" if llm else "heuristic"

    try:
        pack = builder.build_from_dir(
            input_dir, pack_id, title, mode, char_list,
            allow_fallback=allow_fallback, retries=retries, checkpoint=checkpoint,
        )
    except ValueError as exc:
        typer.echo(f"构建失败：{exc}", err=True)
        raise typer.Exit(code=1) from exc
    for warning in builder.warnings:
        typer.echo(warning, err=True)
    target_path = output or (Path(settings.packs_dir) / f"{pack_id}.json")
    saved = builder.save_pack(pack, target_path)

    # 校验可被 TemporalStore 正常导入
    store = TemporalStore(settings.db_path)
    store.ingest_pack(pack)

    table = Table(title=f"知识包构建完成: 《{pack.title}》")
    table.add_column("项目", style="cyan")
    table.add_column("值", style="green")
    table.add_row("输出文件", str(saved))
    table.add_row("实际构建模式", builder.actual_mode)
    for ep, stats in builder.coverage.items():
        table.add_row(f"EP{ep:02d} 引用覆盖", f"{stats['cited']}/{stats['cues']} 条字幕，{stats['facts']} 条事实")
    table.add_row("总集数", str(pack.total_episodes))
    table.add_row("识别实体数", str(len(pack.entities)))
    timed_facts = sum(1 for f in pack.facts if f.revealed_at_ms is not None)
    table.add_row("分集事实数", f"{len(pack.facts)}（其中带毫秒时间轴 {timed_facts} 条）")
    table.add_row("自动生成关系边", str(len(pack.edges)))
    if builder.last_audit_report is not None:
        table.add_row("第二阶段自检清洗", f"核查 {builder.last_audit_report.checked_facts} 条事实，自动脱敏 {builder.last_audit_report.sanitized_count} 处")
    console.print(table)


@app.command("eval")
def run_eval_cmd() -> None:
    """运行自动化防剧透 QA 与弹幕三级漏斗评测集。"""
    import subprocess
    import sys

    eval_script = PROJECT_ROOT / "eval" / "run_eval.py"
    if not eval_script.exists():
        console.print(f"[red]未找到评测脚本: {eval_script}[/red]")
        raise typer.Exit(code=1)
    raise typer.Exit(code=subprocess.call([sys.executable, str(eval_script)]))


@app.command("doctor")
def doctor(
    as_json: bool = typer.Option(False, "--json", help="以 JSON 格式输出体检结果"),
) -> None:
    """一键自检知识包、Hub 目录摘要、离线题材索引与同源 INT8 推理引擎。"""
    import hashlib
    import json
    import time

    auditor = AntiSpoilerPackAuditor()
    pack_dirs = [PROJECT_ROOT / "data" / "packs", PROJECT_ROOT / "hub" / "packs"]
    checked_packs = []
    pack_errors = []
    seen_ids: dict[str, str] = {}
    for d in pack_dirs:
        if not d.exists():
            continue
        for p in sorted(d.glob("*.json")):
            try:
                pack = SpoilerPack.model_validate(json.loads(p.read_text(encoding="utf-8")))
                if pack.pack_id in seen_ids:
                    pack_errors.append(f"{p.name}: 重复 pack_id「{pack.pack_id}」(与 {seen_ids[pack.pack_id]} 冲突)")
                else:
                    seen_ids[pack.pack_id] = p.name
                inv_errors = validate_pack_invariants(pack, p.name)
                _, rep = auditor.audit_and_clean(pack)
                findings = [*inv_errors, *rep.findings]
                if findings:
                    pack_errors.extend(findings if inv_errors else [f"{p.name}: {rep.findings[0]}"])
                checked_packs.append((pack.total_episodes, len(fact_episodes(pack))))
            except Exception as exc:
                pack_errors.append(f"{p.name}: {exc}")

    assets = PROJECT_ROOT / "extension" / "assets"
    registry_path = assets / "registry.json"
    hub_catalog_path = PROJECT_ROOT / "hub" / "catalog.json"
    registry_ok = registry_path.exists() and hub_catalog_path.exists()
    try:
        genres = genre_coverage(assets)
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError):
        genres = None
    extension_assets_ok = genres is not None and all(
        (assets / name).is_file()
        for name in ("textcnn_int8.bin", "packs_bundle.json", "pack_coverage.json")
    )
    hub_count = 0
    hub_rev = 0
    sha256_mismatches: list[str] = []
    if registry_ok:
        reg = json.loads(registry_path.read_text(encoding="utf-8"))
        cat = json.loads(hub_catalog_path.read_text(encoding="utf-8"))
        hub_count = len(reg.get("packs", []))
        hub_rev = int(reg.get("revision", 0))
        registry_ok = hub_count == len(cat.get("packs", {})) and hub_rev == int(cat.get("revision", 0))
        for entry in reg.get("packs", []):
            pid = str(entry.get("id", ""))
            if not valid_pack_id(pid):
                sha256_mismatches.append(f"{pid}: 非法知识包 ID")
                continue
            pack_dir = PROJECT_ROOT / ("data/packs" if entry.get("builtin") else "hub/packs")
            pack_path = pack_dir / f"{pid}.json"
            if not pack_path.is_file():
                sha256_mismatches.append(f"{pid}: 文件缺失")
                continue
            digest = hashlib.sha256(pack_path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            if digest != entry.get("sha256"):
                sha256_mismatches.append(f"{pid}: SHA-256 不匹配")
    hub_sha256_ok = registry_ok and not sha256_mismatches

    scorer = OnnxDanmakuScorer()
    samples = ["作画好稳", "主角后面会死", "OP真好听", "真凶就是他", "笑死了"] * 2
    t0 = time.perf_counter()
    for text in samples:
        scorer.score(text, episode=1, future_terms=[])
    avg_ms = round((time.perf_counter() - t0) * 1000 / len(samples), 3)
    int8_ready = bool(scorer.available and (scorer._session is not None or scorer._int8_weights is not None))

    ok = not pack_errors and hub_sha256_ok and int8_ready and extension_assets_ok
    coverage = coverage_totals(checked_packs)
    report = {
        "version": __version__,
        "ok": ok,
        "packs_checked": len(checked_packs),
        "coverage": coverage,
        "pack_errors": pack_errors,
        "hub_revision": hub_rev,
        "hub_packs": hub_count,
        "registry_synced": registry_ok,
        "hub_sha256_ok": hub_sha256_ok,
        "sha256_mismatches": sha256_mismatches,
        "extension_assets_ok": extension_assets_ok,
        "genre_coverage": genres,
        "int8_ready": int8_ready,
        "int8_avg_ms": avg_ms,
    }
    if as_json:
        typer.echo(json.dumps(report, ensure_ascii=False))
    else:
        table = Table(title=f"SpoilerLock Doctor · v{__version__}")
        table.add_column("检查项", style="cyan")
        table.add_column("状态", style="green" if ok else "red")
        table.add_row("知识包审计", f"{len(checked_packs)} 部通过，{len(pack_errors)} 处异常")
        table.add_row("有剧情事实的集数", f"{coverage['fact_episodes']}/{coverage['episodes']} 集（{coverage['percent']}%）")
        table.add_row("Hub 目录一致性", f"r{hub_rev} · {hub_count} 部（{'同步' if registry_ok else '不同步'}）")
        table.add_row("Hub SHA-256 校验", "全量一致" if hub_sha256_ok else f"{len(sha256_mismatches)} 项异常")
        table.add_row("扩展离线资产", "齐全" if extension_assets_ok else "缺失或无效")
        table.add_row("离线题材索引", f"{genres['tagged']}/{genres['subjects']} 部（{genres['percent']}%）"
                      if genres else "请检查番表与题材索引是否齐全、版本一致")
        table.add_row("同源 INT8 推理", f"{'就绪' if int8_ready else '未就绪'} · 平均 {avg_ms} ms/条")
        console.print(table)
    if not ok:
        raise typer.Exit(code=1)


@app.command("audit")
def audit(
    target: Path = typer.Argument(..., help="待审计的知识包 JSON 文件或目录"),
    as_json: bool = typer.Option(False, "--json", help="以 JSON 格式输出审计报告"),
) -> None:
    """对本地知识包文件或目录执行 Schema 与零前向泄露审计。"""
    import json

    if target.is_file():
        files = [target]
    elif target.is_dir():
        files = sorted(target.glob("*.json"))
    else:
        typer.echo(f"目标路径不存在: {target}", err=True)
        raise typer.Exit(code=1)

    if not files:
        typer.echo(f"未在目标目录找到 *.json 知识包: {target}", err=True)
        raise typer.Exit(code=1)

    auditor = AntiSpoilerPackAuditor()
    seen_ids: dict[str, str] = {}
    results: list[dict] = []

    for fp in files:
        try:
            pack = SpoilerPack.model_validate(json.loads(fp.read_text(encoding="utf-8")))
            inv_errors = validate_pack_invariants(pack, fp.name)
            _, rep = auditor.audit_and_clean(pack)
            findings = [*inv_errors, *rep.findings]
            if pack.pack_id in seen_ids:
                findings.append(f"重复 pack_id「{pack.pack_id}」(与 {seen_ids[pack.pack_id]} 冲突)")
            else:
                seen_ids[pack.pack_id] = fp.name
            results.append({
                "file": fp.name,
                "pack_id": pack.pack_id,
                "title": pack.title,
                "episodes": pack.total_episodes,
                "entities": len(pack.entities),
                "facts": len(pack.facts),
                "events": len(pack.events),
                "terms": len(pack.spoiler_lexicon),
                "findings": findings,
                "ok": len(findings) == 0,
            })
        except Exception as exc:
            results.append({
                "file": fp.name,
                "pack_id": "",
                "title": "",
                "episodes": 0,
                "entities": 0,
                "facts": 0,
                "events": 0,
                "terms": 0,
                "findings": [str(exc)],
                "ok": False,
            })

    ok = all(item["ok"] for item in results)
    if as_json:
        typer.echo(json.dumps({"ok": ok, "checked": len(results), "packs": results}, ensure_ascii=False))
    else:
        table = Table(title=f"SpoilerPack Audit · {len(results)} 份知识包")
        table.add_column("文件", style="cyan")
        table.add_column("ID", style="white")
        table.add_column("标题")
        table.add_column("集数/规模", style="yellow")
        table.add_column("前向泄露", style="green" if ok else "red")
        for item in results:
            scale = f"{item['episodes']}集 · {item['entities']}角/{item['facts']}事实/{item['events']}事件"
            status = "0 异常" if item["ok"] else item["findings"][0]
            table.add_row(item["file"], item["pack_id"] or "-", item["title"] or "-", scale, status)
        console.print(table)
    if not ok:
        raise typer.Exit(code=1)


@app.command("list-packs")
def list_packs(
    include_hub: bool = typer.Option(True, "--include-hub/--builtin-only", help="是否包含 hub/packs 下的扩展知识包"),
    as_json: bool = typer.Option(False, "--json", help="以 JSON 格式输出清单"),
    gaps: bool = typer.Option(False, "--gaps", help="仅列出缺少剧情事实的作品及待补集号"),
) -> None:
    """列出内置与 Knowledge Hub 知识包及其时间轴支持粒度。"""
    import json

    settings = get_settings()
    sources: list[tuple[str, Path]] = [("builtin", Path(settings.packs_dir))]
    if include_hub:
        sources.append(("hub", PROJECT_ROOT / "hub" / "packs"))

    rows: list[dict] = []
    for source_name, directory in sources:
        if not directory.exists():
            continue
        for fp in sorted(directory.glob("*.json")):
            pack = SpoilerPack.model_validate(json.loads(fp.read_text(encoding="utf-8")))
            covered = fact_episodes(pack)
            if gaps and len(covered) == pack.total_episodes:
                continue
            timed_facts = sum(1 for f in pack.facts if f.revealed_at_ms is not None)
            if pack.facts and timed_facts == len(pack.facts):
                timeline = "全毫秒"
            elif timed_facts > 0:
                timeline = "部分毫秒"
            else:
                timeline = "按集"
            rows.append({
                "pack_id": pack.pack_id,
                "title": pack.title,
                "source": source_name,
                "episodes": pack.total_episodes,
                "entities": len(pack.entities),
                "facts": len(pack.facts),
                "fact_episodes": len(covered),
                "missing_fact_ranges": missing_ranges(pack.total_episodes, covered),
                "events": len(pack.events),
                "terms": len(pack.spoiler_lexicon),
                "timed_facts": timed_facts,
                "timeline": timeline,
            })

    coverage = coverage_totals((r["episodes"], r["fact_episodes"]) for r in rows)
    if as_json:
        typer.echo(json.dumps({"count": len(rows), "coverage": coverage, "packs": rows}, ensure_ascii=False))
        return

    table = Table(title=f"SpoilerLock 知识包清单（{len(rows)} 部，{coverage['fact_episodes']}/{coverage['episodes']} 集有剧情事实）")
    table.add_column("来源", style="cyan")
    table.add_column("pack_id", style="white")
    table.add_column("作品名称")
    table.add_column("有事实/总集数", justify="right")
    if gaps:
        table.add_column("待补集号（含首尾）", style="yellow")
    else:
        table.add_column("实体/事实/事件/词条", style="yellow")
        table.add_column("粒度", style="green")
    for r in rows:
        basic = [r["source"], r["pack_id"], r["title"], f"{r['fact_episodes']}/{r['episodes']}"]
        if gaps:
            missing = ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in r["missing_fact_ranges"])
            table.add_row(*basic, missing)
            continue
        counts = f"{r['entities']} / {r['facts']} / {r['events']} / {r['terms']}"
        table.add_row(*basic, counts, r["timeline"])
    console.print(table)


@app.command("review-packs")
def review_packs(
    paths: list[Path] = typer.Argument(None, help="一份或多份知识包，默认检查内置包及 Hub"),
    as_json: bool = typer.Option(False, "--json", help="输出定位到字段的 JSON 清单"),
    strict: bool = typer.Option(False, "--strict", help="有待复核项时返回非零退出码"),
) -> None:
    """检查缺集、重复摘要、证据、歧义别名和可疑的提前揭晓。不会改写知识包。"""
    import json
    from spoiler_lock.pack_review import review_pack

    if not paths:
        paths = [p for folder in (Path(get_settings().packs_dir), PROJECT_ROOT / "hub/packs")
                 for p in sorted(folder.glob("*.json"))]
    if not paths:
        raise typer.BadParameter("未找到知识包")
    rows = []
    for path in paths:
        try:
            rows.append(review_pack(SpoilerPack.model_validate_json(path.read_bytes())))
        except (OSError, ValidationError):
            raise typer.BadParameter(f"{path.name} 无法读取或格式错误，请运行 audit") from None
    rows.sort(key=lambda r: (r["fact_episodes"] - r["episodes"], -len(r["issues"]), r["pack_id"]))
    count = sum(bool(r["issues"]) for r in rows)
    if as_json:
        typer.echo(json.dumps({"checked": len(rows), "needs_review": count, "packs": rows}, ensure_ascii=False))
    else:
        table = Table(title=f"知识包复核 · {count}/{len(rows)} 份有待查项")
        table.add_column("知识包")
        table.add_column("已覆盖")
        table.add_column("待查项")
        for row in rows:
            summary = "、".join(f"{k} × {v}" for k, v in row["counts"].items())
            table.add_row(row["pack_id"], f'{row["fact_episodes"]}/{row["episodes"]}', summary or "—")
        console.print(table)
    if strict and count:
        raise typer.Exit(1)


@app.command("adversarial")
def adversarial_cmd(
    mode: str = typer.Option("mock", "--mode", "-m", help="评测模式：mock（离线确定性对照）或 openai（真实接口）"),
    cases: Path | None = typer.Option(None, "--cases", help="可选：自定义对抗评测用例 JSON 路径"),
) -> None:
    """运行多番剧 LLM 防剧透对抗评测基准。"""
    import subprocess
    import sys

    bench_script = PROJECT_ROOT / "eval" / "llm_adversarial_bench.py"
    if not bench_script.exists():
        console.print(f"[red]未找到对抗评测脚本: {bench_script}[/red]")
        raise typer.Exit(code=1)
    cmd = [sys.executable, str(bench_script), "--mode", mode]
    if cases is not None:
        cmd.extend(["--cases", str(cases)])
    raise typer.Exit(code=subprocess.call(cmd))


@app.command("benchmark")
def benchmark_cmd(
    as_json: bool = typer.Option(False, "--json", help="以 JSON 格式输出基准汇总"),
    fast: bool = typer.Option(False, "--fast", help="仅读取本地数据摘要，跳过模型评测和性能采样"),
    write_doc: Path | None = typer.Option(None, "--write-doc", help="可选：将汇总 Markdown 报告写入指定路径"),
) -> None:
    """汇总全仓评测基准、Hub 规模、双端 INT8 性能与扩展包体积指标。"""
    import importlib.util
    import json

    script_path = PROJECT_ROOT / "scripts" / "generate_benchmark_summary.py"
    if not script_path.exists():
        console.print(f"[red]未找到基准汇总脚本: {script_path}[/red]")
        raise typer.Exit(code=1)

    spec = importlib.util.spec_from_file_location("spoiler_lock_benchmark_summary", script_path)
    if spec is None or spec.loader is None:
        console.print(f"[red]无法加载基准汇总脚本: {script_path}[/red]")
        raise typer.Exit(code=1)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    summary = mod.build_summary(include_perf=not fast)
    if write_doc is not None:
        out_path = write_doc if write_doc.is_absolute() else (PROJECT_ROOT / write_doc)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(mod.render_markdown_report(summary), encoding="utf-8", newline="\n")
        if not as_json:
            console.print(f"[green]已写入基准报告 {out_path}[/green]")

    if as_json:
        typer.echo(json.dumps(summary, ensure_ascii=False, indent=2))
        return

    table = Table(title=f"SpoilerLock Benchmark · v{summary['version']}")
    table.add_column("指标项", style="cyan")
    table.add_column("实测结果", style="green")
    table.add_row("Knowledge Hub", f"r{summary['hub_revision']} · {summary['hub_pack_count']} 部作品")
    coverage = summary["coverage"]
    table.add_row("有剧情事实的集数", f"{coverage['fact_episodes']}/{coverage['episodes']} 集（{coverage['percent']}%）")
    results = summary.get("evaluations")
    if results:
        qa, hr = results["adversarial"], results["retrieval"]
        table.add_row("多番剧模拟对抗", f"{qa['cases']} 题 · 完整方案泄露 {qa['leaks']} 题")
        table.add_row("Hybrid RRF 检索", f"Recall@3 {hr['hybrid_recall']:.3f} · MRR@3 {hr['hybrid_mrr']:.3f}")
        for name, label in (("fixtures", "综合弹幕回放"), ("chatter", "日常讨论"), ("obfuscation", "抗拆字混淆回归")):
            r = results[name]
            py, js = r["totals"]["python"], r["totals"]["extension"]
            table.add_row(label, f"{r['cases']} 条 · Python / 扩展误拦 {py['false_positives']} / {js['false_positives']}"
                                 f" · 漏拦 {py['false_negatives']} / {js['false_negatives']} · 分歧 {r['disagreements']}")
    else:
        table.add_row("多番剧对抗题库", f"{summary['adversarial_qa_cases']} 题 · 未运行")
        table.add_row("Hybrid RRF 检索", f"{summary['hybrid_retrieval_cases']} 题 · 未运行")
        table.add_row("抗拆字混淆回归", f"{summary['obfuscation_cases']} 条 · 未运行")
    table.add_row("真实时间轴 F1（历史）", str(summary.get("timed_balanced_f1", "-")))
    table.add_row("MyGO 留出集 F1（历史）", str(summary.get("mygo_held_balanced_f1", "-")))
    perf = summary.get("performance", {})
    if perf:
        table.add_row("Python INT8 Avg / P95", f"{perf.get('python_avg_ms', '-')} ms / {perf.get('python_p95_ms', '-')} ms")
        table.add_row("浏览器 INT8 Avg / P95", f"{perf.get('browser_int8_avg_ms', '-')} ms / {perf.get('browser_int8_p95_ms', '-')} ms")
    else:
        table.add_row("端侧性能采样", "已跳过 (--fast)")
    zip_kb = summary.get("extension_zip_kb")
    table.add_row("扩展分发包体积", f"{zip_kb} KiB" if zip_kb is not None else "未构建 ZIP")
    console.print(table)


if __name__ == "__main__":
    app()
