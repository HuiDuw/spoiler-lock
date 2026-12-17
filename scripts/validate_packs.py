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
from spoiler_lock.schemas import SpoilerPack, moment  # noqa: E402


def validate_pack_invariants(pack: SpoilerPack, label: str = "") -> list[str]:
    """校验单个知识包内部 ID 唯一性、引用完整性与时间轴全序不变量。"""
    prefix = f"{label} " if label else ""
    errors: list[str] = []

    # 1. 各列表内部 ID 非空且唯一
    for field_name, rows in (
        ("entities", pack.entities),
        ("facts", pack.facts),
        ("edges", pack.edges),
        ("foreshadowings", pack.foreshadowings),
        ("events", pack.events),
    ):
        seen_item_ids: set[str] = set()
        for row in rows:
            item_id = (row.id or "").strip()
            if not item_id:
                errors.append(f"{prefix}{field_name} 存在空 ID 条目")
            elif item_id in seen_item_ids:
                errors.append(f"{prefix}{field_name} 存在重复 ID: {item_id}")
            else:
                seen_item_ids.add(item_id)

    # 2. 实体及其别名/阶段档案时间轴校验
    entity_moments = {e.id: moment(e.revealed_at_ep, e.revealed_at_ms) for e in pack.entities}
    entity_ids = set(entity_moments)
    for ent in pack.entities:
        ent_moment = entity_moments[ent.id]
        if ent.revealed_at_ep > pack.total_episodes:
            errors.append(f"{prefix}实体 {ent.id} revealed_at_ep={ent.revealed_at_ep} 超出总集数 {pack.total_episodes}")
        for al in ent.aliases:
            if al.revealed_at_ep > pack.total_episodes:
                errors.append(f"{prefix}实体 {ent.id} 别名「{al.alias}」revealed_at_ep={al.revealed_at_ep} 超出总集数")
            if moment(al.revealed_at_ep, al.revealed_at_ms) < ent_moment:
                errors.append(f"{prefix}实体 {ent.id} 别名「{al.alias}」揭晓时刻早于本体登场")
        for prof in ent.profiles:
            if prof.revealed_at_ep > pack.total_episodes:
                errors.append(f"{prefix}实体 {ent.id} 档案 revealed_at_ep={prof.revealed_at_ep} 超出总集数")
            if moment(prof.revealed_at_ep, prof.revealed_at_ms) < ent_moment:
                errors.append(f"{prefix}实体 {ent.id} 阶段档案揭晓时刻早于本体登场")

    # 3. 关系边引用、区间与登场时序校验
    for edge in pack.edges:
        if edge.source not in entity_ids or edge.target not in entity_ids:
            errors.append(f"{prefix}关系边 {edge.id} 引用了不存在的实体: {edge.source} -> {edge.target}")
        if edge.valid_from_ep > pack.total_episodes:
            errors.append(f"{prefix}关系边 {edge.id} valid_from_ep={edge.valid_from_ep} 超出总集数")
        if edge.valid_to_ep is not None and (
            edge.valid_to_ep < edge.valid_from_ep or edge.valid_to_ep > pack.total_episodes
        ):
            errors.append(f"{prefix}关系边 {edge.id} valid_to_ep={edge.valid_to_ep} 区间无效")
        edge_moment = moment(edge.valid_from_ep, edge.valid_from_ms)
        if edge.source in entity_moments and edge_moment < entity_moments[edge.source]:
            errors.append(f"{prefix}关系边 {edge.id} 生效时刻早于源实体 {edge.source} 登场")
        if edge.target in entity_moments and edge_moment < entity_moments[edge.target]:
            errors.append(f"{prefix}关系边 {edge.id} 生效时刻早于目标实体 {edge.target} 登场")

    # 4. 剧情事实引用及不早于实体登场校验
    for fact in pack.facts:
        missing = [eid for eid in fact.entity_ids if eid not in entity_ids]
        if missing:
            errors.append(f"{prefix}事实 {fact.id} 引用了不存在的实体: {missing}")
        if fact.revealed_at_ep > pack.total_episodes:
            errors.append(f"{prefix}事实 {fact.id} revealed_at_ep={fact.revealed_at_ep} 超出总集数")
        fact_moment = moment(fact.revealed_at_ep, fact.revealed_at_ms)
        for eid in fact.entity_ids:
            if eid in entity_moments and entity_moments[eid] > fact_moment:
                errors.append(f"{prefix}事实 {fact.id} 引用了尚未登场的实体 {eid}")

    # 5. 词表、伏笔、事件规则时间轴与非空校验
    for term in pack.spoiler_lexicon:
        if not term.term.strip():
            errors.append(f"{prefix}词表存在空词条")
        if term.revealed_at_ep > pack.total_episodes:
            errors.append(f"{prefix}词条「{term.term}」revealed_at_ep={term.revealed_at_ep} 超出总集数")
        if term.entity_id is not None and term.entity_id not in entity_ids:
            errors.append(f"{prefix}词条「{term.term}」关联了不存在的实体 {term.entity_id}")

    for fs in pack.foreshadowings:
        if fs.planted_ep > pack.total_episodes:
            errors.append(f"{prefix}伏笔 {fs.id} planted_ep={fs.planted_ep} 超出总集数")
        if moment(fs.planted_ep, fs.planted_ms) > moment(fs.resolved_ep, fs.resolved_ms):
            errors.append(f"{prefix}伏笔 {fs.id} 埋设时刻晚于回收时刻")

    for ev in pack.events:
        if ev.revealed_at_ep > pack.total_episodes:
            errors.append(f"{prefix}事件 {ev.id} revealed_at_ep={ev.revealed_at_ep} 超出总集数")
        if not ev.groups or any(not g or any(not kw.strip() for kw in g) for g in ev.groups):
            errors.append(f"{prefix}事件 {ev.id} 共现词组存在空组或空关键词")

    return errors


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

        inv_errors = validate_pack_invariants(pack, path.name)
        for err in inv_errors:
            print(f"[ERROR] {err}")
            has_error = True

        # 克隆一份执行防剧透前向泄露审计
        cloned = SpoilerPack.model_validate(raw)
        _, report = auditor.audit_and_clean(cloned)
        if report.sanitized_count > 0:
            print(f"[ERROR] {source}/{path.name} 检测到前向剧透词条泄露 ({report.sanitized_count} 处):")
            for finding in report.findings:
                print(f"  - {finding}")
            has_error = True
        elif not inv_errors:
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
