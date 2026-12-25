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

from pydantic import ValidationError  # noqa: E402

from spoiler_lock.builder.pack_builder import AntiSpoilerPackAuditor, validate_pack_invariants  # noqa: E402
from spoiler_lock.schemas import SpoilerPack  # noqa: E402


def _load_pack_json(path: Path) -> tuple[dict | None, str | None]:
    """安全读取并解析知识包 JSON，确保必须是顶层对象（dict）。"""
    if not path.is_file():
        return None, "不是普通文件"
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return None, f"无法按 UTF-8 读取文件: {exc}"
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        return None, f"JSON 解析失败（第 {exc.lineno} 行第 {exc.colno} 列）: {exc.msg}"
    if not isinstance(raw, dict):
        return None, f"顶层 JSON 必须是对象（dict），实际为 {type(raw).__name__}"
    return raw, None


def validate_all_packs(scan_dirs: list[tuple[str, Path]] | None = None) -> int:
    dirs = scan_dirs if scan_dirs is not None else [
        ("builtin", ROOT / "data" / "packs"),
        ("hub", ROOT / "hub" / "packs"),
    ]
    targets: list[tuple[str, Path]] = []
    for source, directory in dirs:
        if not directory.exists() or not directory.is_dir():
            continue
        for p in sorted(directory.glob("*.json"), key=lambda item: item.name):
            targets.append((source, p))

    if not targets:
        print("[ERROR] 未找到任何知识包 JSON 文件")
        return 1

    auditor = AntiSpoilerPackAuditor()
    seen_ids: dict[str, str] = {}
    counts: dict[str, int] = {source: 0 for source, _ in dirs}
    ok_count = 0
    failed_count = 0
    dup_count = 0
    inv_error_count = 0
    leak_count = 0
    total_entities = 0
    total_facts = 0
    total_terms = 0

    for source, path in targets:
        label = f"{source}/{path.name}"
        raw, load_err = _load_pack_json(path)
        if load_err is not None or raw is None:
            print(f"[ERROR] {label}: {load_err}")
            failed_count += 1
            continue

        try:
            pack = SpoilerPack.model_validate(raw)
        except ValidationError as exc:
            first_err = exc.errors()[0] if exc.errors() else {}
            loc = ".".join(str(part) for part in first_err.get("loc", ())) or "<root>"
            msg = first_err.get("msg", str(exc))
            print(f"[ERROR] {label}: Schema 校验失败（共 {exc.error_count()} 处，首处 {loc}: {msg}）")
            failed_count += 1
            continue

        file_has_error = False
        counts[source] = counts.get(source, 0) + 1
        total_entities += len(pack.entities)
        total_facts += len(pack.facts)
        total_terms += len(pack.spoiler_lexicon)

        if pack.pack_id in seen_ids:
            print(f"[ERROR] {label} 与 {seen_ids[pack.pack_id]} 的 pack_id 重复: {pack.pack_id}")
            dup_count += 1
            file_has_error = True
        else:
            seen_ids[pack.pack_id] = label

        inv_errors = validate_pack_invariants(pack, path.name)
        for err in inv_errors:
            print(f"[ERROR] {label}: {err}")
        if inv_errors:
            inv_error_count += len(inv_errors)
            file_has_error = True

        # 深拷贝执行防剧透前向泄露审计，避免污染原始对象
        cloned = pack.model_copy(deep=True)
        _, report = auditor.audit_and_clean(cloned)
        if report.sanitized_count > 0:
            print(f"[ERROR] {label} 检测到前向剧透词条泄露 ({report.sanitized_count} 处):")
            for finding in report.findings:
                print(f"  - {finding}")
            leak_count += report.sanitized_count
            file_has_error = True

        if file_has_error:
            failed_count += 1
        else:
            ok_count += 1
            print(
                f"[OK] {label}: pack_id={pack.pack_id} | {pack.total_episodes}集 | "
                f"{len(pack.entities)}实体 | {len(pack.facts)}事实 | 0前向泄露"
            )

    breakdown = ", ".join(f"{src}={cnt}" for src, cnt in counts.items())
    if failed_count == 0:
        print(
            f"[SUMMARY] 全部 {ok_count} 个知识包校验通过"
            f"（{breakdown} | {total_entities}实体 | {total_facts}事实 | {total_terms}词条 | 0 前向泄露）"
        )
        return 0

    print(
        f"[SUMMARY] 校验未通过: 共 {len(targets)} 个文件，通过 {ok_count}，失败 {failed_count}"
        f"（重复 pack_id={dup_count}，不变量错误={inv_error_count}，前向泄露={leak_count}）"
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(validate_all_packs())
