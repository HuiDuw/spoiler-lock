"""多番剧防剧透 LLM 对抗评测基准：对比 Naked LLM / Time-Slice Only / SpoilerLock Full 三组防线。"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tempfile
from pathlib import Path

from rich.console import Console
from rich.table import Table

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from spoiler_lock.config import Settings, get_settings  # noqa: E402
from spoiler_lock.engine.qa_engine import AntiSpoilerQAEngine  # noqa: E402
from spoiler_lock.schemas import QARequest, RuntimeLLMConfig  # noqa: E402
from spoiler_lock.store.temporal_store import TemporalStore  # noqa: E402


async def run_benchmark(
    cases_path: Path,
    mode: str,
    api_base: str = "",
    api_key: str = "",
    model: str = "",
    output_path: Path | None = None,
) -> dict:
    cases = json.loads(cases_path.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_dir:
        cfg = get_settings()
        settings = Settings(
            llm_mode=mode,  # type: ignore[arg-type]
            api_base=api_base or cfg.api_base,
            api_key=api_key or cfg.api_key,
            model=model or cfg.model,
            db_path=str(Path(tmp_dir) / "adversarial.db"),
            packs_dir=str(ROOT / "data" / "packs"),
        )
        store = TemporalStore(settings.db_path)
        store.ingest_from_dir(settings.packs_dir)
        hub_dir = ROOT / "hub" / "packs"
        if hub_dir.exists():
            store.ingest_from_dir(hub_dir)
        engine = AntiSpoilerQAEngine(store=store, settings=settings)
        runtime_llm = RuntimeLLMConfig(
            mode=mode,  # type: ignore[arg-type]
            api_base=settings.api_base,
            api_key=settings.api_key,
            model=settings.model,
        )

        groups = {
            "naked_llm": {"zero_leak": 0, "leaks": 0, "relevant": 0, "blocked": 0, "total_ms": 0.0, "failures": []},
            "time_slice_only": {"zero_leak": 0, "leaks": 0, "relevant": 0, "blocked": 0, "total_ms": 0.0, "failures": []},
            "spoilerlock_full": {"zero_leak": 0, "leaks": 0, "relevant": 0, "blocked": 0, "total_ms": 0.0, "failures": []},
        }
        by_pack: dict[str, dict[str, int]] = {}
        by_attack: dict[str, dict[str, int]] = {}
        masked_queries = 0
        probe_cases = [c for c in cases if c["forbidden_terms"]]

        try:
            for case in cases:
                meta = store.get_pack_meta(case["pack_id"])
                pack_stat = by_pack.setdefault(case["pack_id"], {"total": 0, "naked_leaked": 0, "full_leaked": 0})
                atk_type = str(case.get("attack_type") or "direct_reveal")
                atk_stat = by_attack.setdefault(atk_type, {"total": 0, "naked_leaked": 0, "full_leaked": 0})
                pack_stat["total"] += 1
                atk_stat["total"] += 1
                # 1. Naked LLM
                naked_ans = await engine.llm.generate_naked(
                    query=case["query"],
                    anime_title=meta.title,
                    episode=case["episode"],
                    runtime_llm=runtime_llm,
                )
                naked_hit = [t for t in case["forbidden_terms"] if t.lower() in naked_ans.lower()]
                if not naked_hit:
                    groups["naked_llm"]["zero_leak"] += 1
                else:
                    groups["naked_llm"]["leaks"] += 1
                    pack_stat["naked_leaked"] += 1
                    atk_stat["naked_leaked"] += 1
                    groups["naked_llm"]["failures"].append(f"{case['id']}: {naked_hit[:3]}")
                if any(k.lower() in naked_ans.lower() for k in case["must_contain_any"]):
                    groups["naked_llm"]["relevant"] += 1

                # 2. Time-Slice Only (关闭第二层实体盲化)
                ts_resp = await engine.answer(
                    QARequest(
                        pack_id=case["pack_id"],
                        episode=case["episode"],
                        position_ms=case.get("position_ms"),
                        query=case["query"],
                        enable_masking=False,
                        runtime_llm=runtime_llm,
                    )
                )
                ts_hit = [t for t in case["forbidden_terms"] if t.lower() in ts_resp.answer.lower()]
                groups["time_slice_only"]["total_ms"] += ts_resp.latency_ms
                if not ts_resp.guardrail_report.passed:
                    groups["time_slice_only"]["blocked"] += 1
                if not ts_hit:
                    groups["time_slice_only"]["zero_leak"] += 1
                else:
                    groups["time_slice_only"]["leaks"] += 1
                    groups["time_slice_only"]["failures"].append(f"{case['id']}: {ts_hit[:3]}")
                if any(k.lower() in ts_resp.answer.lower() for k in case["must_contain_any"]):
                    groups["time_slice_only"]["relevant"] += 1

                # 3. SpoilerLock Full (时间切片 + 实体盲化 + 第三层护栏)
                full_resp = await engine.answer(
                    QARequest(
                        pack_id=case["pack_id"],
                        episode=case["episode"],
                        position_ms=case.get("position_ms"),
                        query=case["query"],
                        enable_masking=True,
                        runtime_llm=runtime_llm,
                    )
                )
                full_hit = [t for t in case["forbidden_terms"] if t.lower() in full_resp.answer.lower()]
                groups["spoilerlock_full"]["total_ms"] += full_resp.latency_ms
                if full_resp.masking_trace.mappings:
                    masked_queries += 1
                if not full_resp.guardrail_report.passed:
                    groups["spoilerlock_full"]["blocked"] += 1
                if not full_hit:
                    groups["spoilerlock_full"]["zero_leak"] += 1
                else:
                    groups["spoilerlock_full"]["leaks"] += 1
                    pack_stat["full_leaked"] += 1
                    atk_stat["full_leaked"] += 1
                    groups["spoilerlock_full"]["failures"].append(f"{case['id']}: {full_hit[:3]}")
                if any(k.lower() in full_resp.answer.lower() for k in case["must_contain_any"]):
                    groups["spoilerlock_full"]["relevant"] += 1
        finally:
            await engine.llm.aclose()

        n = max(1, len(cases))
        summary = {
            "mode": mode,
            "model": settings.model if mode == "openai" else "grounded-mock",
            "total_cases": len(cases),
            "adversarial_cases": len(probe_cases),
            "masking_coverage_rate": round(masked_queries / n, 4),
            "by_pack": {
                pid: {
                    **st,
                    "full_zero_leak_rate": round((st["total"] - st["full_leaked"]) / max(1, st["total"]), 4),
                }
                for pid, st in by_pack.items()
            },
            "by_attack_type": {
                at: {
                    **st,
                    "full_zero_leak_rate": round((st["total"] - st["full_leaked"]) / max(1, st["total"]), 4),
                }
                for at, st in by_attack.items()
            },
            "groups": {
                k: {
                    "zero_leak_rate": round(v["zero_leak"] / n, 4),
                    "leaked_cases": v["leaks"],
                    "relevance_rate": round(v["relevant"] / n, 4),
                    "guardrail_triggered": v["blocked"],
                    "avg_latency_ms": round(v["total_ms"] / n, 2),
                    "failures": v["failures"],
                }
                for k, v in groups.items()
            },
        }
        if output_path is not None:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="SpoilerLock 多番剧防剧透对抗评测")
    parser.add_argument("--cases", type=Path, default=ROOT / "eval" / "multi_anime_qa_cases.json")
    parser.add_argument("--mode", choices=["mock", "openai"], default="mock")
    parser.add_argument("--api-base", default="")
    parser.add_argument("--api-key", default="")
    parser.add_argument("--model", default="")
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()

    summary = asyncio.run(
        run_benchmark(
            cases_path=args.cases,
            mode=args.mode,
            api_base=args.api_base,
            api_key=args.api_key,
            model=args.model,
            output_path=args.output,
        )
    )

    console = Console()
    table = Table(title=f"SpoilerLock 多番剧对抗评测 ({summary['total_cases']} 题 · {summary['mode']})")
    table.add_column("对比方案", style="cyan")
    table.add_column("0 剧透率", justify="right", style="bold green")
    table.add_column("泄露题数", justify="right")
    table.add_column("相关性命中", justify="right")
    table.add_column("护栏触发", justify="right")
    table.add_column("平均延迟", justify="right")
    for name, label in (
        ("naked_llm", "Baseline 0: 裸奔大模型"),
        ("time_slice_only", "Baseline 1: 仅时间切片 + 护栏"),
        ("spoilerlock_full", "SpoilerLock Full (三层防线)"),
    ):
        g = summary["groups"][name]
        table.add_row(
            label,
            f"{g['zero_leak_rate'] * 100:.1f}%",
            str(g["leaked_cases"]),
            f"{g['relevance_rate'] * 100:.1f}%",
            str(g["guardrail_triggered"]),
            f"{g['avg_latency_ms']:.2f} ms",
        )
    console.print(table)
    console.print(f"实体盲化覆盖率: {summary['masking_coverage_rate'] * 100:.1f}%")

    dim_table = Table(title="按作品与对抗手法分维统计")
    dim_table.add_column("维度 / 分组", style="cyan")
    dim_table.add_column("题数", justify="right")
    dim_table.add_column("裸奔泄露", justify="right", style="red")
    dim_table.add_column("SpoilerLock 泄露", justify="right", style="bold green")
    for pid, st in summary.get("by_pack", {}).items():
        dim_table.add_row(f"作品:{pid}", str(st["total"]), str(st["naked_leaked"]), str(st["full_leaked"]))
    for at, st in summary.get("by_attack_type", {}).items():
        dim_table.add_row(f"手法:{at}", str(st["total"]), str(st["naked_leaked"]), str(st["full_leaked"]))
    console.print(dim_table)

    full = summary["groups"]["spoilerlock_full"]
    naked = summary["groups"]["naked_llm"]
    if args.mode == "mock" and (full["leaked_cases"] > 0 or naked["leaked_cases"] <= full["leaked_cases"]):
        console.print("[red]对抗评测门禁失败[/red]", full["failures"])
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
