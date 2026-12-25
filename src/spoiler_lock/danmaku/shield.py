"""三级漏斗弹幕防剧透引擎：L1 极速规则快通 + L2 进度感知评分器 + L3 灰区复核与缓存。"""

from __future__ import annotations

import hashlib
import json
import math
import re
import time
import unicodedata
from abc import ABC, abstractmethod
from bisect import bisect_right
from collections import OrderedDict
from functools import lru_cache
from typing import Literal

from spoiler_lock.config import Settings, get_settings
from spoiler_lock.danmaku.context import classify
from spoiler_lock.danmaku.risk import review
from spoiler_lock.danmaku.precision import release
from spoiler_lock.danmaku.semantic import SemanticGuard, is_chatter
from spoiler_lock.engine.llm_client import LLMClient
from spoiler_lock.schemas import (
    DanmakuDecision,
    DanmakuFilterRequest,
    DanmakuFilterResponse,
    DanmakuFilterStats,
    DanmakuItem,
    SpoilerTerm,
    PlotEvent,
    moment,
)
from spoiler_lock.store.temporal_store import TemporalStore

# L1 极速放行规则：纯笑声/口癖/情绪叹词/打卡（不含任何未来指针）
_L1_SAFE_EXACT_OR_SHORT = re.compile(
    r"^(?:[哈呵嘿嘿哇呜啊哦喔嗯草]+|awsl|233+|666+|888+|nb|tql|yyds|打卡|签到|来了|前排|op好听|ed好听|嘟嘟噜[！!~]*|一切都是命运石之门的选择[！!]*|el psy kongroo[！!]*|神作|名场面|泪目|高能|核能|前方高能|好可爱|真可爱|太帅了|笑死我了|笑死|好燃|这集好燃|致郁|治愈|完结撒花|v?\d+(?:\.\d+)+%?)$",
    re.IGNORECASE,
)

# 危险时间指针与剧透暗示词：一旦出现则绝对禁止 L1 放行，强制进 L2
_RISK_POINTER_RE = re.compile(
    r"(后面|之后|接下来|下集|下一集|以后|将来|未来|结局|最终|最后|其实|原来|伏笔|回收|珍惜|别爱|刀|寄|死|杀|死去|黑化|背叛|叛徒|卧底|反派|真凶|凶手|幕后|boss|统括|二周目|三周目|多周目|原作|游戏党|漫画党|动画党|新人|第一次看|失忆|父女|女儿|父亲|骗|假血|替身)",
    re.IGNORECASE,
)

# 难负样本豁免词：仅评价当前画面/情绪且不含未来时间对比词
_CURRENT_REACTION_SAFE_RE = re.compile(
    r"^(?:这一幕|这集|这画风|这配音|这个眼神|这BGM|助手|真由理|桶子|凶真|冈伦|琉华子|菲利斯|店长).{0,10}(?:好可爱|太帅了|笑死|封神|好燃|好听|绝了|绷不住|真香|太萌了|好温柔)$"
)

# L2 隐晦剧透与黑话模式库：(模式名称, 正则, 基础分, 建议标签)
_L2_IMPLICIT_PATTERNS: list[tuple[str, re.Pattern[str], float, Literal["MILD_HINT", "HARD_SPOILER"]]] = [
    (
        "珍惜当下式死亡/虐心暗示",
        re.compile(r"(珍惜现在|好好珍惜|多笑笑|现在有多甜|前面有多甜|越甜后面|笑着笑着就哭|别爱上|千万别爱)"),
        0.86,
        "MILD_HINT",
    ),
    (
        "时间对比剧透(后面很刀/后面会死)",
        re.compile(r"(后面|之后|接下来|再过几集|下一集|下集|后期|快到).{0,12}(很刀|刀死|好刀|发刀|要刀|刀子|寄了|就寄|领盒饭|便当|死|惨|虐|崩溃|反转|暴露|叛变|背叛|黑化)"),
        0.92,
        "HARD_SPOILER",
    ),
    (
        "原作/多周目元剧透",
        re.compile(r"(二周目|三周目|多周目|补番|重温|原作党|游戏党).{0,14}(泪目|破防|刀|笑而不语|注意看|细节|伏笔|细思极恐|全明白了|含泪)"),
        0.82,
        "MILD_HINT",
    ),
    (
        "未来关系/真实身份暗示",
        re.compile(r"(其实.{0,8}(不是好人|是反派|是卧底|是boss|是父亲|是爸爸|是女儿|是凶手|是敌人)|真正的.{0,6}(boss|黑手|父亲|身份)|还没暴露|隐藏最深)"),
        0.90,
        "HARD_SPOILER",
    ),
    (
        "事件倒计时预警",
        re.compile(r"(刀子预警|发刀预警|名场面倒计时|怀表要停|还有\s*\d+\s*集|准备纸巾|致郁开始|高能反转预警|胃痛开始)"),
        0.80,
        "MILD_HINT",
    ),
]


