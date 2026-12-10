"""离线字幕/剧情文本自动构建器：将本地分集 .srt / .ass / .txt 转为标准 SpoilerPack。"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import httpx

from spoiler_lock.config import Settings, get_settings
from spoiler_lock.schemas import (
    AliasEntry,
    Entity,
    EntityProfile,
    EpisodeFact,
    SpoilerPack,
    SpoilerTerm,
    TemporalEdge,
)

_EP_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"S\d+E(\d{1,3})", re.IGNORECASE),
    re.compile(r"(?:EP|E)[_\-\s]?(\d{1,3})", re.IGNORECASE),
    re.compile(r"第\s*(\d{1,3})\s*[集话回]"),
    re.compile(r"\[(\d{1,3})\]"),
    re.compile(r"(?:^|[\s_\-])(\d{1,3})(?:$|[\s_\-.])"),
]

_SRT_INDEX_RE = re.compile(r"^\d+\s*$")
_SRT_TIME_RE = re.compile(r"^\d{2}:\d{2}:\d{2}[,.]\d{3}\s*-->\s*\d{2}:\d{2}:\d{2}[,.]\d{3}")
_ASS_TAG_RE = re.compile(r"\{[^}]*\}")
_CJK_NAME_STOPWORDS = {
    "什么", "为什么", "怎么", "这个", "那个", "这样", "那样", "大家", "我们", "你们",
    "他们", "她们", "自己", "现在", "已经", "如果", "但是", "因为", "所以", "可以",
    "没有", "不是", "真的", "只是", "还是", "时候", "东西", "地方", "问题", "事情",
}


def parse_episode_number(filename: str) -> int | None:
    """从文件名中自动识别集数（支持 EP01 / S01E02 / 第12集 / [05] 等格式）。"""
    stem = Path(filename).stem
    for pat in _EP_PATTERNS:
        m = pat.search(stem)
        if m:
            ep = int(m.group(1))
            if 1 <= ep <= 999:
                return ep
    return None


def parse_srt(content: str) -> list[str]:
    """解析 SRT 字幕并清理序号与时间轴，返回干净对白行列表。"""
    lines: list[str] = []
    for raw in content.splitlines():
        line = raw.strip()
        if not line or _SRT_INDEX_RE.match(line) or _SRT_TIME_RE.match(line):
            continue
        cleaned = re.sub(r"<[^>]+>", "", line).strip()
        if cleaned:
            lines.append(cleaned)
    return lines


def parse_ass(content: str) -> list[str]:
    """解析 ASS/SSA 字幕 [Events] 中的 Dialogue 行并剥离特效标签。"""
    lines: list[str] = []
    for raw in content.splitlines():
        if not raw.startswith("Dialogue:"):
            continue
        parts = raw.split(",", 9)
        if len(parts) < 10:
            continue
        text = parts[9]
        text = _ASS_TAG_RE.sub("", text)
        text = text.replace("\\N", " ").replace("\\n", " ").replace("\\h", " ")
        cleaned = re.sub(r"\s+", " ", text).strip()
        if cleaned:
            lines.append(cleaned)
    return lines


def parse_txt(content: str) -> list[str]:
    """解析纯文本分集剧情或整理笔记。"""
    return [line.strip() for line in content.splitlines() if line.strip()]


@dataclass
class PackAuditReport:
    """两阶段 Agentic 构建器的第二阶段防剧透自检审计结果。"""

    checked_facts: int = 0
    checked_profiles: int = 0
    sanitized_count: int = 0
    findings: list[str] = field(default_factory=list)


class AntiSpoilerPackAuditor:
    """第二阶段防剧透自检器：扫描 EP_k 摘要中是否误混入未来集数词条或未登场实体并自动清洗。"""

    def audit_and_clean(self, pack: SpoilerPack) -> tuple[SpoilerPack, PackAuditReport]:
        report = PackAuditReport()
        # 收集每个词条的首次揭晓集数
        future_rules: list[tuple[str, int]] = []
        for ent in pack.entities:
            if ent.revealed_at_ep > 1:
                future_rules.append((ent.name, ent.revealed_at_ep))
            for al in ent.aliases:
                if al.revealed_at_ep > 1:
                    future_rules.append((al.alias, al.revealed_at_ep))
        for term in pack.spoiler_lexicon:
            if term.revealed_at_ep > 1:
                future_rules.append((term.term, term.revealed_at_ep))

        # 去重按长词优先
        dedup: dict[str, int] = {}
        for term, ep in future_rules:
            if term not in dedup or ep < dedup[term]:
                dedup[term] = ep
        sorted_rules = sorted(dedup.items(), key=lambda x: len(x[0]), reverse=True)

        for fact in pack.facts:
            report.checked_facts += 1
            for term, reveal_ep in sorted_rules:
                if reveal_ep > fact.revealed_at_ep and term in fact.summary:
                    fact.summary = fact.summary.replace(term, "[未揭晓实体]")
                    report.sanitized_count += 1
                    report.findings.append(
                        f"fact[{fact.id}]@EP{fact.revealed_at_ep} 误含第 {reveal_ep} 集词条「{term}」，已自动脱敏"
                    )

        for ent in pack.entities:
            for prof in ent.profiles:
                report.checked_profiles += 1
                for term, reveal_ep in sorted_rules:
                    if reveal_ep > prof.revealed_at_ep and term in prof.summary:
                        prof.summary = prof.summary.replace(term, "[未揭晓实体]")
                        report.sanitized_count += 1
                        report.findings.append(
                            f"profile[{ent.id}]@EP{prof.revealed_at_ep} 误含第 {reveal_ep} 集词条「{term}」，已自动脱敏"
                        )

        return pack, report


def load_episode_dialogues(input_dir: str | Path) -> dict[int, list[str]]:
    """扫描输入目录内全部 .srt / .ass / .txt 文件并按集数归集。"""
    folder = Path(input_dir)
    if not folder.exists() or not folder.is_dir():
        raise ValueError(f"输入目录不存在或不可读: {input_dir}")

    episodes: dict[int, list[str]] = {}
    supported = {".srt", ".ass", ".ssa", ".txt"}
    for file_path in sorted(folder.iterdir()):
        if not file_path.is_file() or file_path.suffix.lower() not in supported:
            continue
        ep = parse_episode_number(file_path.name)
        if ep is None:
            continue
        raw = file_path.read_text(encoding="utf-8", errors="ignore")
        suffix = file_path.suffix.lower()
        if suffix == ".srt":
            lines = parse_srt(raw)
        elif suffix in {".ass", ".ssa"}:
            lines = parse_ass(raw)
        else:
            lines = parse_txt(raw)
        if lines:
            episodes.setdefault(ep, []).extend(lines)

    if not episodes:
        raise ValueError(f"在目录 {input_dir} 中未解析到任何带有效集数编号的 .srt/.ass/.txt 文件")
    return dict(sorted(episodes.items()))


class PackBuilder:
    """将分集字幕或文本构建为严格带 `revealed_at_ep` 的标准 SpoilerPack。"""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

        self.last_audit_report: PackAuditReport | None = None

    def build_from_dir(
        self,
        input_dir: str | Path,
        pack_id: str,
        title: str,
        mode: Literal["heuristic", "openai"] = "heuristic",
        character_hints: list[str] | None = None,
    ) -> SpoilerPack:
        """读取目录并执行两阶段构建：阶段一抽取结构化知识 -> 阶段二防剧透自检清洗。"""
        ep_lines = load_episode_dialogues(input_dir)
        total_ep = max(ep_lines.keys())
        pack: SpoilerPack | None = None

        if mode == "openai" and self.settings.api_key.strip():
            try:
                pack = self._build_with_openai(
                    ep_lines=ep_lines,
                    pack_id=pack_id,
                    title=title,
                    total_ep=total_ep,
                    character_hints=character_hints or [],
                )
            except Exception:
                pack = None

        if pack is None:
            pack = self._build_heuristic(
                ep_lines=ep_lines,
                pack_id=pack_id,
                title=title,
                total_ep=total_ep,
                character_hints=character_hints or [],
            )

        cleaned_pack, audit_report = AntiSpoilerPackAuditor().audit_and_clean(pack)
        self.last_audit_report = audit_report
        return cleaned_pack

    def _build_heuristic(
        self,
        ep_lines: dict[int, list[str]],
        pack_id: str,
        title: str,
        total_ep: int,
        character_hints: list[str],
    ) -> SpoilerPack:
        """零成本离线启发式构建器：按集抽取代表性剧情事实与实体首次登场集数。"""
        # 1. 若用户提供角色名列表，优先使用；否则从对白高频 2~3 字专名与冒号发言人提取
        candidate_names = list(dict.fromkeys(c.strip() for c in character_hints if c.strip()))
        if not candidate_names:
            speaker_counter: Counter[str] = Counter()
            for lines in ep_lines.values():
                for line in lines:
                    m = re.match(r"^([\u4e00-\u9fffA-Za-z0-9_·]{2,8})[:：]", line)
                    if m and m.group(1) not in _CJK_NAME_STOPWORDS:
                        speaker_counter[m.group(1)] += 1
            candidate_names = [name for name, cnt in speaker_counter.most_common(10) if cnt >= 1]

        first_seen_ep: dict[str, int] = {}
        ep_mentions: dict[int, list[str]] = {}
        facts: list[EpisodeFact] = []
        spoiler_lexicon: list[SpoilerTerm] = []

        for ep, lines in ep_lines.items():
            joined = " ".join(lines)
            mentioned_ids: list[str] = []
            for idx, name in enumerate(candidate_names, start=1):
                if name in joined:
                    eid = f"char_{idx:02d}"
                    mentioned_ids.append(eid)
                    if name not in first_seen_ep:
                        first_seen_ep[name] = ep
            ep_mentions[ep] = mentioned_ids

            # 抽取每集最具信息量的前几句拼接为分集摘要事实
            informative = [ln for ln in lines if len(ln) >= 6][:4] or lines[:4]
            summary_text = "；".join(informative)[:280]
            facts.append(
                EpisodeFact(
                    id=f"f_ep{ep:02d}_01",
                    revealed_at_ep=ep,
                    entity_ids=mentioned_ids,
                    tags=[f"EP{ep:02d}", "字幕抽取"],
                    summary=f"第 {ep} 集剧情要点：{summary_text}",
                )
            )

        entities: list[Entity] = []
        for idx, name in enumerate(candidate_names, start=1):
            if name not in first_seen_ep:
                continue
            eid = f"char_{idx:02d}"
            reveal_ep = first_seen_ep[name]
            entities.append(
                Entity(
                    id=eid,
                    name=name,
                    role_type="character",
                    revealed_at_ep=reveal_ep,
                    aliases=[AliasEntry(alias=name, revealed_at_ep=reveal_ep)],
                    profiles=[
                        EntityProfile(
                            revealed_at_ep=reveal_ep,
                            summary=f"于第 {reveal_ep} 集首次在字幕对白中登场的角色「{name}」。",
                        )
                    ],
                )
            )
            if reveal_ep > 1:
                spoiler_lexicon.append(
                    SpoilerTerm(
                        term=name,
                        revealed_at_ep=reveal_ep,
                        category="future_entity",
                        entity_id=eid,
                    )
                )

        # 生成同集共现的基础人物关联边
        edges: list[TemporalEdge] = []
        seen_pairs: set[tuple[str, str]] = set()
        for ep, ids in ep_mentions.items():
            if len(ids) >= 2:
                a, b = ids[0], ids[1]
                pair = (min(a, b), max(a, b))
                if pair not in seen_pairs:
                    seen_pairs.add(pair)
                    edges.append(
                        TemporalEdge(
                            id=f"e_{pair[0]}_{pair[1]}_{ep}",
                            source=pair[0],
                            target=pair[1],
                            relation=f"第 {ep} 集同场互动",
                            valid_from_ep=ep,
                            valid_to_ep=None,
                            evidence=f"于第 {ep} 集对白共同出现",
                        )
                    )

        return SpoilerPack(
            pack_id=pack_id,
            title=title,
            aliases=[title],
            total_episodes=total_ep,
            description=f"由 SpoilerLock PackBuilder 从离线分集文本自动构建的时间切片知识包（共 {len(ep_lines)} 集）。",
            entities=entities,
            edges=edges,
            facts=facts,
            foreshadowings=[],
            spoiler_lexicon=spoiler_lexicon,
        )

    def _build_with_openai(
        self,
        ep_lines: dict[int, list[str]],
        pack_id: str,
        title: str,
        total_ep: int,
        character_hints: list[str],
    ) -> SpoilerPack:
        """调用 OpenAI 兼容大模型进行逐集结构化抽取（需配置有效的 API Key）。"""
        base = self.settings.api_base.rstrip("/")
        url = f"{base}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.settings.api_key}",
            "Content-Type": "application/json",
        }
        facts: list[EpisodeFact] = []
        for ep, lines in ep_lines.items():
            snippet = "\n".join(lines[:80])[:3500]
            prompt = (
                f"请总结作品《{title}》第 {ep} 集的客观剧情事实（仅限本集已揭晓信息，禁止剧透未来），"
                f"输出严格 JSON：{{\"summary\": \"120字以内剧情摘要\", \"tags\": [\"标签1\"]}}。\n"
                f"参考角色表：{character_hints}\n字幕片段：\n{snippet}"
            )
            payload = {
                "model": self.settings.model,
                "temperature": 0.1,
                "messages": [{"role": "user", "content": prompt}],
            }
            with httpx.Client(timeout=self.settings.request_timeout) as client:
                resp = client.post(url, headers=headers, json=payload)
                resp.raise_for_status()
                content = resp.json()["choices"][0]["message"]["content"]
            parsed = json.loads(re.search(r"\{.*\}", content, re.S).group(0))  # type: ignore[union-attr]
            facts.append(
                EpisodeFact(
                    id=f"f_ep{ep:02d}_01",
                    revealed_at_ep=ep,
                    entity_ids=[],
                    tags=parsed.get("tags", [f"EP{ep:02d}"]),
                    summary=parsed["summary"],
                )
            )

        base_pack = self._build_heuristic(ep_lines, pack_id, title, total_ep, character_hints)
        base_pack.facts = facts
        return base_pack

    @staticmethod
    def save_pack(pack: SpoilerPack, output_path: str | Path) -> Path:
        """将校验后的 SpoilerPack 写入规范化 JSON 文件。"""
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            json.dumps(pack.model_dump(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return out
