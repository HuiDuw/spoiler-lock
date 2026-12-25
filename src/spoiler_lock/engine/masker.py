"""实体盲化脱敏引擎：在请求大模型前将番剧名、角色名及别名替换为无语义占位符。"""

from __future__ import annotations

import re
import unicodedata
from typing import Iterable

from spoiler_lock.schemas import GraphNodeView, MaskMappingItem

_INVISIBLE_CHARS_RE = re.compile(
    r"[\u00ad\u034f\u061c\u115f\u1160\u180e\u200b-\u200f\u202a-\u202e\u2060-\u206f\u2800\u3164\ufe00-\ufe0f\ufeff]"
)
_ASCII_WORD_CLASS = r"A-Za-z0-9_Ａ-Ｚａ-ｚ０-９"
_PLACEHOLDER_LIKE_RE = re.compile(r"^(?:CHAR|ORG|SHOW)_\d{2,}$", re.IGNORECASE)


def _char_to_pattern(ch: str) -> str:
    """为 ASCII 字母/数字展开全角等价字符类，并对正则元字符做安全转义。"""
    code = ord(ch)
    if ord("A") <= code <= ord("Z"):
        lo = chr(code + 32)
        fw_hi = chr(code + 0xFEE0)
        fw_lo = chr(ord(lo) + 0xFEE0)
        return f"[{ch}{lo}{fw_hi}{fw_lo}]"
    if ord("a") <= code <= ord("z"):
        hi = chr(code - 32)
        fw_hi = chr(ord(hi) + 0xFEE0)
        fw_lo = chr(code + 0xFEE0)
        return f"[{hi}{ch}{fw_hi}{fw_lo}]"
    if ord("0") <= code <= ord("9"):
        fw = chr(code + 0xFEE0)
        return f"[{ch}{fw}]"
    return re.escape(ch)


def _term_pattern(term: str) -> str:
    """为实体/番剧词条生成带中英全半角词边界隔离与元字符安全转义的正则片段。"""
    norm_term = _INVISIBLE_CHARS_RE.sub("", term)
    body = "".join(_char_to_pattern(ch) for ch in norm_term)
    if _PLACEHOLDER_LIKE_RE.fullmatch(norm_term):
        return rf"(?<!\[){body}(?!\])"
    if re.match(rf"^[{_ASCII_WORD_CLASS}]", norm_term):
        body = rf"(?<![{_ASCII_WORD_CLASS}])" + body
    if re.search(rf"[{_ASCII_WORD_CLASS}]$", norm_term):
        body = body + rf"(?![{_ASCII_WORD_CLASS}])"
    return body


