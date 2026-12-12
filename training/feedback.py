"""Review local, explicitly exported corrections. Never infer a training label from a button."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Literal
import unicodedata

from pydantic import BaseModel, ConfigDict, Field, ValidationError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from training.real_data import CONTACT, key
from training.review_context import save
from training.train_precision import PRIVATE, REAL, reserved
from eval.spoilerbench import load


class Correction(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    work: str = Field(min_length=1, max_length=32)
    text: str = Field(min_length=1, max_length=96)
    episode: int = Field(ge=0, le=999)
    position_ms: int = Field(ge=0, le=2147483000)
    kind: Literal["fp", "fn"]
    mode: Literal["standalone", "local_backend"]
    risk_mode: Literal["off", "protect", "balanced"]


def parse(row):
    try:
        item = Correction.model_validate(row)
    except ValidationError:
        raise ValueError("纠错记录字段错误") from None
    for value in (item.work, item.text):
        normalized = unicodedata.normalize("NFKC", value)
        if CONTACT.search(normalized) or any(unicodedata.category(c).startswith("C") for c in normalized):
            raise ValueError("疑似联系方式或控制字符")
    if not re.fullmatch(r"[\w-]+", item.work) or not key(item.text):
        raise ValueError("作品代号或文本无效")
    return item


def collect(paths, excluded):
    unique, conflicts, counts = {}, set(), Counter()
    for path in paths:
        if path.stat().st_size > 2_000_000:
            raise ValueError("请使用扩展直接导出的纠错文件")
        data = json.loads(path.read_bytes())
        if (not isinstance(data, dict) or set(data) != {"format", "rows"}
                or data["format"] != "spoilerlock-corrections-v1" or not isinstance(data["rows"], list)
                or not 1 <= len(data["rows"]) <= 500):
            raise ValueError("需要含原文的逐条纠错导出，进度反馈不能用于训练")
        for row in data["rows"]:
            try:
                item = parse(row)
            except ValueError:
                counts["invalid"] += 1
                continue
            k = key(item.text)
            if k in excluded:
                counts["reserved"] += 1
            elif k in unique:
                if unique[k].kind != item.kind:
                    conflicts.add(k)
                counts["duplicates"] += 1
            else:
                unique[k] = item
    counts["conflicts"] = len(conflicts)
    return [r for k, r in unique.items() if k not in conflicts], counts


def digest(item):
    return hashlib.sha256(item.model_dump_json().encode()).hexdigest()


def review(items, directory, ask=input):
    directory.mkdir(exist_ok=True, parents=True)
    path = directory / "feedback_review.json"
    prior = json.loads(path.read_bytes()) if path.exists() else []
    labels = {digest(parse(row["item"])): row["label"] for row in prior}
    state = [dict(item=r.model_dump(), label=labels.get(digest(r))) for r in items]
    save(path, state)
    for i, (item, row) in enumerate(zip(items, state, strict=True)):
        if row["label"] is not None:
            continue
        print(f"{i + 1}/{len(items)}  {item.work}  第 {item.episode} 集  {item.position_ms/1000:.3f} 秒")
        print(repr(item.text))
        while True:
            label = ask("s 通用安全 / h 暗示 / c 明示 / x 需剧情背景或不确定 / q 退出 > ").strip().lower()
            if label == "q":
                return
            if label in {"s", "h", "c", "x"}:
                row["label"] = label
                save(path, state)
                break
    print("复核完成", dict(Counter(r["label"] for r in state)))


def reviewed_pairs(directory, excluded):
    state = json.loads((directory / "feedback_review.json").read_bytes())
    pairs, seen = [], set(excluded)
    for row in state:
        item = parse(row["item"])
        k, label = key(item.text), row["label"]
        if label not in {"s", "h", "c", "x"} or k in seen:
            raise ValueError("复核未完成，或包含重复及保留集样本")
        seen.add(k)
        if label != "x":
            pairs.append((item.text, int(label != "s")))
    if not pairs:
        raise ValueError("没有可训练的复核记录")
    return pairs


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exports", type=Path, nargs="+")
    args = parser.parse_args()
    samples, stats = collect(args.exports, reserved() | {key(r.text) for r in load(REAL / "train.json")})
    print("待复核", len(samples), "过滤统计", dict(stats))
    if not samples:
        parser.error("没有可用的逐条纠错记录")
    review(samples, PRIVATE)
