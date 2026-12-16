"""知识包 PR 自动审计与完整性校验脚本。

同时扫描 data/packs/*.json 与 hub/packs/*.json，校验：
  1. Pydantic SpoilerPack Schema 合法性及 pack_id 全局唯一；
  2. edges / facts 的 entity_ids 引用全部存在且 revealed_at_ep <= total_episodes；
  3. 经过 AntiSpoilerPackAuditor 审计确认 0 前向剧透词条泄露（sanitized_count == 0）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from spoiler_lock.builder.pack_builder import AntiSpoilerPackAuditor  # noqa: E402
from spoiler_lock.schemas import SpoilerPack  # noqa: E402


def validate_all_packs() -> int:
    scan_dirs = [
        ("builtin", ROOT / "data" / "packs"),
        ("hub", ROOT / "hub" / "packs"),
    ]
    targets: list[tuple[str, Path]] = []
    for source, directory in scan_dirs:
        if not directory.exists():
            continue
        for p in sorted(directory.glob("*.json")):
            targets.append((source, p))

    if not targets:
        print("未找到任何知识包 JSON 文件")
        return 1

    auditor = AntiSpoilerPackAuditor()
    has_error = False
    seen_ids: dict[str, Path] = {}
    counts = {"builtin": 0, "hub": 0}

    for source, path in targets:
        raw = json.loads(path.read_text(encoding="utf-8"))
        pack = SpoilerPack.model_validate(raw)
        if pack.pack_id in seen_ids:
            print(f"[ERROR] {path.name} 与 {seen_ids[pack.pack_id].name} 的 pack_id 重复: {pack.pack_id}")
            has_error = True
        seen_ids[pack.pack_id] = path
        counts[source] += 1

        entity_ids = {e.id for e in pack.entities}

        for edge in pack.edges:
            if edge.source not in entity_ids or edge.target not in entity_ids:
                print(f"[ERROR] {path.name} 关系边 {edge.id} 引用了不存在的实体: {edge.source} -> {edge.target}")
                has_error = True

        for fact in pack.facts:
            missing = [eid for eid in fact.entity_ids if eid not in entity_ids]
            if missing:
                print(f"[ERROR] {path.name} 事实 {fact.id} 引用了不存在的实体: {missing}")
                has_error = True
            if fact.revealed_at_ep > pack.total_episodes:
                print(f"[ERROR] {path.name} 事实 {fact.id} revealed_at_ep={fact.revealed_at_ep} 超出总集数")
                has_error = True

        # 克隆一份执行防剧透前向泄露审计
        cloned = SpoilerPack.model_validate(raw)
        _, report = auditor.audit_and_clean(cloned)
        if report.sanitized_count > 0:
            print(f"[ERROR] {source}/{path.name} 检测到前向剧透词条泄露 ({report.sanitized_count} 处):")
            for finding in report.findings:
                print(f"  - {finding}")
            has_error = True
        else:
            print(
                f"[OK] {source}/{path.name}: pack_id={pack.pack_id} | {pack.total_episodes}集 | "
                f"{len(pack.entities)}实体 | {len(pack.facts)}事实 | 0前向泄露"
            )

    if not has_error:
        print(
            f"[SUMMARY] 全部 {sum(counts.values())} 个知识包校验通过"
            f"（builtin={counts['builtin']}, hub={counts['hub']}, 0 前向泄露）"
        )
    return 1 if has_error else 0


if __name__ == "__main__":
    raise SystemExit(validate_all_packs())
