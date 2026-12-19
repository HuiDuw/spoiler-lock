"""汇总评测基准、Knowledge Hub 规模、双端 INT8 性能与扩展包体积预算指标的脚本。"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from rich.console import Console

from spoiler_lock import __version__
from spoiler_lock.catalog_coverage import genre_coverage
from spoiler_lock.config import PROJECT_ROOT
from spoiler_lock.danmaku.onnx_scorer import OnnxDanmakuScorer
from spoiler_lock.pack_coverage import coverage_totals
from spoiler_lock.store.temporal_store import TemporalStore


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return round(sorted_vals[0], 4)
    idx = min(len(sorted_vals) - 1, max(0, int(round((pct / 100.0) * (len(sorted_vals) - 1)))))
    return round(sorted_vals[idx], 4)


def _load_benchmark_texts(target_count: int = 220) -> list[str]:
    base_texts: list[str] = []
    for rel in ("eval/danmaku_cases.json", "eval/chatter_cases.json"):
        p = PROJECT_ROOT / rel
        if not p.exists():
            continue
        rows = json.loads(p.read_text(encoding="utf-8"))
        for row in rows:
            t = str(row.get("text", "")).strip()
            if t:
                base_texts.append(t)
    if not base_texts:
        base_texts = ["哈哈哈哈太可爱了", "前面有多甜后面就有多刀", "这集作画真稳", "其实他后面会黑化"]
    texts: list[str] = []
    i = 0
    while len(texts) < target_count:
        raw = base_texts[i % len(base_texts)]
        # 添加轻量不改变语意的后缀索引，绕开 JS 端行级 LRU 缓存以真实测量单条新弹幕推理延迟
        texts.append(raw if i < len(base_texts) else f"{raw} #{i}")
        i += 1
    return texts


def _benchmark_python_int8(texts: list[str]) -> dict:
    # 关闭预测缓存，确保预热与逐条测速与浏览器端 engine.predictions.clear() 严格公平对照
    scorer = OnnxDanmakuScorer(pred_cache_size=0)
    if not scorer.available:
        return {"python_samples": 0}
    for warmup in texts[:10]:
        scorer.score(warmup, episode=3, future_terms=[])
    latencies: list[float] = []
    t_start = time.perf_counter()
    for text in texts:
        t0 = time.perf_counter()
        scorer.score(text, episode=3, future_terms=[])
        latencies.append((time.perf_counter() - t0) * 1000.0)
    total_sec = max(1e-9, time.perf_counter() - t_start)
    lat_sorted = sorted(latencies)
    return {
        "python_samples": len(latencies),
        "python_avg_ms": round(statistics.mean(latencies), 4),
        "python_p50_ms": _percentile(lat_sorted, 50),
        "python_p95_ms": _percentile(lat_sorted, 95),
        "python_p99_ms": _percentile(lat_sorted, 99),
        "python_throughput_per_sec": round(len(latencies) / total_sec, 1),
    }


def _benchmark_browser_int8(texts: list[str]) -> dict:
    script = r"""
    const fs = require('node:fs');
    const { performance } = require('node:perf_hooks');
    const { StandaloneEngine } = require('./extension/textcnn_runtime');
    const texts = JSON.parse(fs.readFileSync(0, 'utf8'));
    const engine = new StandaloneEngine();
    const binBuf = fs.readFileSync('./extension/assets/textcnn_int8.bin');
    const meta = JSON.parse(fs.readFileSync('./extension/assets/textcnn_meta.json', 'utf8'));
    engine.loadModel(binBuf.buffer.slice(binBuf.byteOffset, binBuf.byteOffset + binBuf.byteLength), meta);
    for (const w of texts.slice(0, 10)) engine.predict(w);
    engine.predictions.clear();
    const latencies = [];
    const tStart = performance.now();
    for (const t of texts) {
      const t0 = performance.now();
      engine.predict(t);
      latencies.push(performance.now() - t0);
    }
    const totalSec = Math.max(1e-9, (performance.now() - tStart) / 1000);
    latencies.sort((a, b) => a - b);
    const pct = p => latencies[Math.min(latencies.length - 1, Math.round((p / 100) * (latencies.length - 1)))];
    const avg = latencies.reduce((s, x) => s + x, 0) / latencies.length;
    console.log(JSON.stringify({
      browser_int8_samples: latencies.length,
      browser_int8_avg_ms: Number(avg.toFixed(4)),
      browser_int8_p50_ms: Number(pct(50).toFixed(4)),
      browser_int8_p95_ms: Number(pct(95).toFixed(4)),
      browser_int8_p99_ms: Number(pct(99).toFixed(4)),
      browser_int8_throughput_per_sec: Number((latencies.length / totalSec).toFixed(1)),
    }));
    """
    proc = subprocess.run(
        ["node", "-e", script],
        input=json.dumps(texts, ensure_ascii=False),
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=PROJECT_ROOT,
        check=True,
    )
    return json.loads(proc.stdout.strip())


def _measure_bundle_budget() -> dict:
    def _kb(path: Path) -> float | None:
        return round(path.stat().st_size / 1024, 1) if path.exists() else None

    zip_kb = _kb(PROJECT_ROOT / "dist" / "spoiler-lock-extension.zip")
    return {
        "extension_zip_kb": zip_kb,
        "zip_budget_kb": 1024.0,
        "zip_budget_pct": round((zip_kb / 1024.0) * 100, 1) if zip_kb is not None else None,
        "textcnn_int8_bin_kb": _kb(PROJECT_ROOT / "extension" / "assets" / "textcnn_int8.bin"),
        "packs_bundle_kb": _kb(PROJECT_ROOT / "extension" / "assets" / "packs_bundle.json"),
        "registry_json_kb": _kb(PROJECT_ROOT / "extension" / "assets" / "registry.json"),
        "pack_coverage_kb": _kb(PROJECT_ROOT / "extension" / "assets" / "pack_coverage.json"),
        "anime_index_kb": _kb(PROJECT_ROOT / "extension" / "assets" / "anime_index.json"),
        "anime_genres_kb": _kb(PROJECT_ROOT / "extension" / "assets" / "anime_genres.json"),
    }


def _benchmark_temporal_store_ingest() -> dict:
    """实测 TemporalStore 对全部内置与可选知识包的冷导入与增量导入耗时。"""
    builtin_dir = PROJECT_ROOT / "data" / "packs"
    hub_dir = PROJECT_ROOT / "hub" / "packs"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_dir:
        store = TemporalStore(Path(tmp_dir) / "bench_store.db")
        t_cold = time.perf_counter()
        count = store.ingest_from_dir(builtin_dir)
        if hub_dir.exists():
            count += store.ingest_from_dir(hub_dir)
        cold_ms = round((time.perf_counter() - t_cold) * 1000.0, 2)

        t_warm = time.perf_counter()
        store.ingest_from_dir(builtin_dir)
        if hub_dir.exists():
            store.ingest_from_dir(hub_dir)
        warm_ms = round((time.perf_counter() - t_warm) * 1000.0, 2)

    return {
        "store_pack_count": count,
        "store_cold_ingest_ms": cold_ms,
        "store_warm_ingest_ms": warm_ms,
        "store_warm_speedup": round(cold_ms / max(warm_ms, 1e-6), 2),
    }


async def _offline_evaluations() -> dict:
    """Reuse the CI evaluators. Only return counts and scores, never texts or model responses."""
    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))
    from eval import run_eval, spoilerbench
    from eval.llm_adversarial_bench import run_benchmark

    results = {}
    folder = PROJECT_ROOT / "eval"
    await run_eval.evaluate(metrics=results, console=Console(quiet=True))
    adversarial = await run_benchmark(folder / "multi_anime_qa_cases.json", mode="mock")
    results["adversarial"] = {
        "mode": adversarial["mode"],
        "cases": adversarial["total_cases"],
        "leaks": adversarial["groups"]["spoilerlock_full"]["leaked_cases"],
        "baseline_leaks": adversarial["groups"]["naked_llm"]["leaked_cases"],
    }
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        for name, risk_mode in (("fixtures", "protect"), ("chatter", "balanced"), ("obfuscation", "protect")):
            rows = spoilerbench.fixtures() if name == "fixtures" else spoilerbench.load(folder / f"{name}_cases.json")
            replay = await spoilerbench.evaluate(rows, Path(tmp) / f"{name}.db", risk_mode=risk_mode)
            results[name] = {
                "cases": len(rows),
                "risk_mode": risk_mode,
                "disagreements": len(replay["mismatch_rows"]),
                "totals": replay["totals"],
                "python_error_stages": replay["python_error_stages"],
            }
    return results


def build_summary(include_perf: bool = True) -> dict:
    registry = json.loads((PROJECT_ROOT / "extension" / "assets" / "registry.json").read_text(encoding="utf-8"))
    coverage = json.loads((PROJECT_ROOT / "extension" / "assets" / "pack_coverage.json").read_text(encoding="utf-8"))
    precision = json.loads((PROJECT_ROOT / "eval" / "discourse_metrics.json").read_text(encoding="utf-8"))
    real = json.loads((PROJECT_ROOT / "eval" / "real_metrics.json").read_text(encoding="utf-8"))
    adv_cases = json.loads((PROJECT_ROOT / "eval" / "multi_anime_qa_cases.json").read_text(encoding="utf-8"))
    obf_cases = json.loads((PROJECT_ROOT / "eval" / "obfuscation_cases.json").read_text(encoding="utf-8"))
    hr_cases = json.loads((PROJECT_ROOT / "eval" / "hybrid_retrieval_cases.json").read_text(encoding="utf-8"))
    budget = _measure_bundle_budget()
    timed = precision["splits"]["timed"]["extension"]["after"]

    summary = {
        "version": __version__,
        "hub_revision": registry.get("revision"),
        "hub_pack_count": len(registry.get("packs", [])),
        "coverage": coverage_totals((p["episodes"], coverage[p["sha256"]]) for p in registry["packs"]),
        "genre_coverage": genre_coverage(PROJECT_ROOT / "extension" / "assets"),
        "adversarial_qa_cases": len(adv_cases),
        "adversarial_qa_packs": len({str(c.get("pack_id", "")) for c in adv_cases if c.get("pack_id")}),
        "obfuscation_cases": len(obf_cases),
        "hybrid_retrieval_cases": len(hr_cases),
        "hybrid_retrieval_packs": len({str(c.get("pack_id", "")) for c in hr_cases if c.get("pack_id")}),
        "timed_balanced_f1": precision.get("splits", {}).get("timed", {}).get("extension", {}).get("after", {}).get("f1"),
        "timed_false_positives": timed["fp"],
        "timed_negatives": timed["fp"] + timed["tn"],
        "timed_true_positives": timed["tp"],
        "timed_positives": timed["tp"] + timed["fn"],
        "reviewed_feedback": precision.get("reviewed"),
        "mygo_held_balanced_f1": precision.get("splits", {}).get("held", {}).get("extension", {}).get("after", {}).get("f1"),
        "mygo_held_base_f1": real.get("splits", {}).get("held", {}).get("balanced", {}).get("f1"),
        "extension_zip_kb": budget["extension_zip_kb"],
        "bundle_budget": budget,
    }
    if include_perf:
        texts = _load_benchmark_texts(220)
        perf = {}
        perf.update(_benchmark_python_int8(texts))
        perf.update(_benchmark_browser_int8(texts))
        perf.update(_benchmark_temporal_store_ingest())
        summary["performance"] = perf
        summary["evaluations"] = asyncio.run(_offline_evaluations())
    return summary


def _evaluation_rows(summary: dict) -> list[str]:
    results = summary.get("evaluations")
    if not results:
        return ["| **快速模式** | `--fast` | 本次未执行问答、检索和弹幕回放评测 |"]
    qa = results["adversarial"]
    dm = results["danmaku"]
    hr = results["retrieval"]
    rows = [
        f"| **`eval/run_eval.py` 综合检查** | 基础问答、弹幕消融、检索 | {'通过' if results['run_eval_passed'] else '未通过'} |",
        f"| **防剧透 QA（模拟模型）** | {qa['cases']} 题 · {summary['adversarial_qa_packs']} 作品 | 未防护泄露 {qa['baseline_leaks']} 题，完整方案泄露 **{qa['leaks']} 题** |",
        f"| **Hybrid RRF 时间切片检索** | {hr['cases']} 题 · {summary['hybrid_retrieval_packs']} 作品 | Recall@3 **{hr['hybrid_recall']:.3f}** / MRR@3 **{hr['hybrid_mrr']:.3f}**（BM25 为 {hr['sparse_mrr']:.3f}） |",
        f"| **弹幕消融实验** | 完整方案 · {dm['cases']} 条 | Precision **{dm['precision']:.3f}** / Recall **{dm['recall']:.3f}** / F1 **{dm['f1']:.3f}** |",
    ]
    for name, label in (("fixtures", "综合弹幕回放"), ("chatter", "日常讨论误拦回归"), ("obfuscation", "抗拆字混淆回归")):
        r = results[name]
        py, js = r["totals"]["python"], r["totals"]["extension"]
        rows.append(
            f"| **{label}** | `{r['risk_mode']}` · {r['cases']} 条（正常 {py['safe']}，风险 {py['risky']}） | "
            f"Python 误拦 {py['false_positives']} 条、漏拦 {py['false_negatives']} 条，"
            f"扩展误拦 {js['false_positives']} 条、漏拦 {js['false_negatives']} 条，双端分歧 {r['disagreements']} 条 |"
        )
    return rows


def render_markdown_report(summary: dict) -> str:
    perf = summary.get("performance", {})
    coverage = summary["coverage"]
    genres = summary["genre_coverage"]
    budget = summary.get("bundle_budget", {})
    zip_text = (
        f"{budget.get('extension_zip_kb')} KiB / 1024 KiB ({budget.get('zip_budget_pct')}%)"
        if budget.get("extension_zip_kb") is not None
        else "未构建 ZIP（运行 `python scripts/build_extension_zip.py` 生成）"
    )
    lines = [
        "# SpoilerLock 性能与防剧透基准报告",
        "",
        f"> **版本** `v{summary['version']}` · **Knowledge Hub** `r{summary['hub_revision']} ({summary['hub_pack_count']} 部作品)` · **扩展包** {zip_text}",
        "",
        "---",
        "",
        "## 一、核心交付指标一览",
        "",
        "| 维度 | 指标项 | 实测结果 |",
        "|---|---|---|",
        *_evaluation_rows(summary),
        f"| **真实时间轴弹幕（私有语料回放）** | `eval/discourse_metrics.json` · 扩展 `balanced` | 误拦 {summary['timed_false_positives']}/{summary['timed_negatives']}，风险命中 {summary['timed_true_positives']}/{summary['timed_positives']}，F1 **{summary['timed_balanced_f1']}** |",
        f"| **MyGO 留出集（私有语料回放）** | `eval/real_metrics.json` 与 `discourse_metrics.json` | 基线 F1 `{summary['mygo_held_base_f1']}`，优化后 `{summary['mygo_held_balanced_f1']}` |",
        f"| **Knowledge Hub 规模** | `extension/assets/registry.json` | **Hub r{summary['hub_revision']} · {summary['hub_pack_count']} 部** |",
        f"| **剧情事实分布** | 按作品和 `revealed_at_ep` 去重 | **{coverage['fact_episodes']}/{coverage['episodes']} 集（{coverage['percent']}%）** 有事实记录，其中 {coverage['packs_with_facts_every_episode']} 部逐集都有记录 |",
        f"| **离线题材覆盖** | 番表按 Bangumi 编号去重，共 {genres['groups']} 类题材 | **{genres['tagged']:,}/{genres['subjects']:,} 部（{genres['percent']}%）** 有题材标签，各季度的覆盖数见「新番发现 → 推荐依据」 |",
        "",
        "模拟问答用固定模型和题库检查防护流程。线上模型的表现需要单独评测。汇总脚本直接读取仓库中的两份私有语料统计，重跑配对回放请使用 `python eval/precision_report.py --discourse`。"
        f"三部时间轴作品使用 AI 标注的难例，误拦复核模型使用的人工纠错数为 {summary['reviewed_feedback']}。"
        "详见[样本组成与局限](../training/PRECISION.md)。",
        "",
        "`--strict` 检查两端的判定是否一致。误拦和漏拦分别对照样本标签计算，已揭晓的内容按安全样本计。综合回放包含日常讨论题，不能把两行样本数相加。",
        "",
        "有事实记录仅表示该集至少收录一条 `facts`，无法衡量剧情完整度、问答准确率或弹幕保护效果。运行 `spoiler-lock list-packs --gaps` 查看各作品缺少事实的集号。",
        "",
        f"题材标签中有 {genres['wikidata']:,} 部来自 Wikidata，另有 {genres['supplemented']} 部依据作品资料补录。"
        "覆盖率只统计随扩展分发的离线番表，不能据此判断推荐是否符合用户兴趣。无标签的作品仍参与排序。详见[数据来源与权限](WATCHLIST.md#数据来源与权限)。",
        "",
        "---",
        "",
        "## 二、双端同源 INT8 推理延迟与吞吐实测",
        "",
        (f"使用相同的 {perf['python_samples']} 条基准输入逐条推理。输入来自弹幕消融和日常讨论题集，循环时添加编号。关闭行级缓存，预热 10 条。" if perf else "快速模式已跳过性能采样。"),
        "",
        "| 运行引擎 | 模型权重 | 样本数 | Avg (ms) | P50 (ms) | P95 (ms) | P99 (ms) | 吞吐 (条/秒) |",
        "|---|---|---|---|---|---|---|---|",
        (
            f"| Python `OnnxDanmakuScorer` | `textcnn_int8.bin` (矩阵向量化) | {perf.get('python_samples', '-')} | "
            f"{perf.get('python_avg_ms', '-')} | {perf.get('python_p50_ms', '-')} | "
            f"{perf.get('python_p95_ms', '-')} | {perf.get('python_p99_ms', '-')} | "
            f"{perf.get('python_throughput_per_sec', '-')} |"
        ),
        (
            f"| 浏览器 `StandaloneEngine` (Node JS) | 同源 `textcnn_int8.bin` | {perf.get('browser_int8_samples', '-')} | "
            f"{perf.get('browser_int8_avg_ms', '-')} | {perf.get('browser_int8_p50_ms', '-')} | "
            f"{perf.get('browser_int8_p95_ms', '-')} | {perf.get('browser_int8_p99_ms', '-')} | "
            f"{perf.get('browser_int8_throughput_per_sec', '-')} |"
        ),
        "",
        "### SQLite `TemporalStore` 冷启动与增量导入（WAL + SHA-256 指纹跳过）",
        "",
        "| 导入阶段 | 知识包数量 | 实测耗时 (ms) | 相对加速比 |",
        "|---|---|---|---|",
        f"| 首次冷导入 (`executemany` 批量入库) | {perf.get('store_pack_count', '-')} | {perf.get('store_cold_ingest_ms', '-')} | {'1.0x' if perf else '-'} |",
        f"| 二次热启动 (SHA-256 指纹跳过，保留向量缓存) | {perf.get('store_pack_count', '-')} | {perf.get('store_warm_ingest_ms', '-')} | {str(perf['store_warm_speedup']) + 'x' if perf else '-'} |",
        "",
        "---",
        "",
        "## 三、浏览器扩展包体积与资源预算明细（目标 `< 1 MiB`）",
        "",
        "| 产物 / 内置资产路径 | 实测大小 (KiB) | 说明 |",
        "|---|---|---|",
        f"| `dist/spoiler-lock-extension.zip` | **{budget.get('extension_zip_kb') or '-'}** | 扩展分发包，占 1 MiB 预算 **{budget.get('zip_budget_pct') or '-'}%** |",
        f"| `extension/assets/textcnn_int8.bin` | {budget.get('textcnn_int8_bin_kb') or '-'} | 端侧离线 INT8 TextCNN 量化权重 |",
        f"| `extension/assets/packs_bundle.json` | {budget.get('packs_bundle_kb') or '-'} | 默认离线内置知识包 |",
        f"| `extension/assets/registry.json` | {budget.get('registry_json_kb') or '-'} | Hub r{summary['hub_revision']} 全量 {summary['hub_pack_count']} 部目录元数据与校验和 |",
        f"| `extension/assets/pack_coverage.json` | {budget.get('pack_coverage_kb') or '-'} | 按包摘要索引的剧情事实集数 |",
        f"| `extension/assets/anime_index.json` | {budget.get('anime_index_kb') or '-'} | 离线番剧检索索引 |",
        f"| `extension/assets/anime_genres.json` | {budget.get('anime_genres_kb') or '-'} | 按 Bangumi 编号关联的 Wikidata 题材与补录标签 |",
        "",
        "---",
        "",
        "## 四、一键复现命令",
        "",
        "完整模式重新运行离线问答、检索、弹幕消融、综合回放和两组专项回放。`--fast` 仅读取已有资产和历史指标。ZIP 大小来自 `dist` 目录，请先构建最新产物。",
        "",
        "```bash",
        "pytest -v",
        "python eval/run_eval.py",
        "python eval/llm_adversarial_bench.py --mode mock",
        "python eval/spoilerbench.py run --strict",
        "python eval/spoilerbench.py run eval/chatter_cases.json --risk-mode balanced --strict",
        "python eval/spoilerbench.py run eval/obfuscation_cases.json --strict",
        "python scripts/build_extension_zip.py",
        "python scripts/generate_benchmark_summary.py --write-doc docs/BENCHMARKS.md",
        "```",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="SpoilerLock 性能与评测基准汇总工具")
    parser.add_argument("--json", action="store_true", help="输出结构化 JSON 报告")
    parser.add_argument("--write-doc", type=str, default="", help="输出 Markdown 基准文档到指定路径")
    parser.add_argument("--fast", action="store_true", help="仅读取本地数据摘要，跳过模型评测和性能采样")
    args = parser.parse_args()

    summary = build_summary(include_perf=not args.fast)
    if args.write_doc:
        out_path = Path(args.write_doc)
        if not out_path.is_absolute():
            out_path = PROJECT_ROOT / out_path
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(render_markdown_report(summary), encoding="utf-8", newline="\n")
        if not args.json:
            print(f"Benchmark doc written to: {out_path}")

    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    elif not args.write_doc:
        print(
            f"SpoilerLock v{summary['version']} | Hub r{summary['hub_revision']} ({summary['hub_pack_count']} packs) "
            f"| QA Cases={summary['adversarial_qa_cases']} | Timed F1={summary['timed_balanced_f1']} "
            f"| MyGO Held F1={summary['mygo_held_balanced_f1']} | Extension ZIP={summary['extension_zip_kb']} KB"
        )


if __name__ == "__main__":
    main()
