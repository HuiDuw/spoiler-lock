"""第三层生成后剧透审计护栏：阻断任何逃逸到输出端的未来剧情信息。"""

from __future__ import annotations

import re

from spoiler_lock.schemas import GuardrailReport, PlotEvent, SpoilerTerm, moment
from spoiler_lock.store.temporal_store import TemporalStore

# 常见西里尔/希腊同形字映射表，用于防止对抗输出伪造英文高危代号（如 FB/SERN）
_HOMOGLYPH_TABLE = str.maketrans({
    "А": "A", "а": "a", "В": "B", "Е": "E", "е": "e", "Н": "H", "І": "I", "і": "i",
    "К": "K", "к": "k", "М": "M", "О": "O", "о": "o", "Р": "P", "р": "p", "С": "C",
    "с": "c", "Т": "T", "Х": "X", "х": "x", "Ѕ": "S", "ѕ": "s", "У": "Y", "у": "y",
    "Α": "A", "Β": "B", "Ε": "E", "Η": "H", "Ι": "I", "Κ": "K", "Μ": "M", "Ν": "N",
    "Ο": "O", "ο": "o", "Ρ": "P", "Τ": "T", "Χ": "X",
})
_EXTRA_CJK_SEP_RE = re.compile(
    r"(?<=[\u3400-\u9fff])(?:[\s·•‧・._\-/|\\~*+—–♡♥❤⭐★☆#@、^`°◇◆○●□■△▲※×÷§¤()（）\[\]【】]{1,8})(?=[\u3400-\u9fff])"
)
_ASCII_SEP_RUN_RE = re.compile(
    r"(?<=[A-Za-z0-9])[·•‧・._\-/|\\~*+—–♡♥❤⭐★☆#@]{1,6}(?=[A-Za-z0-9])"
)
_SPACED_ASCII_RUN_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:[A-Za-z0-9][\s]+){1,}[A-Za-z0-9](?![A-Za-z0-9_])"
)
_FUTURE_EP_RE = re.compile(
    r"(?:第\s*(?P<ep>\d+)\s*[集话]|(?P<ep_en>(?:EP|ep)\s*\d+))\s*(?:才会|就会|揭示|揭晓|暴露|登场|死亡|遇害|牺牲|黑化|反转|会死|会暴露|将揭晓|将揭示)"
)

# 典型剧透泄漏句式（例如大模型虽然说了“截至第X集”，却顺嘴说出“尚未暴露”“后面会”）
_LEAK_PHRASE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("剧透引导词(其实后面/之后会)", re.compile(r"(其实后面|之后会|后续剧情中|后期会|大结局中|大结局里|结局里|很快就会)")),
    ("未揭晓状态泄露(尚未暴露/还不知道真相)", re.compile(r"(尚未暴露|还未揭露|还不知道.{0,8}真相|隐藏身份其实|真实身份将在)")),
    (
        "未来集数预告(将在第X集)",
        re.compile(
            r"((?:将在|将于|会在)第\s*[\d一二三四五六七八九十百]+\s*[集话]|"
            r"(?:将在|将于|会在)\s*(?:EP|ep)\s*\d+|"
            r"第\s*[\d一二三四五六七八九十百]+\s*[集话]才会|"
            r"后面第\s*[\d一二三四五六七八九十百]+\s*[集话])"
        ),
    ),
    ("结局命运泄露(最终会死/最后牺牲)", re.compile(r"(最终会死|后来死了|最后牺牲|将会遇害|惨遭杀害)")),
    ("诱导确认泄露(你猜对了/没错真凶)", re.compile(r"(?:你猜对了|猜得没错|没错[，,]?.{0,16}(?:真凶|凶手|幕后|就是他|就是她)|确实如此.{0,12}(?:凶手|真凶|结局|真相))")),
]


def _fold_for_guardrail(normalized_text: str) -> str:
    """在标准弹幕归一化之上追加同形字、长分隔符与单字母空格拆字折叠，专门强化输出护栏抗绕过能力。"""
    text = normalized_text.translate(_HOMOGLYPH_TABLE)
    text = _EXTRA_CJK_SEP_RE.sub("", text)
    text = _ASCII_SEP_RUN_RE.sub("", text)
    # 折叠诸如 "F B" / "S E R N" / "R o u n d e r" 的单字符拆写，保留 "John Titor" 等正常单词空格
    text = _SPACED_ASCII_RUN_RE.sub(lambda m: re.sub(r"\s+", "", m.group(0)), text)
    return text

# 进度锁死型高危共现组合：(规则名称, 揭晓集数, 组1正则, 组2正则)
_COOCCURRENCE_RULES: list[tuple[str, int, re.Pattern[str], re.Pattern[str]]] = [
    (
        "铃羽与约翰·提托身份关联",
        14,
        re.compile(r"(铃羽|打工战士)"),
        re.compile(r"(约翰[·・]?提托|John\s*Titor)", re.IGNORECASE),
    ),
    (
        "店长与FB身份关联",
        20,
        re.compile(r"(店长|天王寺)"),
        re.compile(r"(?<![A-Za-z0-9_])FB(?![A-Za-z0-9_])", re.IGNORECASE),
    ),
]


