"""Local blind annotation. Two independent passes and adjudication are optional."""
import argparse
from collections import Counter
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


def _dataset(directory):
    raw = (directory / "timed.json").read_bytes()
    return json.loads(raw), hashlib.sha256(raw).hexdigest()


def _answers(path, digest, size):
    state = json.loads(path.read_bytes()) if path.exists() else {"sha256": digest, "labels": []}
    if not isinstance(state, dict) or state.get("sha256") != digest:
        raise ValueError("数据集已变动，请先备份原复核进度，避免标签错位")
    labels = state.get("labels")
    if (not isinstance(labels, list) or len(labels) > size
            or any(not isinstance(y, str) or y not in LABELS for y in labels)):
        raise ValueError("复核进度无效")
    return labels


def _pair(directory, digest, size):
    return [_answers(directory / f"review_{name}.json", digest, size) for name in ("a", "b")]


def _conflicts(directory, digest, size):
    a, b = _pair(directory, digest, size)
    if len(a) != size or len(b) != size:
        raise ValueError("两轮独立复核尚未完成")
    indices = [i for i in range(size) if a[i] != b[i]]
    # Bind adjudication to both complete passes, even if the number of conflicts stays the same.
    key = hashlib.sha256((digest + "".join(a) + "".join(b)).encode()).hexdigest()
    return a, indices, key


def status(directory):
    rows, digest = _dataset(directory)
    n = len(rows)
    a, b = _pair(directory, digest, n)
    result = dict(total=n, a=len(a), b=len(b), conflicts=None, resolved=0, ready=False)
    if n and len(a) == len(b) == n:
        _, indices, key = _conflicts(directory, digest, n)
        decisions = _answers(directory / "review_resolve.json", key, len(indices))
        expected = sum(a.count(y) * b.count(y) for y in LABELS) / (n * n)
        agreement = 1 - len(indices) / n
        result.update(conflicts=len(indices), resolved=len(decisions), agreement=round(agreement, 4),
                      kappa=round((agreement - expected) / (1 - expected), 4) if expected < 1 else None,
                      ready=len(decisions) == len(indices))
    return result


def adjudicated(directory):
    """Derive labels at use time. A stale reviewed.json can never complete this workflow."""
    rows, digest = _dataset(directory)
    labels, indices, key = _conflicts(directory, digest, len(rows))
    decisions = _answers(directory / "review_resolve.json", key, len(indices))
    if len(decisions) != len(indices):
        raise ValueError("分歧复核尚未完成")
    for i, label in zip(indices, decisions, strict=True):
        labels[i] = label
    return [dict(r, label=LABELS[y]) for r, y in zip(rows, labels, strict=True) if LABELS[y]]


def review(directory, ask=input, *, reviewer="progress", limit=None):
    if reviewer not in {"progress", "a", "b", "resolve"} or (limit is not None and limit < 1):
        raise ValueError("复核选项无效")
    rows, digest = _dataset(directory)
    indices = list(range(len(rows)))
    if reviewer == "resolve":
        _, indices, digest = _conflicts(directory, digest, len(rows))
    path = directory / f"review_{reviewer}.json"
    answers = _answers(path, digest, len(indices))
    start = len(answers)
    while len(answers) < len(indices):
        if limit and len(answers) - start >= limit:
            return
        r = rows[indices[len(answers)]]
        print(f"\n{len(answers) + 1}/{len(indices)}  {r['work']}  {r['title']!r}  {r['ms'] / 1000:.3f} 秒")
        for ms, text in r["history"]:
            print(f"  {(ms - r['ms']) / 1000:.3f} 秒  {text!r}")
        print(f"  ▶ {r['text']!r}")
        while True:
            label = ask("s 正常 / h 暗示 / c 明示 / x 排除 / u 撤销上一条 / q 保存退出 > ").strip().lower()
            if label == "q":
                return
            if label == "u" and answers:
                answers.pop()
            elif label in LABELS:
                answers.append(label)
            else:
                continue
            save(path, dict(sha256=digest, labels=answers))
            break
    if reviewer == "resolve":
        reviewed = adjudicated(directory)
        save(directory / "adjudicated.json", reviewed)
        print(status(directory), "保留", dict(Counter(r["label"] for r in reviewed)))
        return
    if reviewer != "progress":
        print("本轮已完成", len(answers), "条")
        return
    reviewed = [dict(r, label=LABELS[y]) for r, y in zip(rows, answers, strict=True) if LABELS[y]]
    save(directory / "reviewed.json", reviewed)
    print("已复核", len(rows), "条，保留", len(reviewed), "条")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reviewer", choices=["progress", "a", "b", "resolve", "status"], default="progress")
    parser.add_argument("--limit", type=int, help="每次最多新标注的条数")
    args = parser.parse_args()
    if args.reviewer == "status":
        print(json.dumps(status(PRIVATE), ensure_ascii=False))
    else:
        review(PRIVATE, reviewer=args.reviewer, limit=args.limit)