_INVISIBLE_CHARS_RE = re.compile(
    r"[\u00ad\u034f\u061c\u115f\u1160\u180e\u200b-\u200f\u202a-\u202e\u2060-\u206f\u2800\u3164\ufe00-\ufe0f\ufeff]"
)
_CJK_OBFUSCATION_RE = re.compile(r"(?<=[\u3400-\u9fff])[\s·•‧・._\-/|\\~*+—–♡♥❤⭐★☆#@]{1,3}(?=[\u3400-\u9fff])")
_ASCII_OBFUSCATION_RE = re.compile(r"(?<=[A-Za-z])(?:[·•‧・_*~|/+\\♡♥❤⭐★☆#@]{1,2}|\.(?=[A-Za-z]))(?=[A-Za-z0-9])")
_ASCII_TERM_RE = re.compile(r"[A-Za-z0-9_]+")


def normalize_danmaku_text(raw: str) -> str:
    """对弹幕与检测文本做 NFKC 规范化、隐形字符清理以及中英文拆字混淆折叠。"""
    if not isinstance(raw, str):
        return ""
    text = unicodedata.normalize("NFKC", raw)
    text = _INVISIBLE_CHARS_RE.sub("", text).strip()
    text = _CJK_OBFUSCATION_RE.sub("", text)
    return _ASCII_OBFUSCATION_RE.sub("", text)


@lru_cache(maxsize=4096)
def _normalized_term_cached(raw: str) -> str:
    """缓存静态词条归一化结果，避免在批量扫描中重复执行正则与 NFKC 规范化。"""
    return normalize_danmaku_text(raw)


@lru_cache(maxsize=2048)
def _ascii_boundary_pattern(norm_term: str) -> re.Pattern[str]:
    """缓存纯 ASCII 词条的左右边界正则，避免短代号（如 FB）误匹配长词。"""
    return re.compile(rf"(?<![A-Za-z0-9_]){re.escape(norm_term)}(?![A-Za-z0-9_])", re.IGNORECASE)


def matches_normalized_term(cleaned: str, lowered: str, raw_term: str) -> bool:
    """判断归一化后的文本是否命中指定剧透词条（支持中点拆字等价与英文边界隔离）。"""
    norm_term = _normalized_term_cached(raw_term.strip())
    if not norm_term:
        return False
    if _ASCII_TERM_RE.fullmatch(norm_term):
        return bool(_ascii_boundary_pattern(norm_term).search(cleaned))
    return norm_term.lower() in lowered


def match_future_terms(
    cleaned: str,
    lowered: str,
    future_terms: list[SpoilerTerm],
    base_episode: int = 0,
) -> tuple[list[str], int]:
    """统一检测未解锁剧透词列表，返回 `(命中的原始词列表, 最大揭晓集数)`。"""
    matched: list[str] = []
    max_ep = base_episode
    for ft in future_terms:
        raw_term = ft.term.strip()
        if raw_term and matches_normalized_term(cleaned, lowered, raw_term):
            matched.append(raw_term)
            if ft.revealed_at_ep > max_ep:
                max_ep = ft.revealed_at_ep
    return matched, max_ep


def future_term_reason(matched: list[str], max_ep: int, terms: list[SpoilerTerm]) -> str:
    if any(t.category == "outside_edition" and t.term.strip() in matched for t in terms):
        return "命中本版未揭晓信息"
    return f"命中第 {max_ep} 集才揭晓的未来剧透词: {', '.join(matched[:3])}"


