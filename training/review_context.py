"""Local, resumable review of timed windows, without displaying model or AI labels."""
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from training.timed_data import PRIVATE, LABELS


def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")
    tmp.replace(path)


def review(directory, ask=input):
    raw = (directory / "timed.json").read_bytes()
    rows = json.loads(raw)
    digest = hashlib.sha256(raw).hexdigest()
    path = directory / "review_progress.json"
    state = json.loads(path.read_bytes()) if path.exists() else {"sha256": digest, "labels": []}
    if state["sha256"] != digest:
        raise ValueError("数据集已变动，请先备份原复核进度，避免标签错位")
    answers = state["labels"]
    for i in range(len(answers), len(rows)):
        r = rows[i]
        print(f"\n{i + 1}/{len(rows)}  {r['work']}  {r['title']}  {r['ms'] / 1000:.3f} 秒")
        for ms, text in r["history"]:
            print(f"  {(ms - r['ms']) / 1000:.3f} 秒  {text!r}")
        print(f"  ▶ {r['text']!r}")
        while True:
            label = ask("s 正常 / h 暗示 / c 明示 / x 排除 / q 保存退出 > ").strip().lower()
            if label == "q":
                return
            if label in LABELS:
                answers.append(label)
                save(path, state)
                break
    reviewed = [dict(r, label=LABELS[y]) for r, y in zip(rows, answers, strict=True) if LABELS[y]]
    save(directory / "reviewed.json", reviewed)
    print("已复核", len(rows), "条，保留", len(reviewed), "条")


if __name__ == "__main__":
    review(PRIVATE)
