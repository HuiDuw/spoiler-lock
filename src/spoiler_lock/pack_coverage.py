"""Measure the presence of episode facts without exposing their content."""

from collections.abc import Iterable

from spoiler_lock.schemas import SpoilerPack


def fact_episodes(pack: SpoilerPack) -> set[int]:
    return {f.revealed_at_ep for f in pack.facts if 1 <= f.revealed_at_ep <= pack.total_episodes}


def missing_ranges(episodes: int, covered: set[int]) -> list[list[int]]:
    """Inclusive intervals for contributors, bounded by the number of recorded facts."""
    if episodes <= 0:
        return []
    # 过滤越界集数，避免脏输入导致缺失区间超过总集数
    valid = sorted(number for number in covered if 1 <= number <= episodes)
    gaps = []
    start = 1
    for number in [*valid, episodes + 1]:
        if start < number:
            gaps.append([start, number - 1])
        start = number + 1
    return gaps


def coverage_totals(counts: Iterable[tuple[int, int]]) -> dict:
    episodes = covered = complete = 0
    for total, recorded in counts:
        if total < 0 or recorded < 0 or recorded > total:
            raise ValueError(f"无效的覆盖统计：{recorded}/{total}")
        episodes += total
        covered += recorded
        complete += total > 0 and recorded == total
    return {
        "episodes": episodes,
        "fact_episodes": covered,
        "percent": round(100 * covered / episodes, 1) if episodes else 0.0,
        "packs_with_facts_every_episode": complete,
    }