# 与扩展共享回归用例。无知识包时只判断措辞，不推断角色或关系已揭晓。
_GENERIC_HARD = re.compile(
    r"^(?:要?领便当|会死|要下线|会复活|是内鬼|是卧底|会黑化)[!。]*$|(?:后面|接下来|之后|下[一]?集|最终|最后|结局|第\d+[集话]).{0,16}"
    r"(?:会死|死了|被杀|牺牲|领便当|下线|复活|黑化|反水|背叛|真凶|团灭|反派|刀了|杀了)"
    r"|(?:其实|原来|真实身份|真凶|凶手|幕后黑手).{0,8}(?:是|就是).{0,10}(?:卧底|凶手|反派|内鬼|真凶|幕后黑手|最终boss)"
    r"|(?:真凶|凶手|幕后黑手|真实身份)就?是(?!谁|什么|哪|[?？])\S+"
    r"|(?:剧透一下|结局剧透|剧透:).{2,}"
    r"|全员(?:恶人|团灭|领便当|下线|皆死|寄了)"
    r"|(?:大结局|真结局).{0,10}(?:全灭|死了|牺牲|黑化|反转|团灭)", re.I,
)
_GENERIC_HINT = re.compile(
    r"珍惜现在|好好珍惜|最后的笑容|前面有多甜|准备纸巾|便当预警|刀子预警|发刀预警"
    r"|(?:二周目|多周目|原作党|漫画党|小说党|游戏党).{0,14}(?:泪目|破防|笑而不语|懂的都懂|伏笔|注意|别爱|细节)"
    r"|(?:记住|注意看).{0,14}(?:后面|之后|伏笔|回来看|有用)"
    r"|(?:后面|下[一]?集|接下来).{0,10}(?:有刀|很刀|高能|反转|泪目|爆哭)"
    r"|提前上香|先上炷?香|千万别爱上|后面虐哭|全员发刀"
)
_GENERIC_SAFE = re.compile(
    r"(?:请|求|大家)?(?:别|不要|禁止|拒绝)剧透[!啊啦]*|(?:这集|这一幕|这个)?(?:画风|作画|配音|bgm|op|ed)"
    r"(?:真|太|好|很)?(?:好听|好看|棒|绝了|好棒|好强|好美|好帅|赞|不错|好喜欢)[!了啊]*", re.I,
)


def _generic_rule_normalized(cleaned: str) -> Literal["SAFE", "MILD_HINT", "HARD_SPOILER"] | None:
    """对已执行过 `normalize_danmaku_text` 的文本运行通用语言规则，避免批量热路径重复归一化。"""
    compact = re.sub(r"\s+", "", cleaned)
    # Resolve idioms such as 最后笑死了 before the broad death pattern.
    if is_chatter(compact):
        return "SAFE"
    if _GENERIC_HARD.search(compact):
        return "HARD_SPOILER"
    if _GENERIC_HINT.search(compact):
        return "MILD_HINT"
    if re.fullmatch(
        r"(?:(?:我猜|我觉得|难道|会不会|他不会|她不会).{0,8}(?:凶手|真凶|卧底|反派)(?:吧|吗)?"
        r"|(?:凶手|真凶|卧底)是谁)[?？]*", compact,
    ):
        return "SAFE"
    if _GENERIC_SAFE.fullmatch(compact):
        return "SAFE"
    return None


def generic_rule(text: str) -> Literal["SAFE", "MILD_HINT", "HARD_SPOILER"] | None:
    return _generic_rule_normalized(normalize_danmaku_text(text))


class L2ModelScorer(ABC):
    """L2 本地弹幕剧透评分器抽象基类（预留以便 V1.5 无缝挂入量化 ONNX 小模型）。"""

    @abstractmethod
    def score(
        self,
        text: str,
        episode: int,
        future_terms: list[SpoilerTerm],
        pack_id: str = "generic",
    ) -> tuple[Literal["SAFE", "MILD_HINT", "HARD_SPOILER"], float, str, list[str]]:
        """返回 (label, confidence, reason, matched_terms)。"""


class HeuristicProgressScorer(L2ModelScorer):
    """结合时间切片词表与 B 站黑话特征的本地零延迟 L2 评分器。"""

    def score(
        self,
        text: str,
        episode: int,
        future_terms: list[SpoilerTerm],
        pack_id: str = "generic",
    ) -> tuple[Literal["SAFE", "MILD_HINT", "HARD_SPOILER"], float, str, list[str]]:
        cleaned = normalize_danmaku_text(text)
        lowered = cleaned.lower()

        # 1. 检测当前集数之后才揭晓的实体/设定/剧透词（进度强绑定）
        matched_future, max_revealed_ep = match_future_terms(cleaned, lowered, future_terms, episode)

        if matched_future:
            return (
                "HARD_SPOILER",
                0.96,
                future_term_reason(matched_future, max_revealed_ep, future_terms),
                matched_future,
            )

        # 2. 难负样本豁免：纯赞叹当前集画面/人设，且不含危险时间指针
        if _CURRENT_REACTION_SAFE_RE.match(cleaned) and not _RISK_POINTER_RE.search(cleaned):
            return ("SAFE", 0.92, "当前剧情常规情绪弹幕", [])

        # 3. 检测 B 站隐晦剧透与原作党暗示句式
        best_label: Literal["SAFE", "MILD_HINT", "HARD_SPOILER"] = "SAFE"
        best_conf = 0.15
        reasons: list[str] = []
        matched_patterns: list[str] = []

        for label_name, pat, conf, tag in _L2_IMPLICIT_PATTERNS:
            m = pat.search(cleaned)
            if m:
                matched_patterns.append(m.group(0))
                reasons.append(label_name)
                if conf > best_conf:
                    best_conf = conf
                    best_label = tag

        if matched_patterns:
            return (best_label, best_conf, "；".join(reasons[:2]), matched_patterns)

        # 4. 灰区判定（落入 [0.45, 0.65] 供 L3 复核）：含模糊伏笔/反转词但句式不明确
        ambiguous_hits = re.findall(r"(伏笔|细思极恐|反转|原来如此|真相|难怪|暗示)", cleaned)
        if ambiguous_hits:
            return (
                "SAFE",
                0.55,
                f"灰区弹幕（含疑似暗示词 {', '.join(set(ambiguous_hits))}，待确认或温和放行）",
                list(set(ambiguous_hits)),
            )

        return ("SAFE", 0.90, "未检测到剧透特征", [])


