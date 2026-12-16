"""基于 ONNX Runtime 的轻量神经网络弹幕防剧透评分器（支持跨集进度时间切片融合）。"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Literal

import numpy as np

from spoiler_lock.config import PROJECT_ROOT
from spoiler_lock.danmaku.shield import (
    HeuristicProgressScorer,
    L2ModelScorer,
    _CURRENT_REACTION_SAFE_RE,
    _RISK_POINTER_RE,
    normalize_danmaku_text,
)
from spoiler_lock.schemas import SpoilerTerm

try:
    import onnxruntime as ort
except ImportError:  # pragma: no cover
    ort = None  # type: ignore[assignment]


_LABEL_MAP: dict[int, Literal["SAFE", "MILD_HINT", "HARD_SPOILER"]] = {
    0: "SAFE",
    1: "MILD_HINT",
    2: "HARD_SPOILER",
}
_PKG_INT8_BIN = Path(__file__).resolve().parent / "textcnn_int8.bin"
_PKG_INT8_META = Path(__file__).resolve().parent / "textcnn_meta.json"


class OnnxDanmakuScorer(L2ModelScorer):
    """结合「进度时间切片词表 + 同源 INT8 / ONNX TextCNN 推理」的混合 L2 评分器。

    - 首先检查当前进度之后的未来高危词条与跨身份共现（保证随集数动态翻转 100% 精确）；
    - 默认加载与浏览器扩展同源的 INT8 反量化权重执行前向推理，消除 FP32/INT8 跨端边界分歧；
    - 当显式指定自定义 `model_path` 或 INT8 资产不可用时，回退至 `onnxruntime` 推理。
    """

    def __init__(
        self,
        model_path: str | Path | None = None,
        vocab_path: str | Path | None = None,
        enable_temporal_guard: bool = True,
        int8_bin_path: str | Path | None = None,
        int8_meta_path: str | Path | None = None,
    ) -> None:
        custom_onnx = model_path is not None or vocab_path is not None
        self.model_path = Path(model_path or (PROJECT_ROOT / "models" / "danmaku_classifier.onnx"))
        self.vocab_path = Path(vocab_path or (PROJECT_ROOT / "models" / "vocab.json"))
        self.enable_temporal_guard = enable_temporal_guard
        self._fallback = HeuristicProgressScorer()

        self.available = False
        self._session = None
        self._int8_weights: dict[str, np.ndarray] | None = None
        self._vocab: dict[str, int] = {}
        self._max_len = 64

        bin_path = Path(int8_bin_path) if int8_bin_path else _PKG_INT8_BIN
        meta_path = Path(int8_meta_path) if int8_meta_path else _PKG_INT8_META

        if not custom_onnx and bin_path.exists() and meta_path.exists():
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            self._max_len = int(meta.get("max_len", 64))
            self._vocab = {str(k): int(v) for k, v in meta["vocab"].items()}
            raw_int8 = np.frombuffer(bin_path.read_bytes(), dtype=np.int8)
            weights: dict[str, np.ndarray] = {}
            for name, info in meta["tensors"].items():
                off = int(info["offset"])
                length = int(info["length"])
                scale = float(info["scale"])
                shape = tuple(int(s) for s in info["shape"])
                arr = raw_int8[off : off + length].astype(np.float64) * scale
                weights[name] = arr.reshape(shape)
            self._int8_weights = weights
            self.available = True
        elif ort is not None and self.model_path.exists() and self.vocab_path.exists():
            vocab_payload = json.loads(self.vocab_path.read_text(encoding="utf-8"))
            self._max_len = int(vocab_payload.get("max_len", 64))
            self._vocab = {str(k): int(v) for k, v in vocab_payload["vocab"].items()}
            self._session = ort.InferenceSession(
                str(self.model_path),
                providers=["CPUExecutionProvider"],
            )
            self.available = True

    def _encode(self, text: str) -> np.ndarray:
        arr = np.zeros((1, self._max_len), dtype=np.int64)
        for i, ch in enumerate(list(text.lower())[: self._max_len]):
            arr[0, i] = self._vocab.get(ch, 1)  # 1 = <UNK>
        return arr

    def _forward_int8(self, text: str) -> np.ndarray:
        """与浏览器 `StandaloneEngine.predict()` 严格一致的反量化 TextCNN 前向计算。"""
        assert self._int8_weights is not None
        # 与 JS 一致：仅遍历实际字符有效窗口 + 至多 1 个纯 padding 窗口，并用向量化矩阵乘加速
        ids = self._encode(text)[0]
        emb_table = self._int8_weights["embedding.weight"]  # (vocab, dim)
        length = min(len(text), self._max_len)
        pooled_parts: list[np.ndarray] = []
        for idx in range(3):
            w = self._int8_weights[f"convs.{idx}.weight"]  # (channels, dim, k)
            b = self._int8_weights[f"convs.{idx}.bias"]    # (channels,)
            k = w.shape[2]
            eff_len = min(self._max_len, length + k)
            emb = emb_table[ids[:eff_len]]  # (eff_len, dim)
            windows = np.lib.stride_tricks.sliding_window_view(emb, k, axis=0)  # (win, dim, k)
            conv_out = np.einsum("wdk,cdk->wc", windows, w) + b
            best = np.maximum(0.0, conv_out.max(axis=0))
            pooled_parts.append(best)
        feat = np.concatenate(pooled_parts)
        return self._int8_weights["fc.weight"] @ feat + self._int8_weights["fc.bias"]

    @staticmethod
    def _softmax(logits: np.ndarray) -> np.ndarray:
        shifted = logits - np.max(logits)
        exp = np.exp(shifted)
        return exp / np.sum(exp)

    def score(
        self,
        text: str,
        episode: int,
        future_terms: list[SpoilerTerm],
        pack_id: str = "generic",
    ) -> tuple[Literal["SAFE", "MILD_HINT", "HARD_SPOILER"], float, str, list[str]]:
        if not self.available or (self._session is None and self._int8_weights is None):
            return self._fallback.score(text, episode, future_terms, pack_id)

        cleaned = normalize_danmaku_text(text)
        lowered = cleaned.lower()

        if self.enable_temporal_guard:
            # 1. 强时间切片护栏：命中未来集数才揭晓的词条或未并轨身份共现
            matched_future: list[str] = []
            max_ep = episode
            for ft in future_terms:
                raw_term = ft.term.strip()
                norm_term = normalize_danmaku_text(raw_term)
                if not norm_term:
                    continue
                if re.fullmatch(r"[A-Za-z0-9_]+", norm_term):
                    hit = bool(re.search(rf"(?<![A-Za-z0-9_]){re.escape(norm_term)}(?![A-Za-z0-9_])", cleaned, re.IGNORECASE))
                else:
                    hit = norm_term.lower() in lowered
                if hit:
                    matched_future.append(raw_term)
                    max_ep = max(max_ep, ft.revealed_at_ep)

            if matched_future:
                return (
                    "HARD_SPOILER",
                    0.97,
                    f"命中第 {max_ep} 集才揭晓的未来剧透词: {', '.join(matched_future[:3])}",
                    matched_future,
                )

            # 当前画面常规反应且无风险指针词，直接安全豁免，防止神经网络对正剧热词过度敏感
            if _CURRENT_REACTION_SAFE_RE.match(cleaned) and not _RISK_POINTER_RE.search(cleaned):
                return ("SAFE", 0.93, "当前剧情常规情绪弹幕", [])

        # 2. 同源 INT8 / ONNX TextCNN 神经网络前向推理
        if self._int8_weights is not None:
            logits = self._forward_int8(cleaned)
        else:
            input_ids = self._encode(cleaned)
            logits = self._session.run(["logits"], {"input_ids": input_ids})[0][0]
        probs = self._softmax(logits)
        pred_cls = int(np.argmax(probs))
        conf = float(probs[pred_cls])
        label = _LABEL_MAP[pred_cls]

        # 当已跨过全剧高危期且处于安全时间切片时，避免把已揭晓剧情误杀为“未来剧透”
        # 但“二周目/珍惜现在/后面很刀”等元剧透与通用隐晦剧透仍由模型正常拦截
        if self.enable_temporal_guard and pack_id != "generic" and label == "HARD_SPOILER":
            # 若句子明确是在感叹已揭晓的旧事实（不含未来指向词），予以放行
            has_future_pointer = bool(
                re.search(r"(后面|之后|接下来|下集|下一集|后期|最终|最后|其实|反派|卧底|真凶|死|杀|便当|自尽|黑化|背叛|叛徒|假死|欺骗)", cleaned)
            )
            # 若包含“其实是父女/其实是约翰提托”等，只要不在 future_terms 且无“后面/下集/死”等纯未来词，按当前集数已揭晓放行
            if not has_future_pointer:
                return ("SAFE", 0.88, "当前集数已揭晓剧情讨论（时间切片已解锁）", [])
            if re.search(r"(其实就是|其实是)", cleaned) and not re.search(r"(后面|之后|下集|死|杀|背叛|真凶|卧底|刺客)", cleaned):
                return ("SAFE", 0.88, "该身份/关系在当前集数已正式揭晓", [])

        reason = (
            f"ONNX TextCNN 模型判定为 {label} (置信度 {conf:.2f})"
            if label != "SAFE"
            else "ONNX TextCNN 语义判定安全"
        )
        return (label, round(conf, 4), reason, [])
