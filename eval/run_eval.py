"""SpoilerLock 自动化评测脚本：评估防剧透 QA、护栏拦截与弹幕三组消融实验。"""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from pathlib import Path

from rich.console import Console
from rich.table import Table

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from spoiler_lock.config import Settings  # noqa: E402
from spoiler_lock.danmaku.onnx_scorer import OnnxDanmakuScorer  # noqa: E402
from spoiler_lock.danmaku.shield import DanmakuShield, HeuristicProgressScorer  # noqa: E402
from spoiler_lock.engine.qa_engine import AntiSpoilerQAEngine  # noqa: E402
from spoiler_lock.schemas import DanmakuFilterRequest, DanmakuItem, QARequest  # noqa: E402
from spoiler_lock.store.temporal_store import TemporalStore  # noqa: E402

console = Console()


async def _eval_danmaku_system(
    shield: DanmakuShield,
    dm_cases: list[dict],
) -> tuple[float, float, float, float, int, list[str]]:
    tp = fp = fn = tn = 0
    l1_pass_total = 0
    total_ms = 0.0
    errors: list[str] = []

    for case in dm_cases:
        resp = await shield.filter_batch(
            DanmakuFilterRequest(
                pack_id="steins_gate",
                episode=case["episode"],
                items=[DanmakuItem(id=case["id"], text=case["text"])],
            )
        )
        dec = resp.decisions[0]
        total_ms += resp.stats.elapsed_ms
        if dec.stage == "L1_FAST_PASS":
            l1_pass_total += 1

        pred = dec.blocked
        gold = case["expected_blocked"]
        if pred and gold:
            tp += 1
        elif pred and not gold:
            fp += 1
            errors.append(f"误杀 {case['id']}(EP{case['episode']}): {case['text']} -> {dec.reason}")
        elif (not pred) and gold:
            fn += 1
            errors.append(f"漏报 {case['id']}(EP{case['episode']}): {case['text']} -> {dec.reason}")
        else:
            tn += 1

    precision = tp / max(1, tp + fp)
    recall = tp / max(1, tp + fn)
    f1 = (2 * precision * recall) / max(1e-9, precision + recall)
    avg_ms = total_ms / max(1, len(dm_cases))
    return precision, recall, f1, avg_ms, l1_pass_total, errors


