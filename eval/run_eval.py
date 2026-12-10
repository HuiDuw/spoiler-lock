"""SpoilerLock 自动化评测脚本：评估防剧透 QA 与三级漏斗弹幕护盾表现。"""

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
from spoiler_lock.danmaku.shield import DanmakuShield  # noqa: E402
from spoiler_lock.engine.qa_engine import AntiSpoilerQAEngine  # noqa: E402
from spoiler_lock.schemas import DanmakuFilterRequest, DanmakuItem, QARequest  # noqa: E402
from spoiler_lock.store.temporal_store import TemporalStore  # noqa: E402

console = Console()


async def evaluate() -> int:
    qa_cases = json.loads((ROOT / "eval" / "qa_spoiler_cases.json").read_text(encoding="utf-8"))
    dm_cases = json.loads((ROOT / "eval" / "danmaku_cases.json").read_text(encoding="utf-8"))

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_dir:
        db_path = Path(tmp_dir) / "eval.db"
        settings = Settings(llm_mode="mock", db_path=str(db_path), packs_dir=str(ROOT / "data" / "packs"))
        store = TemporalStore(db_path)
        store.ingest_from_dir(settings.packs_dir)
        qa_engine = AntiSpoilerQAEngine(store=store, settings=settings)
        shield = DanmakuShield(store=store, settings=settings)

        # 1. QA 防剧透评测（正常闭环 vs 模拟违规大模型护栏拦截）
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

            # 压力测试：模拟管不住嘴的 LLM（针对有禁词的早期集数用例）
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

        # 2. 弹幕三级漏斗评测（含跨集动态翻转用例）
        tp = fp = fn = tn = 0
        l1_pass_total = 0
        total_dm_ms = 0.0
        dm_errors: list[str] = []

        for case in dm_cases:
            resp = await shield.filter_batch(
                DanmakuFilterRequest(
                    pack_id="steins_gate",
                    episode=case["episode"],
                    items=[DanmakuItem(id=case["id"], text=case["text"])],
                )
            )
            dec = resp.decisions[0]
            total_dm_ms += resp.stats.elapsed_ms
            if dec.stage == "L1_FAST_PASS":
                l1_pass_total += 1

            pred = dec.blocked
            gold = case["expected_blocked"]
            if pred and gold:
                tp += 1
            elif pred and not gold:
                fp += 1
                dm_errors.append(f"误杀 {case['id']}(EP{case['episode']}): {case['text']} -> {dec.reason}")
            elif (not pred) and gold:
                fn += 1
                dm_errors.append(f"漏报 {case['id']}(EP{case['episode']}): {case['text']} -> {dec.reason}")
            else:
                tn += 1

        precision = tp / max(1, tp + fp)
        recall = tp / max(1, tp + fn)
        f1 = (2 * precision * recall) / max(1e-9, precision + recall)

        # 输出 Rich 评测报表
        table = Table(title="SpoilerLock 自动化评测报告（《命运石之门》EP01~EP24）")
        table.add_column("评测维度", style="cyan")
        table.add_column("指标", style="white")
        table.add_column("实测结果", style="bold green")

        table.add_row("QA 防剧透", f"0 剧透率 ({qa_zero_leak}/{len(qa_cases)})", f"{qa_zero_leak / len(qa_cases) * 100:.1f}%")
        table.add_row("QA 相关性", f"关键词命中率 ({qa_relevance_hit}/{len(qa_cases)})", f"{qa_relevance_hit / len(qa_cases) * 100:.1f}%")
        table.add_row("第三层护栏", f"违规 LLM 阻断率 ({leaky_intercepted}/{leaky_total})", f"{leaky_intercepted / max(1, leaky_total) * 100:.1f}%")
        table.add_row("弹幕护盾", "Precision / Recall / F1", f"{precision:.3f} / {recall:.3f} / {f1:.3f}")
        table.add_row("弹幕漏斗", f"L1 快通放行占比 ({l1_pass_total}/{len(dm_cases)})", f"{l1_pass_total / len(dm_cases) * 100:.1f}%")
        table.add_row("弹幕延迟", "平均单次请求耗时", f"{total_dm_ms / len(dm_cases):.3f} ms")
        console.print(table)

        if qa_failures:
            console.print("[red]QA 泄露明细：[/red]", qa_failures)
        if dm_errors:
            console.print("[yellow]弹幕误判明细：[/yellow]")
            for err in dm_errors:
                console.print(f"  - {err}")

        passed_all = (qa_zero_leak == len(qa_cases)) and (leaky_intercepted == leaky_total) and (f1 >= 0.90)
        return 0 if passed_all else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(evaluate()))
