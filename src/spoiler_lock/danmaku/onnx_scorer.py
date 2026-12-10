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


class OnnxDanmakuScorer(L2ModelScorer):
    """结合「进度时间切片词表 + TextCNN ONNX 推理」的混合 L2 评分器。

    - 首先检查当前进度之后的未来高危词条与跨身份共现（保证随集数动态翻转 100% 精确）；
    - 然后使用 ONNX Runtime 对隐晦剧透、黑话暗示及未见泛化句式执行毫秒级神经网络推理；
    - 支持关闭进度感知模式的纯模型消融对照（`enable_temporal_guard=False`）。
    """

    def __init__(
        self,
        model_path: str | Path | None = None,
        vocab_path: str | Path | None = None,
        enable_temporal_guard: bool = True,
    ) -> None:
        self.model_path = Path(model_path or (PROJECT_ROOT / "models" / "danmaku_classifier.onnx"))
        self.vocab_path = Path(vocab_path or (PROJECT_ROOT / "models" / "vocab.json"))
        self.enable_temporal_guard = enable_temporal_guard
        self._fallback = HeuristicProgressScorer()

        self.available = False
        self._session = None
        self._vocab: dict[str, int] = {}
        self._max_len = 64

        if ort is not None and self.model_path.exists() and self.vocab_path.exists():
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
        if not self.available or self._session is None:
            return self._fallback.score(text, episode, future_terms, pack_id)

        cleaned = text.strip()
        lowered = cleaned.lower()

        if self.enable_temporal_guard:
            # 1. 强时间切片护栏：命中未来集数才揭晓的词条或未并轨身份共现
            matched_future: list[str] = []
            max_ep = episode
            for ft in future_terms:
                term = ft.term.strip()
                if not term:
                    continue
                if re.fullmatch(r"[A-Za-z0-9_]+", term):
                    hit = bool(re.search(rf"(?<![A-Za-z0-9_]){re.escape(term)}(?![A-Za-z0-9_])", cleaned, re.IGNORECASE))
                else:
                    hit = term.lower() in lowered
                if hit:
                    matched_future.append(term)
                    max_ep = max(max_ep, ft.revealed_at_ep)

            if matched_future:
                return (
                    "HARD_SPOILER",
                    0.97,
                    f"命中第 {max_ep} 集才揭晓的未来剧透词: {', '.join(matched_future[:3])}",
                    matched_future,
                )

            if pack_id == "steins_gate" and episode < 14 and re.search(r"(铃羽|打工战士)", cleaned) and re.search(r"(约翰[·・]?提托|John\s*Titor)", cleaned, re.IGNORECASE):
                return (
                    "HARD_SPOILER",
                    0.96,
                    "第 14 集前提前关联「铃羽/打工战士」与「约翰·提托」身份",
                    ["铃羽", "约翰·提托"],
                )
            if pack_id == "steins_gate" and episode < 20 and re.search(r"(店长|天王寺)", cleaned) and re.search(r"(?<![A-Za-z0-9_])FB(?![A-Za-z0-9_])", cleaned, re.IGNORECASE):
                return (
                    "HARD_SPOILER",
                    0.96,
                    "第 20 集前提前关联「店长/天王寺」与「FB」身份",
                    ["店长", "FB"],
                )

            # 当前画面常规反应且无风险指针词，直接安全豁免，防止神经网络对正剧热词过度敏感
            if _CURRENT_REACTION_SAFE_RE.match(cleaned) and not _RISK_POINTER_RE.search(cleaned):
                return ("SAFE", 0.93, "当前剧情常规情绪弹幕", [])

        # 2. ONNX TextCNN 神经网络前向推理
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
