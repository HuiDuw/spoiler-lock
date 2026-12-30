"""将 extension/ 目录一键打包为可直接发布到 GitHub Releases 的 Chrome/Edge 扩展 ZIP 包。"""

from __future__ import annotations

import hashlib
import os
import sys
import tempfile
import zipfile
from pathlib import Path

if __package__:
    from .check_extension import MAX_ZIP_BYTES, audit_zip
else:
    from check_extension import MAX_ZIP_BYTES, audit_zip

ROOT = Path(__file__).resolve().parents[1]
EXT_DIR = ROOT / "extension"
DIST_DIR = ROOT / "dist"
FIXED_ZIP_DATE_TIME = (1980, 1, 1, 0, 0, 0)
_EXCLUDED_DIR_NAMES = {"__pycache__"}
_EXCLUDED_FILE_NAMES = {"Thumbs.db", ".DS_Store"}
_EXCLUDED_SUFFIXES = {".pyc", ".bak", ".tmp", ".swp", ".swo"}


def _should_include_dir(name: str) -> bool:
    """过滤隐藏目录与缓存目录，避免递归遍历无关内容。"""
    return not name.startswith(".") and name not in _EXCLUDED_DIR_NAMES


def _should_include(rel: Path) -> bool:
    """过滤隐藏点文件、系统缓存、临时备份与个人导出文件，确保分发包纯洁。"""
    if any(part.startswith(".") or part in _EXCLUDED_DIR_NAMES for part in rel.parts):
        return False
    name = rel.name
    lower_name = name.lower()
    if lower_name.startswith("spoilerlock-") or name.startswith("~$"):
        return False
    return name not in _EXCLUDED_FILE_NAMES and rel.suffix.lower() not in _EXCLUDED_SUFFIXES


def _validate_rel_entry(entry_path: Path, source_root: Path, rel: Path) -> str:
    """校验待打包路径不存在符号链接、路径穿越或越界引用，并返回规范 POSIX 归档名。"""
    if rel.is_absolute() or not rel.parts or any(part in {"", ".", ".."} for part in rel.parts):
        raise ValueError(f"拒绝打包非法相对路径: {rel.as_posix()!r}")

    # 逐层检查符号链接，防止软链接或重解析点将目录外敏感文件打入发布包
    current = source_root
    for part in rel.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError(f"拒绝打包符号链接: {rel.as_posix()}")

    resolved = entry_path.resolve(strict=True)
    if not resolved.is_relative_to(source_root):
        raise ValueError(f"拒绝打包越界路径: {rel.as_posix()}")

    arcname = rel.as_posix()
    if arcname.startswith("/") or "\\" in arcname or "\x00" in arcname:
        raise ValueError(f"拒绝打包非法归档路径: {arcname!r}")
    return arcname


def _collect_entries(source_root: Path) -> list[tuple[str, Path]]:
    """确定性收集待打包文件列表（按 POSIX 路径升序排列，并拒绝大小写冲突）。"""
    entries: list[tuple[str, Path]] = []
    seen_folded: dict[str, str] = {}

    for dirpath, dirnames, filenames in os.walk(source_root, topdown=True, followlinks=False):
        current_dir = Path(dirpath)
        kept_dirs: list[str] = []
        for dname in sorted(dirnames):
            if not _should_include_dir(dname):
                continue
            dpath = current_dir / dname
            drel = dpath.relative_to(source_root)
            _validate_rel_entry(dpath, source_root, drel)
            kept_dirs.append(dname)
        dirnames[:] = kept_dirs

        for fname in sorted(filenames):
            fpath = current_dir / fname
            frel = fpath.relative_to(source_root)
            if not _should_include(frel):
                continue
            arcname = _validate_rel_entry(fpath, source_root, frel)
            if not fpath.is_file():
                continue
            folded = arcname.casefold()
            if folded in seen_folded:
                raise ValueError(f"归档路径大小写冲突: {seen_folded[folded]} 与 {arcname}")
            seen_folded[folded] = arcname
            entries.append((arcname, fpath))

    entries.sort(key=lambda item: item[0])
    if not entries:
        raise ValueError(f"未在目录中找到可打包的扩展文件: {source_root}")
    return entries


