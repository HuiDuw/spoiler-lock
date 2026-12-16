"""汇总评测基准、Knowledge Hub 规模与扩展包体积工程指标的脚本。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from spoiler_lock import __version__
from spoiler_lock.config import PROJECT_ROOT


def build_summary() -> dict:
    registry = json.loads((PROJECT_ROOT / "extension" / "assets" / "registry.json").read_text(encoding="utf-8"))
    precision = json.loads((PROJECT_ROOT / "eval" / "precision_metrics.json").read_text(encoding="utf-8"))
    real = json.loads((PROJECT_ROOT / "eval" / "real_metrics.json").read_text(encoding="utf-8"))
    adv_cases = json.loads((PROJECT_ROOT / "eval" / "multi_anime_qa_cases.json").read_text(encoding="utf-8"))
    zip_path = PROJECT_ROOT / "dist" / "spoiler-lock-extension.zip"
    zip_kb = round(zip_path.stat().st_size / 1024, 1) if zip_path.exists() else None

    return {
        "version": __version__,
        "hub_revision": registry.get("revision"),
        "hub_pack_count": len(registry.get("packs", [])),
        "adversarial_qa_cases": len(adv_cases),
        "timed_balanced_f1": precision.get("splits", {}).get("timed", {}).get("extension", {}).get("after", {}).get("f1"),
        "mygo_held_balanced_f1": precision.get("splits", {}).get("held", {}).get("extension", {}).get("after", {}).get("f1"),
        "mygo_held_base_f1": real.get("splits", {}).get("held", {}).get("balanced", {}).get("f1"),
        "extension_zip_kb": zip_kb,
    }


def main() -> None:
    summary = build_summary()
    if "--json" in sys.argv:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(
            f"SpoilerLock v{summary['version']} | Hub r{summary['hub_revision']} ({summary['hub_pack_count']} packs) "
            f"| QA Cases={summary['adversarial_qa_cases']} | Timed F1={summary['timed_balanced_f1']} "
            f"| MyGO Held F1={summary['mygo_held_balanced_f1']} | Extension ZIP={summary['extension_zip_kb']} KB"
        )


if __name__ == "__main__":
    main()
