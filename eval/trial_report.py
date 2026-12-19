"""Summarize voluntary local trial exports. No network, per-person output or text fields."""
import argparse
from collections import Counter
import json
from pathlib import Path

RATINGS = ("good", "over", "miss", "slow")
TASKS = ("add", "link", "resume", "recap", "plan", "discover")
OUTCOMES = ("easy", "hard", "blocked")
COUNTERS = ("segments", "total", "hidden", "pending")


def unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("记录含重复字段")
    return result


def parse(path):
    if path.stat().st_size > 16_384:
        raise ValueError("文件过大，请使用原始七天汇总")
    data = json.loads(path.read_bytes(), object_pairs_hook=unique_fields)
    if (not isinstance(data, dict) or set(data) != {"format", "days"}
            or data["format"] not in ("spoilerlock-trial-v1", "spoilerlock-trial-v2")
            or not isinstance(data["days"], list)
            or len(data["days"]) != 7):
        raise ValueError("只支持七天试用记录，不能导入纠错或进度反馈")
    fields = {"day", *COUNTERS, "rating"}
    if data["format"] == "spoilerlock-trial-v2":
        fields.add("watch")
    for i, row in enumerate(data["days"], 1):
        if not isinstance(row, dict) or set(row) != fields:
            raise ValueError("记录含未允许字段或缺少必要字段")
        watch = row.get("watch", {})
        if not isinstance(watch, dict) or any(k not in TASKS or v not in OUTCOMES for k, v in watch.items()):
            raise ValueError("追番评价含未允许的任务或选项")
        if any(type(row[k]) is not int or not 0 <= row[k] < 2**53 for k in ("day", *COUNTERS)):
            raise ValueError("计数必须为非负整数")
        if (row["day"] != i or not row["segments"] <= row["total"] <= row["segments"] * 100000
                or max(row["hidden"], row["pending"]) > row["total"]
                or row["rating"] not in (None, *RATINGS)
                or (not row["total"] and row["rating"] is not None)):
            raise ValueError("无效的天数、计数或评价")
    return data["days"]


def summarize(paths):
    if len({p.resolve() for p in paths}) != len(paths):
        raise ValueError("重复选择同一文件")
    active = [0] * 7
    watch_days = [0] * 7
    tasks = {k: Counter() for k in TASKS}
    ratings = Counter()
    counts = Counter()
    for path in paths:
        for i, row in enumerate(parse(path)):
            active[i] += int(row["segments"] > 0)
            if row["rating"]:
                ratings[row["rating"]] += 1
            watch_days[i] += int(bool(row.get("watch")))
            for task, outcome in row.get("watch", {}).items():
                tasks[task][outcome] += 1
            for key in COUNTERS:
                counts[key] += row[key]
    total = counts["total"]
    return dict(exports=len(paths), exports_with_requests_by_day=active, **counts,
                hidden_share=round(counts["hidden"] / total, 4) if total else None,
                pending_share=round(counts["pending"] / total, 4) if total else None,
                rated_days={r: ratings[r] for r in RATINGS},
                exports_with_watch_ratings_by_day=watch_days,
                watch_rated_days={k: {v: counts[v] for v in OUTCOMES} for k, counts in tasks.items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exports", type=Path, nargs="+")
    args = parser.parse_args()
    try:
        print(json.dumps(summarize(args.exports), indent=2))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
