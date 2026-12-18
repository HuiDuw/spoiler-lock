"""Parse time-coded subtitles without losing source cue numbers or multiline text."""

import html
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
_VTT_CLOCK = r"(?:\d+:[0-5]\d:[0-5]\d\.\d{1,3}|[0-5]?\d:[0-5]\d\.\d{1,3})"
_VTT_RANGE = re.compile(rf"^({_VTT_CLOCK})\s*-->\s*({_VTT_CLOCK})(?:\s+.*)?$")
_ASS_DRAWING_RE = re.compile(r"\{[^}]*\\p[1-9]\d*(?=[\\}])[^}]*\}.*?(?=\{[^}]*\\p0(?=[\\}])[^}]*\}|$)", re.IGNORECASE)


def clean_subtitle_text(raw: str) -> str:
    """清理 ASS 矢量绘图坐标、花括号/尖括号标签与 HTML 实体及换行控制符，返回干净台词文本。"""
    text = _ASS_DRAWING_RE.sub("", raw or "")
    text = re.sub(r"\{[^}]*\}|<[^>]+>", "", text)
    text = html.unescape(text)
    return re.sub(r"\\[Nnh]|\s+", " ", text).strip()


def _millis(clock: str, *, allow_short: bool = False) -> int:
    if allow_short and clock.count(":") == 1:
        clock = "0:" + clock
    if not re.fullmatch(_CLOCK, clock):
        raise ValueError(f"字幕时间无效：{clock}")
    h, m, rest = clock.replace(",", ".").split(":")
    sec, frac = rest.split(".")
    return ((int(h) * 60 + int(m)) * 60 + int(sec)) * 1000 + int(frac.ljust(3, "0"))


def parse_cues(filename: str, content: str) -> list[Cue]:
    suffix = Path(filename).suffix.lower()
    lines = content.lstrip("\ufeff").splitlines()
    cues: list[Cue] = []

    def add(number: int, start: str, end: str, raw: str, *, allow_short: bool = False) -> None:
        a, b = _millis(start.strip(), allow_short=allow_short), _millis(end.strip(), allow_short=allow_short)
        if b < a:
            raise ValueError(f"{filename} 第 {number} 条字幕结束早于开始")
        text = clean_subtitle_text(raw)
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
        start_idx, end_idx, text_idx, col_count = 1, 2, 9, 10
        for number, line in enumerate(lines, 1):
            stripped = line.lstrip()
            low = stripped.lower()
            if low.startswith("format:"):
                cols = [c.strip().lower() for c in stripped.split(":", 1)[1].split(",")]
                if {"start", "end", "text"}.issubset(cols):
                    start_idx = cols.index("start")
                    end_idx = cols.index("end")
                    text_idx = cols.index("text")
                    col_count = len(cols)
                continue
            if not low.startswith("dialogue:"):
                continue
            body = re.sub(r"^dialogue:\s*", "", stripped, flags=re.IGNORECASE)
            fields = body.split(",", col_count - 1)
            if len(fields) != col_count:
                raise ValueError(f"{filename} 第 {number} 行 Dialogue 格式无效")
            add(number, fields[start_idx], fields[end_idx], fields[text_idx])
    elif suffix == ".vtt":
        blocks: list[tuple[int, list[str]]] = []
        cur_lines: list[str] = []
        cur_start = 1
        for line_no, raw_line in enumerate(lines, 1):
            if raw_line.strip() == "":
                if cur_lines:
                    blocks.append((cur_start, cur_lines))
                    cur_lines = []
            else:
                if not cur_lines:
                    cur_start = line_no
                cur_lines.append(raw_line)
        if cur_lines:
            blocks.append((cur_start, cur_lines))

        reserved_nums: set[int] = set()
        parsed_blocks: list[tuple[int | None, int, re.Match[str], str]] = []
        for idx, (start_line, blk) in enumerate(blocks):
            head = blk[0].strip()
            if idx == 0 and head.startswith("WEBVTT"):
                continue
            if head == "NOTE" or head.startswith(("NOTE ", "NOTE\t", "STYLE", "REGION")):
                continue
            explicit_num: int | None = None
            if "-->" in blk[0]:
                time_idx = 0
                time_line_no = start_line
            elif len(blk) >= 2 and "-->" in blk[1]:
                time_idx = 1
                time_line_no = start_line + 1
                if head.isdigit():
                    explicit_num = int(head)
                    reserved_nums.add(explicit_num)
            else:
                continue
            match = _VTT_RANGE.fullmatch(blk[time_idx].strip())
            if not match:
                raise ValueError(f"{filename} 第 {time_line_no} 行时间轴无效")
            parsed_blocks.append((explicit_num, time_line_no, match, " ".join(blk[time_idx + 1:])))

        next_auto = 1
        for explicit_num, _line_no, match, raw_text in parsed_blocks:
            if explicit_num is None:
                while next_auto in reserved_nums:
                    next_auto += 1
                num = next_auto
                next_auto += 1
            else:
                num = explicit_num
            add(num, *match.groups(), raw_text, allow_short=True)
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