def build_zip(
    output_path: Path | None = None,
    ext_dir: Path | None = None,
    *,
    max_bytes: int = MAX_ZIP_BYTES,
    audit: bool = False,
) -> Path:
    """构建确定性、零符号链接、受体积预算约束的扩展 ZIP 包（原子替换写入）。"""
    if max_bytes <= 0:
        raise ValueError(f"max_bytes 必须为正整数，当前为 {max_bytes}")

    source_dir = ext_dir or EXT_DIR
    if not source_dir.exists():
        raise FileNotFoundError(f"扩展源码目录不存在: {source_dir}")
    if source_dir.is_symlink() or not source_dir.is_dir():
        raise ValueError(f"扩展源码路径必须是真实目录（不可为符号链接）: {source_dir}")
    source_root = source_dir.resolve(strict=True)

    target = output_path or (DIST_DIR / "spoiler-lock-extension.zip")
    target_parent = target.parent.resolve(strict=False)
    target_resolved = target_parent / target.name
    if target_resolved.is_relative_to(source_root):
        raise ValueError(f"输出 ZIP 路径不可位于扩展源码目录内部: {target}")

    entries = _collect_entries(source_root)
    target.parent.mkdir(parents=True, exist_ok=True)

    fd, tmp_name = tempfile.mkstemp(prefix=".spoiler-lock-ext-", suffix=".zip", dir=target.parent)
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
            for arcname, file_path in entries:
                # 统一元数据，确保跨系统、跨时区与多次检出产物字节级一致
                info = zipfile.ZipInfo(arcname, date_time=FIXED_ZIP_DATE_TIME)
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                zf.writestr(info, file_path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)

        size_bytes = tmp_path.stat().st_size
        if size_bytes > max_bytes:
            raise ValueError(
                f"扩展 ZIP 体积超限: {size_bytes:,} 字节 > {max_bytes:,} 字节 "
                f"({size_bytes / 1024.0:.1f} KiB / {max_bytes / 1024.0:.1f} KiB)"
            )
        # The repository build always checks the actual bytes before publishing.
        # Standalone test fixtures can also opt into the production constraints.
        if source_root == EXT_DIR.resolve() or audit:
            audit_zip(tmp_path)
        os.replace(tmp_path, target)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise

    return target


def summarize_zip(zip_path: Path, *, max_bytes: int = MAX_ZIP_BYTES, top_n: int = 5) -> dict:
    """生成扩展 ZIP 产物的体积、预算占比、SHA-256 与主要文件清单。"""
    raw = zip_path.read_bytes()
    size_bytes = len(raw)
    digest = hashlib.sha256(raw).hexdigest()
    with zipfile.ZipFile(zip_path, "r") as zf:
        infos = sorted(zf.infolist(), key=lambda i: (-i.compress_size, i.filename))
        uncompressed = sum(i.file_size for i in infos)
        top_files = [
            {
                "name": i.filename,
                "compressed_bytes": i.compress_size,
                "uncompressed_bytes": i.file_size,
            }
            for i in infos[: max(0, top_n)]
        ]
    return {
        "path": str(zip_path),
        "size_bytes": size_bytes,
        "size_kb": round(size_bytes / 1024.0, 1),
        "max_bytes": max_bytes,
        "budget_kb": round(max_bytes / 1024.0, 1),
        "budget_pct": round((size_bytes / max_bytes) * 100.0, 1) if max_bytes > 0 else 0.0,
        "within_budget": size_bytes <= max_bytes,
        "file_count": len(infos),
        "uncompressed_bytes": uncompressed,
        "sha256": digest,
        "top_files": top_files,
    }


def _main() -> int:
    try:
        out = build_zip()
        summary = summarize_zip(out)
    except (OSError, ValueError) as exc:
        print(f"[ERROR] 扩展打包失败: {exc}", file=sys.stderr)
        return 1

    print(
        f"扩展打包完成: {summary['path']} "
        f"({summary['size_kb']:.1f} KiB / {summary['budget_kb']:.1f} KiB, {summary['budget_pct']:.1f}%, "
        f"{summary['size_bytes']:,} bytes)"
    )
    print(
        f"产物清单: {summary['file_count']} 个文件 | 解压总大小 {summary['uncompressed_bytes'] / 1024.0:.1f} KiB | "
        f"SHA-256={summary['sha256']}"
    )
    for item in summary["top_files"]:
        print(
            f"  - {item['name']}: {item['compressed_bytes'] / 1024.0:.1f} KiB 压缩 "
            f"({item['uncompressed_bytes'] / 1024.0:.1f} KiB 原始)"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
