"""将 extension/ 目录一键打包为可直接发布到 GitHub Releases 的 Chrome/Edge 扩展 ZIP 包。"""

from __future__ import annotations

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXT_DIR = ROOT / "extension"
DIST_DIR = ROOT / "dist"


def build_zip(output_path: Path | None = None) -> Path:
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    target = output_path or (DIST_DIR / "spoiler-lock-extension.zip")

    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for file_path in sorted(EXT_DIR.rglob("*")):
            if file_path.is_file():
                rel = file_path.relative_to(EXT_DIR)
                zf.write(file_path, arcname=str(rel))

    return target


if __name__ == "__main__":
    out = build_zip()
    size_kb = out.stat().st_size / 1024.0
    print(f"扩展打包完成: {out} ({size_kb:.1f} KB)")