class EntityMasker:
    """基于最长优先单次正则的实体双向盲化器。

    通过将已知实体名与番剧名替换为 `[CHAR_XX]` / `[ORG_XX]` / `[SHOW_X]`，
    从信息论层面切断大模型在预训练参数中调取后续剧透记忆的路径。
    """

    def __init__(
        self,
        nodes: list[GraphNodeView],
        show_titles: Iterable[str] = (),
    ) -> None:
        self._term_to_placeholder: dict[str, str] = {}
        self._term_lower_to_placeholder: dict[str, str] = {}
        self._placeholder_to_name: dict[str, str] = {}
        self._mappings: list[MaskMappingItem] = []
        canonical_terms: list[str] = []

        # 1. 注册番剧标题与别名（保留传入的首个非空主标题用于还原）
        ordered_titles = [t.strip() for t in show_titles if t and t.strip()]
        primary_title = ordered_titles[0] if ordered_titles else ""
        title_terms = sorted(set(ordered_titles), key=len, reverse=True)
        if title_terms:
            show_ph = "[SHOW_01]"
            self._placeholder_to_name[show_ph] = primary_title
            for term in title_terms:
                cleaned = _INVISIBLE_CHARS_RE.sub("", term)
                cf = unicodedata.normalize("NFKC", cleaned).casefold()
                self._term_to_placeholder[term] = show_ph
                self._term_to_placeholder[cleaned] = show_ph
                if cf and cf not in self._term_lower_to_placeholder:
                    self._term_lower_to_placeholder[cf] = show_ph
                    canonical_terms.append(cleaned)
            self._mappings.append(
                MaskMappingItem(
                    placeholder=show_ph,
                    entity_id="show",
                    original_name=primary_title,
                    matched_terms=[],
                )
            )

        # 2. 注册截至当前集数已登场的角色与组织
        char_idx = 1
        org_idx = 1
        for node in nodes:
            if node.role_type == "organization":
                ph = f"[ORG_{org_idx:02d}]"
                org_idx += 1
            else:
                ph = f"[CHAR_{char_idx:02d}]"
                char_idx += 1

            self._placeholder_to_name[ph] = node.name
            all_terms = [node.name, *node.aliases]
            for term in all_terms:
                cleaned = _INVISIBLE_CHARS_RE.sub("", term.strip())
                cf = unicodedata.normalize("NFKC", cleaned).casefold()
                if cleaned and cf and cf not in self._term_lower_to_placeholder:
                    self._term_to_placeholder[cleaned] = ph
                    self._term_lower_to_placeholder[cf] = ph
                    canonical_terms.append(cleaned)

            self._mappings.append(
                MaskMappingItem(
                    placeholder=ph,
                    entity_id=node.id,
                    original_name=node.name,
                    matched_terms=[],
                )
            )

        # 3. 按字符串长度降序编译单次扫描正则（大小写不敏感 + ASCII 边界隔离）
        sorted_terms = sorted(canonical_terms, key=len, reverse=True)
        if sorted_terms:
            pattern_str = "|".join(_term_pattern(t) for t in sorted_terms)
            self._mask_pattern: re.Pattern[str] | None = re.compile(pattern_str, re.IGNORECASE)
        else:
            self._mask_pattern = None

        placeholders = sorted(self._placeholder_to_name.keys(), key=len, reverse=True)
        if placeholders:
            self._unmask_pattern: re.Pattern[str] | None = re.compile(
                "|".join(re.escape(p) for p in placeholders)
            )
        else:
            self._unmask_pattern = None

        self._matched_by_ph: dict[str, set[str]] = {m.placeholder: set() for m in self._mappings}

    def mask(self, text: str) -> str:
        """将文本中的实体和番剧名替换为匿名占位符（先剥离隐形字符防绕过），并记录命中词。"""
        if not text or not self._mask_pattern:
            return text

        sanitized = _INVISIBLE_CHARS_RE.sub("", text)

        def _replace(match: re.Match[str]) -> str:
            matched = match.group(0)
            ph = (
                self._term_lower_to_placeholder.get(unicodedata.normalize("NFKC", matched).casefold())
                or self._term_lower_to_placeholder.get(matched.casefold())
                or self._term_lower_to_placeholder.get(matched.lower())
                or self._term_to_placeholder.get(matched)
            )
            if ph is None:
                return matched
            self._matched_by_ph[ph].add(matched)
            return ph

        return self._mask_pattern.sub(_replace, sanitized)

    def unmask(self, text: str) -> str:
        """将大模型生成的占位符安全还原为标准角色/组织名。"""
        if not text or not self._unmask_pattern:
            return text
        return self._unmask_pattern.sub(
            lambda m: self._placeholder_to_name.get(m.group(0), m.group(0)),
            text,
        )

    def get_active_mappings(self) -> list[MaskMappingItem]:
        """返回在本次请求中实际参与替换的映射列表（若均未命中也返回前序映射供调试）。"""
        active: list[MaskMappingItem] = []
        for item in self._mappings:
            hits = sorted(self._matched_by_ph.get(item.placeholder, set()))
            if hits:
                active.append(
                    MaskMappingItem(
                        placeholder=item.placeholder,
                        entity_id=item.entity_id,
                        original_name=item.original_name,
                        matched_terms=hits,
                    )
                )
        return active
