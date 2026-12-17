"""将 extension/ 目录一键打包为可直接发布到 GitHub Releases 的 Chrome/Edge 扩展 ZIP 包。"""

from __future__ import annotations

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXT_DIR = ROOT / "extension"
DIST_DIR = ROOT / "dist"


def _should_include(rel: Path) -> bool:
    """过滤隐藏点文件、系统缓存与临时备份文件，确保分发包纯洁。"""
    if any(part.startswith(".") or part == "__pycache__" for part in rel.parts):
        return False
    return rel.name not in {"Thumbs.db", ".DS_Store"} and rel.suffix.lower() not in {".pyc", ".bak"}


def build_zip(output_path: Path | None = None, ext_dir: Path | None = None) -> Path:
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    source_dir = ext_dir or EXT_DIR
    target = output_path or (DIST_DIR / "spoiler-lock-extension.zip")

    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for file_path in sorted(source_dir.rglob("*")):
            if file_path.is_file():
                rel = file_path.relative_to(source_dir)
                if _should_include(rel):
                    zf.write(file_path, arcname=rel.as_posix())

    return target


if __name__ == "__main__":
    out = build_zip()
    size_kb = out.stat().st_size / 1024.0
    print(f"扩展打包完成: {out} ({size_kb:.1f} KB)")