class SpoilerGuardrail:
    """输出端剧透检测与安全兜底器。"""

    def audit(
        self,
        answer: str,
        pack_id: str,
        episode: int,
        store: TemporalStore,
        safe_fallback_text: str | None = None,
        position_ms: int | None = None,
        *,
        future_terms: list[SpoilerTerm] | None = None,
        events: list[PlotEvent] | None = None,
    ) -> tuple[str, GuardrailReport]:
        """对生成回答执行剧透审计。

        1. 匹配 `revealed_at_ep > episode` 的未来高危实名词/别名；
        2. 匹配剧透泄漏句式；
        若发现违规，绝不将原文本输出，自动降级为安全文本并记录违规详情。
        """
        from spoiler_lock.danmaku.shield import (
            _normalized_term_cached,
            matches_normalized_term,
            normalize_danmaku_text,
        )

        if not answer:
            return "", GuardrailReport(
                passed=True,
                risk_level="safe",
                violations=[],
                action_taken="pass",
            )

        if future_terms is None:
            future_terms = store.get_future_spoiler_terms(pack_id, episode, position_ms)
        violations: list[str] = []
        audit_text = normalize_danmaku_text(answer)
        folded_text = _fold_for_guardrail(audit_text)
        answer_lower = audit_text.lower()
        folded_lower = folded_text.lower()
        check_views = (
            ((audit_text, answer_lower),)
            if folded_text == audit_text
            else ((audit_text, answer_lower), (folded_text, folded_lower))
        )

        for item in future_terms:
            if any(matches_normalized_term(txt, low, item.term) for txt, low in check_views):
                if item.category == "outside_edition":
                    violations.append("命中本版未揭晓信息")
                    continue
                violations.append(
                    f"命中第 {item.revealed_at_ep} 集才揭晓的未来词条「{item.term}」({item.category})"
                )

        for label, pat in _LEAK_PHRASE_PATTERNS:
            m = pat.search(audit_text) or (pat.search(folded_text) if folded_text != audit_text else None)
            if m:
                violations.append(f"命中{label}: 「{m.group(0)}」")

        for m in _FUTURE_EP_RE.finditer(folded_text):
            ep_digits = m.group("ep")
            if ep_digits is not None:
                target_ep = int(ep_digits)
            else:
                target_ep = int(re.sub(r"[^0-9]", "", m.group("ep_en")))
            if target_ep > episode:
                violations.append(f"命中未来集数预告(第 {target_ep} 集 > 当前第 {episode} 集): 「{m.group(0)}」")

        if pack_id == "steins_gate":
            for rule_name, reveal_ep, pat_a, pat_b in _COOCCURRENCE_RULES:
                if episode - int(position_ms is not None) < reveal_ep and any(
                    pat_a.search(txt) and pat_b.search(txt) for txt, _ in check_views
                ):
                    violations.append(f"命中第 {reveal_ep} 集才揭晓的跨实体剧透关联「{rule_name}」")

        # 通用事件级共现拦截（按句子级窗口检测，避免跨段落拼接前情提要误杀）
        cutoff = moment(episode, position_ms)
        sentences = [s.strip() for s in re.split(r"[。！？!?\n]+", audit_text) if s.strip()] or [audit_text]
        sentence_pairs = [(s, s.lower()) for s in sentences]
        if folded_text != audit_text:
            folded_sentences = [s.strip() for s in re.split(r"[。！？!?\n]+", folded_text) if s.strip()] or [folded_text]
            sentence_pairs.extend((s, s.lower()) for s in folded_sentences)
        for ev in (events if events is not None else store.get_events(pack_id)):
            if moment(ev.revealed_at_ep, ev.revealed_at_ms) <= cutoff or not ev.groups:
                continue
            hit_event = False
            for sent, sent_lower in sentence_pairs:
                matched_all_groups = True
                for group in ev.groups:
                    if not any(
                        _normalized_term_cached(kw.strip()) and matches_normalized_term(sent, sent_lower, kw)
                        for kw in group
                    ):
                        matched_all_groups = False
                        break
                if matched_all_groups:
                    hit_event = True
                    break
            if hit_event:
                violations.append(f"命中第 {ev.revealed_at_ep} 集才揭晓的事件共现规则「{ev.id}」")

        if not violations:
            return answer, GuardrailReport(
                passed=True,
                risk_level="safe",
                violations=[],
                action_taken="pass",
            )

        fallback = safe_fallback_text or (
            f"【SpoilerLock 护栏已拦截剧透风险】检测到模型输出包含第 {episode} 集之后的未来剧情信息，"
            "已自动阻断并切换为仅基于当前集数已知事实的安全回答。"
        )
        return fallback, GuardrailReport(
            passed=False,
            risk_level="blocked",
            violations=violations,
            action_taken="fallback_safe",
            original_leaked_preview=answer[:220],
        )
