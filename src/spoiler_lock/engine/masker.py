"""实体盲化脱敏引擎：在请求大模型前将番剧名、角色名及别名替换为无语义占位符。"""

from __future__ import annotations

import re
from typing import Iterable

from spoiler_lock.schemas import GraphNodeView, MaskMappingItem


def _term_pattern(term: str) -> str:
    """为实体/番剧词条生成带 ASCII 词边界隔离的正则片段，防止短英文代号误伤普通单词。"""
    escaped = re.escape(term)
    if re.match(r"^[A-Za-z0-9_]", term):
        escaped = r"(?<![A-Za-z0-9_])" + escaped
    if re.search(r"[A-Za-z0-9_]$", term):
        escaped = escaped + r"(?![A-Za-z0-9_])"
    return escaped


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

        # 1. 注册番剧标题与别名
        title_terms = sorted({t.strip() for t in show_titles if t and t.strip()}, key=len, reverse=True)
        if title_terms:
            show_ph = "[SHOW_01]"
            self._placeholder_to_name[show_ph] = title_terms[0]
            for term in title_terms:
                cf = term.casefold()
                self._term_to_placeholder[term] = show_ph
                if cf not in self._term_lower_to_placeholder:
                    self._term_lower_to_placeholder[cf] = show_ph
                    canonical_terms.append(term)
            self._mappings.append(
                MaskMappingItem(
                    placeholder=show_ph,
                    entity_id="show",
                    original_name=title_terms[0],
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
                cleaned = term.strip()
                cf = cleaned.casefold()
                if cleaned and cf not in self._term_lower_to_placeholder:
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
        """将文本中的实体和番剧名替换为匿名占位符，并记录命中词。"""
        if not text or not self._mask_pattern:
            return text

        def _replace(match: re.Match[str]) -> str:
            matched = match.group(0)
            ph = self._term_lower_to_placeholder.get(matched.casefold()) or self._term_to_placeholder[matched]
            self._matched_by_ph[ph].add(matched)
            return ph

        return self._mask_pattern.sub(_replace, text)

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
