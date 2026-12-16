"""将 PyTorch/ONNX 弹幕分类器量化为 INT8 浏览器端二进制权重，并打包内置离线知识库。"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import onnx
from onnx import numpy_helper

ROOT = Path(__file__).resolve().parents[1]
ONNX_PATH = ROOT / "models" / "danmaku_classifier.onnx"
VOCAB_PATH = ROOT / "models" / "vocab.json"
PACKS_DIR = ROOT / "data" / "packs"
ASSETS_DIR = ROOT / "extension" / "assets"


def quantize_int8(arr: np.ndarray) -> tuple[bytes, float, list[int]]:
    """对任意浮点权重张量执行对称 INT8 量化，返回 (字节流, scale, shape)。"""
    arr_f32 = arr.astype(np.float32)
    max_abs = float(np.max(np.abs(arr_f32)))
    scale = max_abs / 127.0 if max_abs > 1e-12 else 1.0
    q = np.clip(np.round(arr_f32 / scale), -127, 127).astype(np.int8)
    return q.tobytes(), scale, list(arr_f32.shape)


def export_model_bundle() -> tuple[Path, Path]:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    model = onnx.load(str(ONNX_PATH))
    initializers = {init.name: numpy_helper.to_array(init) for init in model.graph.initializer}

    # 验证模型必需张量名称
    required_names = [
        "embedding.weight",
        "convs.0.weight",
        "convs.0.bias",
        "convs.1.weight",
        "convs.1.bias",
        "convs.2.weight",
        "convs.2.bias",
        "fc.weight",
        "fc.bias",
    ]
    for name in required_names:
        if name not in initializers:
            raise KeyError(f"ONNX 模型缺少必需张量: {name}，已有张量: {list(initializers.keys())}")

    bin_chunks: list[bytes] = []
    tensors_meta: dict[str, dict] = {}
    offset = 0
    for name in required_names:
        raw_bytes, scale, shape = quantize_int8(initializers[name])
        tensors_meta[name] = {
            "offset": offset,
            "length": len(raw_bytes),
            "scale": scale,
            "shape": shape,
        }
        bin_chunks.append(raw_bytes)
        offset += len(raw_bytes)

    bin_bytes = b"".join(bin_chunks)
    bin_path = ASSETS_DIR / "textcnn_int8.bin"
    bin_path.write_bytes(bin_bytes)

    vocab_payload = json.loads(VOCAB_PATH.read_text(encoding="utf-8"))
    meta_payload = {
        "max_len": vocab_payload["max_len"],
        "labels": ["SAFE", "MILD_HINT", "HARD_SPOILER"],
        "kernels": [2, 3, 4],
        "vocab": vocab_payload["vocab"],
        "tensors": tensors_meta,
    }
    meta_text = json.dumps(meta_payload, ensure_ascii=False)
    meta_path = ASSETS_DIR / "textcnn_meta.json"
    meta_path.write_text(meta_text, encoding="utf-8")

    # 同步一份至 Python 包内，保证 Python 与扩展使用同源 INT8 权重实现 0 分歧
    pkg_dir = ROOT / "src" / "spoiler_lock" / "danmaku"
    if pkg_dir.exists():
        (pkg_dir / "textcnn_int8.bin").write_bytes(bin_bytes)
        (pkg_dir / "textcnn_meta.json").write_text(meta_text, encoding="utf-8")
    return bin_path, meta_path


def export_packs_bundle() -> Path:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    bundle: dict[str, dict] = {}
    for p in sorted(PACKS_DIR.glob("*.json")):
        data = json.loads(p.read_text(encoding="utf-8"))
        bundle[data["pack_id"]] = data
    out = ASSETS_DIR / "packs_bundle.json"
    out.write_text(json.dumps(bundle, ensure_ascii=False), encoding="utf-8")
    return out


def main() -> None:
    bin_path, meta_path = export_model_bundle()
    packs_path = export_packs_bundle()
    print(
        f"导出完成:\n"
        f"  - INT8 权重: {bin_path} ({bin_path.stat().st_size / 1024:.1f} KB)\n"
        f"  - 模型元信息: {meta_path} ({meta_path.stat().st_size / 1024:.1f} KB)\n"
        f"  - 离线知识库: {packs_path} ({packs_path.stat().st_size / 1024:.1f} KB)"
    )


if __name__ == "__main__":
    main()
