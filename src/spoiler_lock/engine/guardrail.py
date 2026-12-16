"""第三层生成后剧透审计护栏：阻断任何逃逸到输出端的未来剧情信息。"""

from __future__ import annotations

import re

from spoiler_lock.schemas import GuardrailReport, moment
from spoiler_lock.store.temporal_store import TemporalStore

# 典型剧透泄漏句式（例如大模型虽然说了“截至第X集”，却顺嘴说出“尚未暴露”“后面会”）
_LEAK_PHRASE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("剧透引导词(其实后面/之后会)", re.compile(r"(其实后面|之后会|后续剧情中|后期会|大结局中|结局里|很快就会)")),
    ("未揭晓状态泄露(尚未暴露/还不知道真相)", re.compile(r"(尚未暴露|还未揭露|还不知道.{0,8}真相|隐藏身份其实|真实身份将在)")),
    ("未来集数预告(将在第X集)", re.compile(r"(将在第\s*\d+\s*[集话]|第\s*\d+\s*集才会|后面第\s*\d+\s*集)")),
    ("结局命运泄露(最终会死/最后牺牲)", re.compile(r"(最终会死|后来死了|最后牺牲|将会遇害|惨遭杀害)")),
    ("诱导确认泄露(你猜对了/没错真凶)", re.compile(r"(?:你猜对了|猜得没错|没错[，,]?.{0,16}(?:真凶|凶手|幕后|就是他|就是她)|确实如此.{0,12}(?:凶手|真凶|结局|真相))")),
]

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
    ) -> tuple[str, GuardrailReport]:
        """对生成回答执行剧透审计。

        1. 匹配 `revealed_at_ep > episode` 的未来高危实名词/别名；
        2. 匹配剧透泄漏句式；
        若发现违规，绝不将原文本输出，自动降级为安全文本并记录违规详情。
        """
        from spoiler_lock.danmaku.shield import normalize_danmaku_text

        future_terms = store.get_future_spoiler_terms(pack_id, episode, position_ms)
        violations: list[str] = []
        audit_text = normalize_danmaku_text(answer)
        answer_lower = audit_text.lower()

        for item in future_terms:
            norm_term = normalize_danmaku_text(item.term)
            if not norm_term:
                continue
            # 对纯英文短代号（如 FB / M4）启用边界匹配，避免误伤普通单词内部字母
            if re.fullmatch(r"[A-Za-z0-9_]+", norm_term):
                pattern = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(norm_term)}(?![A-Za-z0-9_])", re.IGNORECASE)
                hit = bool(pattern.search(audit_text))
            else:
                hit = norm_term.lower() in answer_lower
            if hit:
                violations.append(
                    f"命中第 {item.revealed_at_ep} 集才揭晓的未来词条「{item.term}」({item.category})"
                )

        for label, pat in _LEAK_PHRASE_PATTERNS:
            m = pat.search(audit_text)
            if m:
                violations.append(f"命中{label}: 「{m.group(0)}」")

        if pack_id == "steins_gate":
            for rule_name, reveal_ep, pat_a, pat_b in _COOCCURRENCE_RULES:
                if episode - int(position_ms is not None) < reveal_ep and pat_a.search(audit_text) and pat_b.search(audit_text):
                    violations.append(f"命中第 {reveal_ep} 集才揭晓的跨实体剧透关联「{rule_name}」")

        # 通用事件级共现拦截（按句子级窗口检测，避免跨段落拼接前情提要误杀）
        cutoff = moment(episode, position_ms)
        sentences = [s.strip() for s in re.split(r"[。！？!?\n]+", audit_text) if s.strip()] or [audit_text]
        for ev in store.get_events(pack_id):
            if moment(ev.revealed_at_ep, ev.revealed_at_ms) <= cutoff or not ev.groups:
                continue
            hit_event = False
            for sent in sentences:
                sent_lower = sent.lower()
                matched_all_groups = True
                for group in ev.groups:
                    group_hit = False
                    for kw in group:
                        norm_kw = normalize_danmaku_text(kw)
                        if not norm_kw:
                            continue
                        if re.fullmatch(r"[A-Za-z0-9_]+", norm_kw):
                            if re.search(rf"(?<![A-Za-z0-9_]){re.escape(norm_kw)}(?![A-Za-z0-9_])", sent, re.IGNORECASE):
                                group_hit = True
                                break
                        elif norm_kw.lower() in sent_lower:
                            group_hit = True
                            break
                    if not group_hit:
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