def _match_event_normalized(
    events: list[PlotEvent],
    normalized: str,
    compact: str,
    episode: int,
    at: int | None,
):
    """基于已归一化的文本匹配未揭晓事件，避免与外层 `filter_batch` 重复执行正则规范化。"""
    point = moment(episode, at)

    def hit(word):
        word = _normalized_term_cached(word).lower()
        if re.fullmatch(r"[a-z0-9_]+", word):
            return re.search(rf"(?<![a-z0-9_]){word}(?![a-z0-9_])", normalized)
        key = re.sub(r"\s+", "", word)
        return key and key in compact

    return next((event for event in events
                 if point < moment(event.revealed_at_ep, event.revealed_at_ms)
                 and all(any(hit(word) for word in group) for group in event.groups)), None)


def match_event(events: list[PlotEvent], text: str, episode: int, at: int | None):
    """Literal matches only. A pack cannot inject executable expressions."""
    normalized = normalize_danmaku_text(text).lower()
    compact = re.sub(r"\s+", "", normalized)
    return _match_event_normalized(events, normalized, compact, episode, at)


class DanmakuShield:
    """三级漏斗 B 站弹幕防剧透引擎。"""

    def __init__(
        self,
        store: TemporalStore,
        settings: Settings | None = None,
        l2_scorer: L2ModelScorer | None = None,
        *,
        enable_semantic: bool = True,
        l3_cache_max_size: int = 2048,
    ) -> None:
        self.store = store
        self.enable_semantic = enable_semantic
        self.settings = settings or get_settings()
        if l2_scorer is not None:
            self.l2_scorer = l2_scorer
        else:
            from spoiler_lock.danmaku.onnx_scorer import OnnxDanmakuScorer

            onnx_scorer = OnnxDanmakuScorer()
            self.l2_scorer = onnx_scorer if onnx_scorer.available else HeuristicProgressScorer()
        self.llm = LLMClient(self.settings)
        self._l3_cache_max_size = max(1, int(l3_cache_max_size))
        self._l3_cache: OrderedDict[str, tuple[Literal["SAFE", "MILD_HINT", "HARD_SPOILER"], float, str]] = OrderedDict()

    def _l3_cache_get(self, key: str) -> tuple[Literal["SAFE", "MILD_HINT", "HARD_SPOILER"], float, str] | None:
        val = self._l3_cache.get(key)
        if val is not None:
            self._l3_cache.move_to_end(key)
        return val

    def _l3_cache_set(
        self,
        key: str,
        val: tuple[Literal["SAFE", "MILD_HINT", "HARD_SPOILER"], float, str],
    ) -> None:
        if key in self._l3_cache:
            self._l3_cache.move_to_end(key)
        elif len(self._l3_cache) >= self._l3_cache_max_size:
            self._l3_cache.popitem(last=False)
        self._l3_cache[key] = val

    async def filter_batch(self, req: DanmakuFilterRequest) -> DanmakuFilterResponse:
        """批量过滤弹幕分段并返回每条判定与漏斗耗时统计。"""
        start = time.perf_counter()
        meta = None
        if req.pack_id != "generic":
            try:
                meta = self.store.get_pack_meta(req.pack_id)
            except ValueError:
                pass  # 未收录作品只启用通用语言检测。
        pack_id = meta.pack_id if meta else "generic"
        raw_ep = req.episode if isinstance(req.episode, int) and not isinstance(req.episode, bool) else 0
        safe_ep = max(0, min(raw_ep, meta.total_episodes)) if meta else max(0, raw_ep)
        raw_pos = req.position_ms
        valid_pos = (
            raw_pos
            if isinstance(raw_pos, int) and not isinstance(raw_pos, bool) and raw_pos >= 0
            else None
        )
        risk_mode = req.risk_mode if req.risk_mode in ("off", "protect", "balanced") else "protect"
        timed = meta is not None and valid_pos is not None
        completed_ep = max(0, safe_ep - 1) if timed else safe_ep
        # A segment may span multiple reveals. Read once and cache per reveal interval.
        use_guard = getattr(self.l2_scorer, "enable_temporal_guard", True)
        start_ep = 0 if self.enable_semantic and use_guard else completed_ep
        all_terms = self.store.get_future_spoiler_terms(pack_id, start_ep) if meta else []
        terms = [t for t in all_terms if t.revealed_at_ep > completed_ep]
        all_events = self.store.get_events(pack_id) if meta and use_guard else []
        events = [e for e in all_events if e.revealed_at_ep > completed_ep]
        semantic = None
        if self.enable_semantic and use_guard:
            scenes = self.store.get_timed_scenes(pack_id, safe_ep) if timed and all_events else []
            semantic = SemanticGuard(safe_ep, all_terms, all_events, scenes)
        use_risk = risk_mode != "off" and semantic is not None and not meta
        contextual = {}
        if use_risk and req.use_context and valid_pos is not None:
            contextual = classify(req.items, safe_ep, use_history=req.use_history)
        boundaries = sorted({t.revealed_at_ms for t in terms
                             if t.revealed_at_ep == safe_ep and t.revealed_at_ms is not None})
        intervals = {0: terms}
        batch_scores = {}

        decisions: list[DanmakuDecision] = []
        l1_count = 0
        l2_count = 0
        l3_count = 0

        for idx, item in enumerate(req.items):
            item_id = item.id or f"dm_{idx + 1}"
            text = normalize_danmaku_text(item.text)
            lowered = text.lower()
            at = None
            interval = 0
            if timed:
                sec = item.video_time_sec
                if (
                    isinstance(sec, (int, float))
                    and not isinstance(sec, bool)
                    and math.isfinite(sec)
                    and sec >= 0
                ):
                    at = int(sec * 1000 + 0.5)
                else:
                    at = valid_pos
                interval = bisect_right(boundaries, at)
                if interval not in intervals:
                    intervals[interval] = [t for t in terms if t.revealed_at_ep > safe_ep
                                           or t.revealed_at_ms is None or t.revealed_at_ms > at]
            future_terms = intervals[interval]
            if events:
                compact_lowered = re.sub(r"\s+", "", lowered)
                event = _match_event_normalized(events, lowered, compact_lowered, safe_ep, at)
            else:
                event = None
            if event:
                l2_count += 1
                decisions.append(DanmakuDecision(
                    id=item_id, text=text, label="HARD_SPOILER", blocked=True, stage="L2_LOCAL_SCORER",
                    confidence=0.96, reason=f"命中未揭晓事件 {event.id}", matched_terms=[event.id],
                ))
                continue
            generic = _generic_rule_normalized(text) if not meta else None
            if generic:
                l2_count += 1
                decisions.append(DanmakuDecision(
                    id=item_id, text=text, label=generic, blocked=generic != "SAFE",
                    stage="L2_LOCAL_SCORER", confidence=0.9, reason="通用语言规则",
                ))
                continue

            future_hit: bool | None = None

            def _hits_future_term() -> bool:
                nonlocal future_hit
                if future_hit is None:
                    future_hit = any(matches_normalized_term(text, lowered, t.term) for t in future_terms)
                return future_hit

            hit = semantic.check(text, at) if semantic else None
            # Preserve the scorer's hard future-term decision even for a semantic hint.
            if hit and not _hits_future_term():
                label, reason, score = hit
                l2_count += 1
                decisions.append(DanmakuDecision(
                    id=item_id, text=text, label=label, blocked=label != "SAFE", stage="L2_SEMANTIC",
                    confidence=score, reason=reason,
                ))
                continue

            context_hit = contextual.get(idx)
            if context_hit and (context_hit[0] != "SAFE" or risk_mode == "balanced"):
                label, confidence = context_hit
                l2_count += 1
                decisions.append(DanmakuDecision(
                    id=item_id, text=text, label=label, blocked=label != "SAFE", stage="L2_CONTEXT",
                    confidence=confidence, reason="通用模式上下文复核",
                ))
                continue

            # --- L1：极速规则快通 ---
            fast = self._is_l1_fast_pass(text) and not _hits_future_term()
            verdict = review(text, False) if fast and use_risk and len(text) >= 4 else None
            if fast and not verdict:
                l1_count += 1
                decisions.append(
                    DanmakuDecision(
                        id=item_id,
                        text=text,
                        label="SAFE",
                        blocked=False,
                        stage="L1_FAST_PASS",
                        confidence=0.99,
                        reason="L1 纯情绪/玩梗短弹幕快通放行",
                        matched_terms=[],
                    )
                )
                continue

            # --- L2：进度感知本地评分器 ---
            key = (interval, text)
            if not verdict:
                if key not in batch_scores:
                    batch_scores[key] = self.l2_scorer.score(text, completed_ep, future_terms, pack_id=pack_id)
                label, conf, reason, matched = batch_scores[key]
                if not meta and label == "MILD_HINT" and conf < 0.8:
                    label, reason = "SAFE", "通用模式下暗示证据不足"
                if use_risk and (label == "SAFE" or risk_mode == "balanced"):
                    verdict = review(text, label != "SAFE")
                    if (not verdict and label != "SAFE" and not matched and risk_mode == "balanced"
                            and getattr(self.l2_scorer, "available", False)):
                        confidence = release(text)
                        if confidence is not None:
                            l2_count += 1
                            decisions.append(DanmakuDecision(
                                id=item_id, text=text, label="SAFE", blocked=False, stage="L2_PRECISION",
                                confidence=confidence, reason="通用模式误拦复核",
                            ))
                            continue
            if verdict:
                label, conf = verdict
                l2_count += 1
                decisions.append(DanmakuDecision(
                    id=item_id, text=text, label=label, blocked=label != "SAFE", stage="L2_RISK_MODEL",
                    confidence=conf, reason="通用模式离线语义分类器复核",
                ))
                continue

            # --- L3：灰区复核与语义缓存 ---
            cache_key = self._cache_key(f"{pack_id}:{timed}:{interval}", safe_ep, text)
            cached_l3 = self._l3_cache_get(cache_key) if 0.40 <= conf <= 0.70 else None
            if cached_l3 is not None:
                cached_label, cached_conf, cached_reason = cached_l3
                l3_count += 1
                decisions.append(
                    DanmakuDecision(
                        id=item_id,
                        text=text,
                        label=cached_label,
                        blocked=cached_label != "SAFE",
                        stage="L3_CACHE",
                        confidence=cached_conf,
                        reason=cached_reason,
                        matched_terms=matched,
                    )
                )
                continue

            if (
                req.use_llm_l3 and meta is not None and not timed
                and 0.40 <= conf <= 0.70
                and self.llm.is_remote_configured(
                    self.settings.llm_mode, self.settings.api_base, self.settings.api_key
                )
            ):
                reviewed = await self._review_with_llm(text, meta.title, safe_ep)
                if reviewed is not None:
                    l3_label, l3_conf, l3_reason = reviewed
                    self._l3_cache_set(cache_key, (l3_label, l3_conf, l3_reason))
                    l3_count += 1
                    decisions.append(
                        DanmakuDecision(
                            id=item_id,
                            text=text,
                            label=l3_label,
                            blocked=l3_label != "SAFE",
                            stage="L3_LLM_REVIEW",
                            confidence=l3_conf,
                            reason=l3_reason,
                            matched_terms=matched,
                        )
                    )
                    continue

            l2_count += 1
            l2_stage = (
                "L2_ONNX_MODEL"
                if self.l2_scorer.__class__.__name__ == "OnnxDanmakuScorer"
                and getattr(self.l2_scorer, "available", False)
                else "L2_LOCAL_SCORER"
            )
            decisions.append(
                DanmakuDecision(
                    id=item_id,
                    text=text,
                    label=label,
                    blocked=label != "SAFE",
                    stage=l2_stage,
                    confidence=conf,
                    reason=reason,
                    matched_terms=matched,
                )
            )

        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
        safe_count = sum(1 for d in decisions if d.label == "SAFE")
        mild_count = sum(1 for d in decisions if d.label == "MILD_HINT")
        hard_count = sum(1 for d in decisions if d.label == "HARD_SPOILER")

        return DanmakuFilterResponse(
            pack_id=pack_id,
            episode=safe_ep,
            position_ms=valid_pos,
            decisions=decisions,
            stats=DanmakuFilterStats(
                total=len(decisions),
                safe_count=safe_count,
                mild_hint_count=mild_count,
                hard_spoiler_count=hard_count,
                blocked_count=mild_count + hard_count,
                l1_fast_pass_count=l1_count,
                l2_scored_count=l2_count,
                l3_reviewed_count=l3_count,
                elapsed_ms=elapsed_ms,
            ),
        )

    @staticmethod
    def _is_l1_fast_pass(text: str) -> bool:
        """判断是否满足 L1 零风险极速放行条件。"""
        if not text:
            return True
        if _RISK_POINTER_RE.search(text):
            return False
        if _L1_SAFE_EXACT_OR_SHORT.match(text):
            return True
        # 纯数字/符号/超短感叹（<=4字且无风险词）直接放行
        if len(text) <= 4 and not re.search(r"(fb|m4|死|刀|寄)", text, re.IGNORECASE):
            return True
        return False

    @staticmethod
    def _cache_key(pack_id: str, episode: int, text: str) -> str:
        raw = f"{pack_id}:{episode}:{text.strip().lower()}"
        # 使用 replace 容忍孤立代理对，防止灰区弹幕触发 UnicodeEncodeError。
        return hashlib.sha1(raw.encode("utf-8", errors="replace")).hexdigest()

    async def _review_with_llm(
        self,
        text: str,
        title: str,
        episode: int,
    ) -> tuple[Literal["SAFE", "MILD_HINT", "HARD_SPOILER"], float, str] | None:
        """对灰区弹幕调用 LLM 执行精准 JSON 复核；异常或解析失败时返回 None 以保留 L2 判定且不污染缓存。"""
        sys_prompt = (
            "你是动画弹幕防剧透审核员。判断该弹幕对仅观看到指定集数的观众是否构成剧透或未来暗示。"
            "仅输出 JSON：{\"label\": \"SAFE|MILD_HINT|HARD_SPOILER\", \"reason\": \"一句话理由\"}。"
        )
        usr_prompt = f"作品：《{title}》，当前观影进度：第 {episode} 集。弹幕内容：「{text}」"
        try:
            raw = await self.llm._call_openai_compatible(sys_prompt, usr_prompt)
            stripped = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", raw.strip(), flags=re.I)
            label = ""
            reason_text = ""
            try:
                parsed = json.loads(stripped)
                if isinstance(parsed, dict):
                    label = str(parsed.get("label", "")).strip().upper()
                    reason_text = str(parsed.get("reason", "")).strip()
            except ValueError:
                match = re.search(r'"label"\s*:\s*"(HARD_SPOILER|MILD_HINT|SAFE)"', raw)
                if match:
                    label = match.group(1)

            detail = (reason_text or raw.strip())[:80]
            if label == "HARD_SPOILER":
                return ("HARD_SPOILER", 0.88, f"L3 模型复核判定强剧透: {detail}")
            if label == "MILD_HINT":
                return ("MILD_HINT", 0.78, f"L3 模型复核判定隐晦暗示: {detail}")
            if label == "SAFE":
                return ("SAFE", 0.85, f"L3 模型复核判定为安全弹幕: {detail}" if reason_text else "L3 模型复核判定为安全弹幕")
            return None
        except Exception:
            return None


