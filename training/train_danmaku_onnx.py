"""使用 PyTorch (GPU/CUDA) 训练轻量多尺度字符 TextCNN 弹幕剧透分类器并导出 ONNX。"""

from __future__ import annotations

import json
import time
from collections import Counter
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
from torch.utils.data import DataLoader, TensorDataset

ROOT = Path(__file__).resolve().parents[1]
DATASET_DIR = ROOT / "data" / "datasets"
MODELS_DIR = ROOT / "models"

MAX_LEN = 64
PAD_ID = 0
UNK_ID = 1


def load_jsonl(path: Path) -> tuple[list[str], list[int]]:
    texts: list[str] = []
    labels: list[int] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        texts.append(item["text"])
        labels.append(int(item["label"]))
    return texts, labels


def build_vocab(texts: list[str], min_freq: int = 1) -> dict[str, int]:
    counter: Counter[str] = Counter()
    for t in texts:
        counter.update(t.lower())
    vocab = {"<PAD>": PAD_ID, "<UNK>": UNK_ID}
    for ch, freq in counter.most_common():
        if freq >= min_freq and ch not in vocab:
            vocab[ch] = len(vocab)
    return vocab


def encode_texts(texts: list[str], vocab: dict[str, int], max_len: int = MAX_LEN) -> np.ndarray:
    arr = np.full((len(texts), max_len), PAD_ID, dtype=np.int64)
    for idx, t in enumerate(texts):
        chars = list(t.lower())[:max_len]
        for j, ch in enumerate(chars):
            arr[idx, j] = vocab.get(ch, UNK_ID)
    return arr


def _compute_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> tuple[float, dict]:
    """零第三方依赖计算 3 分类 Precision / Recall / F1 与 Macro-F1。"""
    names = ["SAFE", "MILD_HINT", "HARD_SPOILER"]
    report: dict[str, dict[str, float | int]] = {}
    f1s: list[float] = []
    for cls_id, name in enumerate(names):
        tp = int(np.sum((y_pred == cls_id) & (y_true == cls_id)))
        fp = int(np.sum((y_pred == cls_id) & (y_true != cls_id)))
        fn = int(np.sum((y_pred != cls_id) & (y_true == cls_id)))
        prec = tp / max(1, tp + fp)
        rec = tp / max(1, tp + fn)
        f1 = (2 * prec * rec) / max(1e-9, prec + rec)
        f1s.append(f1)
        report[name] = {
            "precision": round(prec, 4),
            "recall": round(rec, 4),
            "f1-score": round(f1, 4),
            "support": int(np.sum(y_true == cls_id)),
        }
    macro_f1 = float(sum(f1s) / len(f1s))
    return macro_f1, report


class DanmakuTextCNN(nn.Module):
    """面向短文本弹幕的多尺度 1D CNN 分类器，推理时仅需单个 ONNX 前向计算。"""

    def __init__(self, vocab_size: int, embed_dim: int = 96, num_filters: int = 96, num_classes: int = 3) -> None:
        super().__init__()
        self.embedding = nn.Embedding(vocab_size, embed_dim, padding_idx=PAD_ID)
        self.convs = nn.ModuleList(
            [nn.Conv1d(embed_dim, num_filters, kernel_size=k) for k in (2, 3, 4)]
        )
        self.dropout = nn.Dropout(0.25)
        self.fc = nn.Linear(num_filters * 3, num_classes)

    def forward(self, input_ids: torch.Tensor) -> torch.Tensor:
        x = self.embedding(input_ids).transpose(1, 2)  # [B, E, L]
        pooled = [torch.relu(conv(x)).amax(dim=2) for conv in self.convs]
        feat = torch.cat(pooled, dim=1)
        return self.fc(self.dropout(feat))


def main() -> None:
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    train_texts, train_labels = load_jsonl(DATASET_DIR / "bili_spoiler_train.jsonl")
    val_texts, val_labels = load_jsonl(DATASET_DIR / "bili_spoiler_val.jsonl")

    vocab = build_vocab(train_texts, min_freq=1)
    x_train = torch.tensor(encode_texts(train_texts, vocab), dtype=torch.long)
    y_train = torch.tensor(train_labels, dtype=torch.long)
    x_val = torch.tensor(encode_texts(val_texts, vocab), dtype=torch.long)
    y_val_np = np.array(val_labels, dtype=np.int64)

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"使用训练设备: {device} | 训练集={len(train_texts)} | 独立验证集={len(val_texts)} | 词表={len(vocab)}")

    model = DanmakuTextCNN(vocab_size=len(vocab)).to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=2e-3, weight_decay=1e-4)
    criterion = nn.CrossEntropyLoss()

    loader = DataLoader(TensorDataset(x_train, y_train), batch_size=128, shuffle=True)
    t0 = time.perf_counter()
    best_f1 = 0.0
    best_state = None

    for epoch in range(1, 13):
        model.train()
        total_loss = 0.0
        for bx, by in loader:
            bx, by = bx.to(device), by.to(device)
            optimizer.zero_grad()
            logits = model(bx)
            loss = criterion(logits, by)
            loss.backward()
            optimizer.step()
            total_loss += float(loss.item()) * len(bx)

        model.eval()
        with torch.no_grad():
            val_logits = model(x_val.to(device))
            preds = val_logits.argmax(dim=1).cpu().numpy()
        macro_f1, _ = _compute_metrics(y_val_np, preds)
        print(f"Epoch {epoch:02d} | train_loss={total_loss / len(train_texts):.4f} | val_macro_f1={macro_f1:.4f}")
        if macro_f1 >= best_f1:
            best_f1 = macro_f1
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}

    train_sec = round(time.perf_counter() - t0, 2)
    assert best_state is not None
    model.load_state_dict(best_state)
    model.cpu().eval()

    with torch.no_grad():
        final_preds = model(x_val).argmax(dim=1).numpy()
    best_f1, report = _compute_metrics(y_val_np, final_preds)

    onnx_path = MODELS_DIR / "danmaku_classifier.onnx"
    dummy_input = torch.zeros((1, MAX_LEN), dtype=torch.long)
    torch.onnx.export(
        model,
        dummy_input,
        str(onnx_path),
        input_names=["input_ids"],
        output_names=["logits"],
        dynamic_axes={"input_ids": {0: "batch_size"}, "logits": {0: "batch_size"}},
        opset_version=17,
        dynamo=False,
    )

    vocab_path = MODELS_DIR / "vocab.json"
    vocab_path.write_text(
        json.dumps({"max_len": MAX_LEN, "vocab": vocab}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    metrics = {
        "device": str(device),
        "train_samples": len(train_texts),
        "val_samples": len(val_texts),
        "train_seconds": train_sec,
        "val_macro_f1": round(best_f1, 4),
        "onnx_size_kb": round(onnx_path.stat().st_size / 1024.0, 1),
        "classification_report": report,
    }
    (MODELS_DIR / "metrics.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"ONNX 导出完成 -> {onnx_path} ({metrics['onnx_size_kb']} KB), val_macro_f1={best_f1:.4f}")


if __name__ == "__main__":
    main()
