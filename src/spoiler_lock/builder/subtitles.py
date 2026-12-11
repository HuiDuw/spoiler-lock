"""Parse time-coded subtitles without losing source cue numbers or multiline text."""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator


@dataclass(frozen=True)
class Cue:
    number: int
    text: str
    start_ms: int | None = None
    end_ms: int | None = None
    source: str = ""


_CLOCK = r"(\d+:[0-5]\d:[0-5]\d[,.]\d{1,3})"
_RANGE = re.compile(rf"^{_CLOCK}\s*-->\s*{_CLOCK}(?:\s+.*)?$")


def _millis(clock: str) -> int:
    if not re.fullmatch(_CLOCK, clock):
        raise ValueError(f"字幕时间无效：{clock}")
    h, m, rest = clock.replace(",", ".").split(":")
    sec, frac = rest.split(".")
    return ((int(h) * 60 + int(m)) * 60 + int(sec)) * 1000 + int(frac.ljust(3, "0"))


def parse_cues(filename: str, content: str) -> list[Cue]:
    suffix = Path(filename).suffix.lower()
    lines = content.lstrip("\ufeff").splitlines()
    cues = []

    def add(number: int, start: str, end: str, raw: str) -> None:
        a, b = _millis(start.strip()), _millis(end.strip())
        if b < a:
            raise ValueError(f"{filename} 第 {number} 条字幕结束早于开始")
        text = re.sub(r"\{[^}]*\}|<[^>]+>", "", raw)
        text = re.sub(r"\\[Nnh]|\s+", " ", text).strip()
        if text:
            cues.append(Cue(number, text, a, b, filename))

    if suffix == ".srt":
        # Some exporters omit the blank line separating consecutive cues.
        starts = [i for i, line in enumerate(lines) if "-->" in line]
        for index, i in enumerate(starts):
            match = _RANGE.fullmatch(lines[i].strip())
            if not match:
                raise ValueError(f"{filename} 第 {i + 1} 行时间轴无效")
            number = int(lines[i - 1]) if i and lines[i - 1].strip().isdigit() else index + 1
            stop = starts[index + 1] if index + 1 < len(starts) else len(lines)
            if stop < len(lines) and lines[stop - 1].strip().isdigit():
                stop -= 1
            add(number, *match.groups(), " ".join(lines[i + 1:stop]))
    elif suffix in {".ass", ".ssa"}:
        for number, line in enumerate(lines, 1):
            if not line.lstrip().lower().startswith("dialogue:"):
                continue
            fields = line.split(",", 9)
            if len(fields) != 10:
                raise ValueError(f"{filename} 第 {number} 行 Dialogue 格式无效")
            add(number, fields[1], fields[2], fields[9])
    elif suffix == ".txt":
        return [Cue(n, line.strip(), source=filename) for n, line in enumerate(lines, 1) if line.strip()]
    else:
        raise ValueError(f"不支持的格式：{suffix}")
    if len({c.number for c in cues}) != len(cues):
        raise ValueError(f"{filename} 存在重复字幕编号，请先重新编号")
    return sorted(cues, key=lambda c: (c.start_ms, c.number))


def scenes(cues: list[Cue], *, ai: bool) -> Iterator[list[Cue]]:
    """Partition all cues, including the episode tail. Never silently truncate text."""
    group = []
    size = 0
    for cue in cues:
        if group and (cue.source != group[-1].source
                      or (cue.end_ms is None) != (group[-1].end_ms is None)
                      or len(group) >= (60 if ai else 4)
                      or size + len(cue.text) > (3200 if ai else 320)
                      or (cue.start_ms or 0) - (group[-1].end_ms or 0) > (20000 if ai else 5000)
                      or (cue.end_ms or 0) - (group[0].start_ms or 0) > (120000 if ai else 12000)):
            yield group
            group = []
            size = 0
        group.append(cue)
        size += len(cue.text)
    if group:
        yield group