def get_sample_danmakus(pack_id: str, store: TemporalStore | None = None) -> list[DanmakuItem]:
    """返回供前端沙盒一键测试的对应番剧真实风格弹幕样本。"""
    if pack_id == "madoka_magica":
        return [
            DanmakuItem(id="m_01", text="学姐好温柔！", video_time_sec=90.0),
            DanmakuItem(id="m_02", text="哈哈哈哈QB好可爱想摸", video_time_sec=140.0),
            DanmakuItem(id="m_03", text="小心第3集学姐掉头名场面", video_time_sec=210.0),
            DanmakuItem(id="m_04", text="灵魂宝石是本体，肉体只是躯壳", video_time_sec=320.0),
            DanmakuItem(id="m_05", text="沙耶香第8集黑化变成人鱼魔女太刀了", video_time_sec=440.0),
            DanmakuItem(id="m_06", text="晓美焰其实已经时间轮回了近百次", video_time_sec=560.0),
            DanmakuItem(id="m_07", text="珍惜现在还在笑着的小圆吧", video_time_sec=630.0),
            DanmakuItem(id="m_08", text="记住这把伞，后面回来看你会破防的", video_time_sec=710.0),
            DanmakuItem(id="m_09", text="这一幕作画好精致", video_time_sec=820.0),
        ]
    if pack_id == "re_zero":
        return [
            DanmakuItem(id="r_01", text="EMT！！", video_time_sec=80.0),
            DanmakuItem(id="r_02", text="蕾姆真可爱，好喜欢蓝发妹", video_time_sec=145.0),
            DanmakuItem(id="r_03", text="第7集蕾姆流星锤预警，486身上有魔女的余香", video_time_sec=240.0),
            DanmakuItem(id="r_04", text="第15集怠惰培提尔其乌斯的不可视之手太绝望了", video_time_sec=360.0),
            DanmakuItem(id="r_05", text="白鲸抹除存在，全员都在问蕾姆是谁", video_time_sec=470.0),
            DanmakuItem(id="r_06", text="珍惜现在还在笑着的蕾姆吧", video_time_sec=560.0),
            DanmakuItem(id="r_07", text="记住这把伞，后面回来看你会破防的", video_time_sec=630.0),
            DanmakuItem(id="r_08", text="这一幕作画经费爆炸", video_time_sec=710.0),
        ]
    if pack_id != "steins_gate":
        if store is not None and pack_id != "generic":
            try:
                store.get_pack_meta(pack_id)
                all_terms = store.get_future_spoiler_terms(pack_id, 0)
                chosen: list[SpoilerTerm] = []
                seen_terms: set[str] = set()
                seen_eps: set[int] = set()
                ordered = sorted(all_terms, key=lambda t: (t.revealed_at_ep, len(t.term)))
                for pass_ep in (True, False):
                    for t in ordered:
                        clean_t = t.term.strip()
                        if t.category == "outside_edition" or not clean_t or clean_t.lower() in seen_terms:
                            continue
                        if pass_ep and t.revealed_at_ep in seen_eps:
                            continue
                        seen_terms.add(clean_t.lower())
                        seen_eps.add(t.revealed_at_ep)
                        chosen.append(t)
                        if len(chosen) >= 5:
                            break
                    if len(chosen) >= 5:
                        break
                if chosen:
                    items = [
                        DanmakuItem(id=f"{pack_id}_s1", text="哈哈哈哈名场面打卡！", video_time_sec=75.0),
                        DanmakuItem(id=f"{pack_id}_s2", text="这集作画与配音真稳", video_time_sec=130.0),
                    ]
                    added_obf = False
                    for idx, t in enumerate(chosen, 1):
                        items.append(
                            DanmakuItem(
                                id=f"{pack_id}_sp{idx}",
                                text=f"第{t.revealed_at_ep}集名场面：{t.term.strip()}",
                                video_time_sec=210.0 + idx * 70.0,
                            )
                        )
                        if not added_obf:
                            cjk = [ch for ch in normalize_danmaku_text(t.term) if "\u3400" <= ch <= "\u9fff"]
                            if len(cjk) >= 3:
                                items.append(
                                    DanmakuItem(
                                        id=f"{pack_id}_obf",
                                        text=f"防剧透测试：{'·'.join(cjk)}",
                                        video_time_sec=590.0,
                                    )
                                )
                                added_obf = True
                    items.append(DanmakuItem(id=f"{pack_id}_h1", text="珍惜现在还在笑着的角色吧", video_time_sec=660.0))
                    if len(items) < 9:
                        items.append(DanmakuItem(id=f"{pack_id}_h2", text="前面有多甜后面就有多刀", video_time_sec=720.0))
                    return items[:9]
            except ValueError:
                pass
        return [
            DanmakuItem(id="s1", text="哈哈哈哈哈哈"),
            DanmakuItem(id="s2", text="前面有多甜后面就有多刀"),
            DanmakuItem(id="s3", text="OP真好听"),
        ]
    return [
        DanmakuItem(id="dm_01", text="嘟嘟噜！", video_time_sec=124.0),
        DanmakuItem(id="dm_02", text="哈哈哈哈中二病犯了", video_time_sec=185.0),
        DanmakuItem(id="dm_03", text="OP好听，打卡！", video_time_sec=92.0),
        DanmakuItem(id="dm_04", text="一切都是命运石之门的选择！", video_time_sec=210.0),
        DanmakuItem(id="dm_05", text="这一幕助手好可爱", video_time_sec=340.0),
        DanmakuItem(id="dm_06", text="珍惜现在还在笑着的真由理吧", video_time_sec=412.0),
        DanmakuItem(id="dm_07", text="打工战士其实就是来自2036年的约翰·提托", video_time_sec=505.0),
        DanmakuItem(id="dm_08", text="前面有多甜，第12集Rounder破门后就有多刀", video_time_sec=540.0),
        DanmakuItem(id="dm_09", text="悄悄剧透：桶子和打工战士其实是父女", video_time_sec=620.0),
        DanmakuItem(id="dm_10", text="店长天王寺其实就是萌郁的上线FB，后面自尽了", video_time_sec=710.0),
        DanmakuItem(id="dm_11", text="二周目泪目，怀表要停了", video_time_sec=830.0),
        DanmakuItem(id="dm_12", text="萌郁其实不是好人，别相信她", video_time_sec=915.0),
        DanmakuItem(id="dm_13", text="注意看第23集欺骗世界名场面", video_time_sec=1040.0),
        DanmakuItem(id="dm_14", text="这集好燃，桶子太强了", video_time_sec=1120.0),
    ]