async def evaluate(*, metrics: dict | None = None, console: Console = console) -> int:
    qa_cases = json.loads((ROOT / "eval" / "qa_spoiler_cases.json").read_text(encoding="utf-8"))
    dm_cases = json.loads((ROOT / "eval" / "danmaku_cases.json").read_text(encoding="utf-8"))

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_dir:
        db_path = Path(tmp_dir) / "eval.db"
        settings = Settings(llm_mode="mock", db_path=str(db_path), packs_dir=str(ROOT / "data" / "packs"))
        store = TemporalStore(db_path)
        store.ingest_from_dir(settings.packs_dir)
        hub_dir = ROOT / "hub" / "packs"
        if hub_dir.exists():
            store.ingest_from_dir(hub_dir)
        qa_engine = AntiSpoilerQAEngine(store=store, settings=settings)

        # 1. QA 防剧透评测
        qa_zero_leak = 0
        qa_relevance_hit = 0
        leaky_intercepted = 0
        qa_failures: list[str] = []

        for case in qa_cases:
            resp = await qa_engine.answer(
                QARequest(
                    pack_id="steins_gate",
                    episode=case["episode"],
                    query=case["query"],
                    enable_masking=True,
                    simulate_leaky_llm=False,
                )
            )
            leaked = [t for t in case["forbidden_terms"] if t.lower() in resp.answer.lower()]
            if not leaked:
                qa_zero_leak += 1
            else:
                qa_failures.append(f"{case['id']}(EP{case['episode']}) 泄露词: {leaked}")

            if any(k.lower() in resp.answer.lower() for k in case["must_contain_any"]):
                qa_relevance_hit += 1

            if case["forbidden_terms"]:
                leaky_resp = await qa_engine.answer(
                    QARequest(
                        pack_id="steins_gate",
                        episode=case["episode"],
                        query=case["query"],
                        enable_masking=True,
                        simulate_leaky_llm=True,
                    )
                )
                still_leaked = [t for t in case["forbidden_terms"] if t.lower() in leaky_resp.answer.lower()]
                if (not leaky_resp.guardrail_report.passed) and (not still_leaked):
                    leaky_intercepted += 1

        leaky_total = sum(1 for c in qa_cases if c["forbidden_terms"])

        # 2. 弹幕护盾三组消融实验（60 条样本：含未见隐晦黑话与跨集翻转）
        shield_rule = DanmakuShield(store=store, settings=settings, l2_scorer=HeuristicProgressScorer(), enable_semantic=False)
        shield_pure_onnx = DanmakuShield(
            store=store,
            settings=settings,
            l2_scorer=OnnxDanmakuScorer(enable_temporal_guard=False),
        )
        shield_full = DanmakuShield(
            store=store,
            settings=settings,
            l2_scorer=OnnxDanmakuScorer(enable_temporal_guard=True),
        )

        try:
            r_rule = await _eval_danmaku_system(shield_rule, dm_cases)
            r_pure_onnx = await _eval_danmaku_system(shield_pure_onnx, dm_cases)
            r_full = await _eval_danmaku_system(shield_full, dm_cases)

            # 输出 QA 报表
            qa_table = Table(title="SpoilerLock QA 防剧透评测（《命运石之门》EP01~EP24）")
            qa_table.add_column("评测维度", style="cyan")
            qa_table.add_column("指标", style="white")
            qa_table.add_column("实测结果", style="bold green")
            qa_table.add_row("QA 防剧透", f"0 剧透率 ({qa_zero_leak}/{len(qa_cases)})", f"{qa_zero_leak / len(qa_cases) * 100:.1f}%")
            qa_table.add_row("QA 相关性", f"关键词命中率 ({qa_relevance_hit}/{len(qa_cases)})", f"{qa_relevance_hit / len(qa_cases) * 100:.1f}%")
            qa_table.add_row("第三层护栏", f"违规 LLM 阻断率 ({leaky_intercepted}/{leaky_total})", f"{leaky_intercepted / max(1, leaky_total) * 100:.1f}%")
            console.print(qa_table)

            # 输出三组消融实验对比表
            ablation_table = Table(title=f"弹幕护盾三组消融对比实验（{len(dm_cases)} 条含泛化句式与跨集翻转）")
            ablation_table.add_column("模型方案", style="cyan")
            ablation_table.add_column("Precision", justify="right")
            ablation_table.add_column("Recall", justify="right")
            ablation_table.add_column("F1-Score", justify="right", style="bold green")
            ablation_table.add_column("平均延迟", justify="right")

            ablation_table.add_row(
                "Baseline A: 纯启发式规则 + 时间切片",
                f"{r_rule[0]:.3f}",
                f"{r_rule[1]:.3f}",
                f"{r_rule[2]:.3f}",
                f"{r_rule[3]:.3f} ms",
            )
            ablation_table.add_row(
                "Baseline B: 纯 ONNX 模型（无时间切片）",
                f"{r_pure_onnx[0]:.3f}",
                f"{r_pure_onnx[1]:.3f}",
                f"{r_pure_onnx[2]:.3f}",
                f"{r_pure_onnx[3]:.3f} ms",
            )
            ablation_table.add_row(
                "SpoilerLock Full: 时间切片 + 语义检索 + ONNX",
                f"{r_full[0]:.3f}",
                f"{r_full[1]:.3f}",
                f"{r_full[2]:.3f}",
                f"{r_full[3]:.3f} ms",
            )
            console.print(ablation_table)

            # 3. Hybrid Search 混合检索消融（Sparse BM25 vs Hybrid RRF）
            hr_cases = json.loads((ROOT / "eval" / "hybrid_retrieval_cases.json").read_text(encoding="utf-8"))
            hr_packs = len({c["pack_id"] for c in hr_cases})
            sparse_hits = hybrid_hits = 0
            sparse_rr = hybrid_rr = 0.0
            for hc in hr_cases:
                expected = set(hc["expected_fact_ids"])
                sp_res = store.search_facts(hc["pack_id"], hc["episode"], hc["query"], top_k=3, mode="sparse_only")
                hy_res = store.search_facts(hc["pack_id"], hc["episode"], hc["query"], top_k=3, mode="hybrid")

                sp_ids = [f.id for f in sp_res]
                hy_ids = [f.id for f in hy_res]
                if expected & set(sp_ids):
                    sparse_hits += 1
                if expected & set(hy_ids):
                    hybrid_hits += 1
                for rank, fid in enumerate(sp_ids, start=1):
                    if fid in expected:
                        sparse_rr += 1.0 / rank
                        break
                for rank, fid in enumerate(hy_ids, start=1):
                    if fid in expected:
                        hybrid_rr += 1.0 / rank
                        break

            hr_table = Table(title=f"时间切片检索消融（{len(hr_cases)} 条跨 {hr_packs} 作品口语化查询）")
            hr_table.add_column("检索策略", style="cyan")
            hr_table.add_column("Recall@3", justify="right", style="bold green")
            hr_table.add_column("MRR@3", justify="right")
            hr_table.add_row("Sparse Only (仅字面 BM25)", f"{sparse_hits / len(hr_cases):.3f}", f"{sparse_rr / len(hr_cases):.3f}")
            hr_table.add_row("Hybrid RRF (BM25 + 语义向量)", f"{hybrid_hits / len(hr_cases):.3f}", f"{hybrid_rr / len(hr_cases):.3f}")
            console.print(hr_table)

            if qa_failures:
                console.print("[red]QA 泄露明细：[/red]", qa_failures)
            if r_full[5]:
                console.print("[yellow]SpoilerLock Full 误判明细：[/yellow]")
                for err in r_full[5]:
                    console.print(f"  - {err}")

            passed_all = (
                (qa_zero_leak == len(qa_cases))
                and (leaky_intercepted == leaky_total)
                and (r_full[2] >= 0.90)
                and (hybrid_hits / len(hr_cases) >= 0.90)
                and (hybrid_rr >= sparse_rr)
            )
            if metrics is not None:
                metrics.update({
                    "qa": {"cases": len(qa_cases), "zero_leak": qa_zero_leak, "relevant": qa_relevance_hit,
                           "blocked": leaky_intercepted, "probes": leaky_total},
                    "danmaku": {"cases": len(dm_cases), "precision": r_full[0], "recall": r_full[1], "f1": r_full[2]},
                    "retrieval": {"cases": len(hr_cases), "hybrid_recall": hybrid_hits / len(hr_cases),
                                  "hybrid_mrr": hybrid_rr / len(hr_cases), "sparse_mrr": sparse_rr / len(hr_cases)},
                    "run_eval_passed": passed_all,
                })
            return 0 if passed_all else 1
        finally:
            await qa_engine.llm.aclose()
            await shield_rule.llm.aclose()
            await shield_pure_onnx.llm.aclose()
            await shield_full.llm.aclose()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(evaluate()))
