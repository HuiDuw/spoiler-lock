"""离线字幕/剧情文本自动构建器：将本地分集 .srt / .ass / .txt 转为带毫秒时间轴与字幕溯源的标准 SpoilerPack。"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Literal

import httpx

from spoiler_lock.builder.subtitles import Cue, parse_cues, scenes
from spoiler_lock.config import Settings, get_settings
from spoiler_lock.schemas import (
    AliasEntry,
    Entity,
    EntityProfile,
    EpisodeFact,
    Evidence,
    Foreshadowing,
    SpoilerPack,
    SpoilerTerm,
    TemporalEdge,
    moment,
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
    """解析 SRT 字幕并清理序号与时间轴，返回干净对白行列表（兼容旧调用）。"""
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
    """解析 ASS/SSA 字幕 [Events] 中的 Dialogue 行并剥离特效标签（兼容旧调用）。"""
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
    """两阶段 Agentic 构建器的第二阶段防剧透自检审计结果（支持集+毫秒级前向检查）。"""

    checked_facts: int = 0
    checked_profiles: int = 0
    sanitized_count: int = 0
    findings: list[str] = field(default_factory=list)


class AntiSpoilerPackAuditor:
    """第二阶段防剧透自检器：使用 (ep, ms) 元组扫描摘要中是否误混入后续时刻词条并自动清洗。"""

    def audit_and_clean(self, pack: SpoilerPack) -> tuple[SpoilerPack, PackAuditReport]:
        report = PackAuditReport()
        # 收集每个词条首次揭晓的最早时刻 (ep, ms)
        earliest: dict[str, tuple[int, int | None]] = {}

        def _reg(term: str, ep: int, ms: int | None) -> None:
            cleaned = term.strip()
            if not cleaned:
                return
            if cleaned not in earliest or moment(ep, ms) < moment(*earliest[cleaned]):
                earliest[cleaned] = (ep, ms)

        for ent in pack.entities:
            if moment(ent.revealed_at_ep, ent.revealed_at_ms) > moment(1, 0):
                _reg(ent.name, ent.revealed_at_ep, ent.revealed_at_ms)
            for al in ent.aliases:
                if moment(al.revealed_at_ep, al.revealed_at_ms) > moment(1, 0):
                    _reg(al.alias, al.revealed_at_ep, al.revealed_at_ms)
        for term in pack.spoiler_lexicon:
            if moment(term.revealed_at_ep, term.revealed_at_ms) > moment(1, 0):
                _reg(term.term, term.revealed_at_ep, term.revealed_at_ms)

        sorted_rules = sorted(earliest.items(), key=lambda x: len(x[0]), reverse=True)

        for fact in pack.facts:
            report.checked_facts += 1
            fact_moment = moment(fact.revealed_at_ep, fact.revealed_at_ms)
            for term, (rev_ep, rev_ms) in sorted_rules:
                if moment(rev_ep, rev_ms) > fact_moment and term in fact.summary:
                    fact.summary = fact.summary.replace(term, "[未揭晓实体]")
                    report.sanitized_count += 1
                    pos_str = f"@{rev_ms}ms" if rev_ms is not None else ""
                    report.findings.append(
                        f"fact[{fact.id}]@EP{fact.revealed_at_ep} 误含第 {rev_ep} 集{pos_str}词条「{term}」，已自动脱敏"
                    )

        for ent in pack.entities:
            for prof in ent.profiles:
                report.checked_profiles += 1
                prof_moment = moment(prof.revealed_at_ep, prof.revealed_at_ms)
                for term, (rev_ep, rev_ms) in sorted_rules:
                    if moment(rev_ep, rev_ms) > prof_moment and term in prof.summary:
                        prof.summary = prof.summary.replace(term, "[未揭晓实体]")
                        report.sanitized_count += 1
                        pos_str = f"@{rev_ms}ms" if rev_ms is not None else ""
                        report.findings.append(
                            f"profile[{ent.id}]@EP{prof.revealed_at_ep} 误含第 {rev_ep} 集{pos_str}词条「{term}」，已自动脱敏"
                        )

        return pack, report


def load_episode_cues(input_dir: str | Path) -> dict[int, tuple[str, list[Cue]]]:
    """扫描输入目录内全部 .srt / .ass / .txt 文件并解析为带时间轴与编号的 Cue 列表。"""
    folder = Path(input_dir)
    if not folder.exists() or not folder.is_dir():
        raise ValueError(f"输入目录不存在或不可读: {input_dir}")

    episodes: dict[int, tuple[str, list[Cue]]] = {}
    supported = {".srt", ".ass", ".ssa", ".txt"}
    for file_path in sorted(folder.iterdir()):
        if not file_path.is_file() or file_path.suffix.lower() not in supported:
            continue
        ep = parse_episode_number(file_path.name)
        if ep is None:
            continue
        raw = file_path.read_text(encoding="utf-8", errors="ignore")
        cues = parse_cues(file_path.name, raw)
        if cues:
            if ep not in episodes:
                episodes[ep] = (file_path.name, cues)
            else:
                prev_src, prev_cues = episodes[ep]
                offset = max(c.number for c in prev_cues)
                rebased = [
                    Cue(offset + c.number, c.text, c.start_ms, c.end_ms) for c in cues
                ]
                episodes[ep] = (prev_src, sorted(prev_cues + rebased, key=lambda c: (c.start_ms or 0, c.number)))

    if not episodes:
        raise ValueError(f"在目录 {input_dir} 中未解析到任何带有效集数编号的 .srt/.ass/.txt 文件")
    return dict(sorted(episodes.items()))


def load_episode_dialogues(input_dir: str | Path) -> dict[int, list[str]]:
    """兼容旧接口：按集返回纯文本对白列表。"""
    ep_cues = load_episode_cues(input_dir)
    return {ep: [c.text for c in cues] for ep, (_src, cues) in ep_cues.items()}


def _compute_span(matched_cues: list[Cue]) -> tuple[int | None, int | None]:
    """严格基于真实字幕 Cue 计算起止毫秒，绝不编造时间戳。"""
    starts = [c.start_ms for c in matched_cues if c.start_ms is not None]
    ends = [c.end_ms for c in matched_cues if c.end_ms is not None]
    if not starts or not ends:
        return None, None
    return min(starts), max(ends)


class PackBuilder:
    """将分集字幕或文本构建为带毫秒时间轴与字幕编号溯源的标准 SpoilerPack。"""

    def __init__(
        self,
        settings: Settings | None = None,
        llm_caller: Callable[[str, str], str] | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.llm_caller = llm_caller
        self.last_audit_report: PackAuditReport | None = None

    def build_from_dir(
        self,
        input_dir: str | Path,
        pack_id: str,
        title: str,
        mode: Literal["heuristic", "openai"] = "heuristic",
        character_hints: list[str] | None = None,
    ) -> SpoilerPack:
        """读取目录并执行两阶段构建：阶段一抽取结构化知识与溯源证据 -> 阶段二毫秒级防剧透审计清洗。"""
        ep_cues = load_episode_cues(input_dir)
        total_ep = max(ep_cues.keys())
        pack: SpoilerPack | None = None

        if mode == "openai" and (self.llm_caller is not None or self.settings.api_key.strip()):
            try:
                pack = self._build_with_openai(
                    ep_cues=ep_cues,
                    pack_id=pack_id,
                    title=title,
                    total_ep=total_ep,
                    character_hints=character_hints or [],
                )
            except Exception:
                pack = None

        if pack is None:
            pack = self._build_heuristic(
                ep_cues=ep_cues,
                pack_id=pack_id,
                title=title,
                total_ep=total_ep,
                character_hints=character_hints or [],
            )

        cleaned_pack, audit_report = AntiSpoilerPackAuditor().audit_and_clean(pack)
        self.last_audit_report = audit_report
        return cleaned_pack

    @staticmethod
    def _infer_candidates(ep_cues: dict[int, tuple[str, list[Cue]]], hints: list[str]) -> list[str]:
        candidates = list(dict.fromkeys(c.strip() for c in hints if c.strip()))
        if candidates:
            return candidates
        speaker_counter: Counter[str] = Counter()
        for _src, cues in ep_cues.values():
            for cue in cues:
                m = re.match(r"^([\u4e00-\u9fffA-Za-z0-9_·]{2,8})[:：]", cue.text)
                if m and m.group(1) not in _CJK_NAME_STOPWORDS:
                    speaker_counter[m.group(1)] += 1
        return [name for name, cnt in speaker_counter.most_common(12) if cnt >= 1]

    def _build_heuristic(
        self,
        ep_cues: dict[int, tuple[str, list[Cue]]],
        pack_id: str,
        title: str,
        total_ep: int,
        character_hints: list[str],
    ) -> SpoilerPack:
        """零成本离线构建器：保留完整片尾分场景、精确毫秒解锁与字幕 Cue 证据。"""
        candidate_names = self._infer_candidates(ep_cues, character_hints)
        name_to_id = {name: f"char_{idx:02d}" for idx, name in enumerate(candidate_names, start=1)}

        first_seen: dict[str, tuple[int, int | None]] = {}
        facts: list[EpisodeFact] = []
        edges: list[TemporalEdge] = []
        seen_pairs: set[tuple[str, str]] = set()
        spoiler_lexicon: list[SpoilerTerm] = []

        for ep, (source_name, cues) in ep_cues.items():
            # 1. 遍历每条字幕精确锁定各角色首次出场时间 (ep, end_ms)
            for cue in cues:
                for name in candidate_names:
                    if name in cue.text:
                        cand_moment = moment(ep, cue.end_ms)
                        if name not in first_seen or cand_moment < moment(*first_seen[name]):
                            first_seen[name] = (ep, cue.end_ms)

            # 2. 使用 subtitles.scenes 完整切分该集全部场景（含片尾，绝不截断）
            for scene_idx, scene_cues in enumerate(scenes(cues, ai=False), start=1):
                joined = "；".join(c.text for c in scene_cues)
                start_ms, end_ms = _compute_span(scene_cues)
                cue_ids = [c.number for c in scene_cues]
                mentioned_ids = [name_to_id[name] for name in candidate_names if name in joined]

                facts.append(
                    EpisodeFact(
                        id=f"f_ep{ep:02d}_{scene_idx:02d}",
                        revealed_at_ep=ep,
                        revealed_at_ms=end_ms,
                        entity_ids=mentioned_ids,
                        tags=[f"EP{ep:02d}", "字幕场景"],
                        summary=f"第 {ep} 集片段 {scene_idx}：{joined[:260]}",
                        evidence=Evidence(
                            source=source_name,
                            cue_ids=cue_ids,
                            start_ms=start_ms,
                            end_ms=end_ms,
                        ),
                    )
                )

                if len(mentioned_ids) >= 2:
                    a, b = mentioned_ids[0], mentioned_ids[1]
                    pair = (min(a, b), max(a, b))
                    if pair not in seen_pairs:
                        seen_pairs.add(pair)
                        edges.append(
                            TemporalEdge(
                                id=f"e_{pair[0]}_{pair[1]}_{ep}_{scene_idx}",
                                source=pair[0],
                                target=pair[1],
                                relation=f"第 {ep} 集同场互动",
                                valid_from_ep=ep,
                                valid_from_ms=end_ms,
                                valid_to_ep=None,
                                evidence=f"{source_name} #{cue_ids[0]}~#{cue_ids[-1]}",
                            )
                        )

        entities: list[Entity] = []
        for name, eid in name_to_id.items():
            if name not in first_seen:
                continue
            rev_ep, rev_ms = first_seen[name]
            entities.append(
                Entity(
                    id=eid,
                    name=name,
                    role_type="character",
                    revealed_at_ep=rev_ep,
                    revealed_at_ms=rev_ms,
                    aliases=[AliasEntry(alias=name, revealed_at_ep=rev_ep, revealed_at_ms=rev_ms)],
                    profiles=[
                        EntityProfile(
                            revealed_at_ep=rev_ep,
                            revealed_at_ms=rev_ms,
                            summary=f"于第 {rev_ep} 集首次登场的角色「{name}」。",
                        )
                    ],
                )
            )
            if moment(rev_ep, rev_ms) > moment(1, 0):
                spoiler_lexicon.append(
                    SpoilerTerm(
                        term=name,
                        revealed_at_ep=rev_ep,
                        revealed_at_ms=rev_ms,
                        category="future_entity",
                        entity_id=eid,
                    )
                )

        return SpoilerPack(
            pack_id=pack_id,
            title=title,
            aliases=[title],
            total_episodes=total_ep,
            description=f"由 SpoilerLock PackBuilder 从离线分集字幕构建的秒级时间切片知识包（共 {len(ep_cues)} 集）。",
            entities=entities,
            edges=edges,
            facts=facts,
            foreshadowings=[],
            spoiler_lexicon=spoiler_lexicon,
        )

    def _invoke_llm(self, system_prompt: str, user_prompt: str) -> str:
        if self.llm_caller is not None:
            return self.llm_caller(system_prompt, user_prompt)
        base = self.settings.api_base.rstrip("/")
        url = f"{base}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.settings.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.settings.model,
            "temperature": 0.1,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        with httpx.Client(timeout=self.settings.request_timeout) as client:
            resp = client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            return resp.json()["choices"][0]["message"]["content"]

    def _build_with_openai(
        self,
        ep_cues: dict[int, tuple[str, list[Cue]]],
        pack_id: str,
        title: str,
        total_ep: int,
        character_hints: list[str],
    ) -> SpoilerPack:
        """AI 字幕溯源构建器：要求模型引用真实字幕编号 cue_ids，程序反查起止毫秒。"""
        sys_prompt = (
            "你是动漫防剧透知识图谱构建专家。请严格只依据提供的带编号对白片段抽取客观结构化事件，"
            "严禁调用外部剧透记忆或编造时间戳。每条输出必须引用当前片段内真实存在的整数 cue_ids 数组。"
            "严格输出 JSON 对象，包含键：entities, facts, edges, foreshadowings, spoiler_terms。"
        )

        entity_map: dict[str, Entity] = {}
        facts: list[EpisodeFact] = []
        edges: list[TemporalEdge] = []
        fs_map: dict[str, Foreshadowing] = {}
        lexicon: list[SpoilerTerm] = []

        def _slug(name: str) -> str:
            if re.fullmatch(r"[A-Za-z0-9_]+", name):
                return name.lower()
            return "ent_" + re.sub(r"[^a-zA-Z0-9\u4e00-\u9fff]+", "_", name).strip("_")[:24]

        for ep, (source_name, cues) in ep_cues.items():
            for scene_idx, scene_cues in enumerate(scenes(cues, ai=True), start=1):
                cue_by_num = {c.number: c for c in scene_cues}
                lines_str = "\n".join(f"[#{c.number}] {c.text}" for c in scene_cues)
                usr_prompt = (
                    f"作品：《{title}》第 {ep} 集（片段 {scene_idx}），参考角色：{character_hints}\n"
                    "请输出 JSON：\n"
                    '{"entities":[{"name":"角色名","role_type":"character","aliases":["别名"],"summary":"当前片段简介","cue_ids":[1]}],'
                    '"facts":[{"summary":"客观看点摘要","tags":["标签"],"entity_names":["角色名"],"cue_ids":[1,2]}],'
                    '"edges":[{"source":"角色A","target":"角色B","relation":"关系描述","cue_ids":[2]}],'
                    '"foreshadowings":[{"key":"唯一键","action":"plant|resolve","title":"伏笔名","desc":"描述","cue_ids":[3]}],'
                    '"spoiler_terms":[{"term":"高危剧透词","category":"identity|plot","entity_name":"角色名","cue_ids":[2]}]}\n\n'
                    f"带编号字幕：\n{lines_str}"
                )
                raw_reply = self._invoke_llm(sys_prompt, usr_prompt)
                m = re.search(r"\{.*\}", raw_reply, re.S)
                if not m:
                    continue
                parsed = json.loads(m.group(0))

                def _resolve_cues(raw_ids: list | None) -> tuple[list[int], int | None, int | None]:
                    valid = [cue_by_num[int(cid)] for cid in (raw_ids or []) if str(cid).isdigit() and int(cid) in cue_by_num]
                    if not valid:
                        return [], None, None
                    s_ms, e_ms = _compute_span(valid)
                    return [c.number for c in valid], s_ms, e_ms

                # 1. 实体与阶段性简介
                for item in parsed.get("entities", []):
                    cids, _, end_ms = _resolve_cues(item.get("cue_ids"))
                    name = str(item.get("name", "")).strip()
                    if not cids or not name:
                        continue
                    eid = _slug(name)
                    summary = str(item.get("summary", "")).strip()
                    aliases = [str(a).strip() for a in item.get("aliases", []) if str(a).strip()]
                    if eid not in entity_map:
                        entity_map[eid] = Entity(
                            id=eid,
                            name=name,
                            role_type=item.get("role_type", "character")
                            if item.get("role_type") in {"character", "organization", "concept"}
                            else "character",
                            revealed_at_ep=ep,
                            revealed_at_ms=end_ms,
                            aliases=[AliasEntry(alias=al, revealed_at_ep=ep, revealed_at_ms=end_ms) for al in aliases],
                            profiles=[EntityProfile(revealed_at_ep=ep, revealed_at_ms=end_ms, summary=summary)] if summary else [],
                        )
                    else:
                        ent = entity_map[eid]
                        if moment(ep, end_ms) < moment(ent.revealed_at_ep, ent.revealed_at_ms):
                            ent.revealed_at_ep = ep
                            ent.revealed_at_ms = end_ms
                        known_aliases = {a.alias for a in ent.aliases}
                        for al in aliases:
                            if al not in known_aliases:
                                ent.aliases.append(AliasEntry(alias=al, revealed_at_ep=ep, revealed_at_ms=end_ms))
                                known_aliases.add(al)
                        if summary:
                            ent.profiles.append(EntityProfile(revealed_at_ep=ep, revealed_at_ms=end_ms, summary=summary))

                # 2. 分集事实（必须带真实 Evidence 与 cue_ids）
                for f_idx, item in enumerate(parsed.get("facts", []), start=1):
                    cids, start_ms, end_ms = _resolve_cues(item.get("cue_ids"))
                    summary = str(item.get("summary", "")).strip()
                    if not cids or not summary:
                        continue
                    eids = [_slug(str(n)) for n in item.get("entity_names", []) if _slug(str(n)) in entity_map]
                    facts.append(
                        EpisodeFact(
                            id=f"f_ep{ep:02d}_{scene_idx:02d}_{f_idx:02d}",
                            revealed_at_ep=ep,
                            revealed_at_ms=end_ms,
                            entity_ids=eids,
                            tags=[str(t) for t in item.get("tags", [f"EP{ep:02d}"])],
                            summary=summary,
                            evidence=Evidence(
                                source=source_name,
                                cue_ids=cids,
                                start_ms=start_ms,
                                end_ms=end_ms,
                            ),
                        )
                    )

                # 3. 关系边
                for e_idx, item in enumerate(parsed.get("edges", []), start=1):
                    cids, _, end_ms = _resolve_cues(item.get("cue_ids"))
                    src = _slug(str(item.get("source", "")))
                    tgt = _slug(str(item.get("target", "")))
                    rel = str(item.get("relation", "")).strip()
                    if not cids or not rel or src not in entity_map or tgt not in entity_map:
                        continue
                    edges.append(
                        TemporalEdge(
                            id=f"e_{ep}_{scene_idx}_{e_idx}",
                            source=src,
                            target=tgt,
                            relation=rel,
                            valid_from_ep=ep,
                            valid_from_ms=end_ms,
                            valid_to_ep=None,
                            evidence=f"{source_name} #{','.join(str(x) for x in cids)}",
                        )
                    )

                # 4. 伏笔埋设与回收
                for item in parsed.get("foreshadowings", []):
                    cids, _, end_ms = _resolve_cues(item.get("cue_ids"))
                    key = str(item.get("key") or item.get("title") or "").strip()
                    desc = str(item.get("desc", "")).strip()
                    action = item.get("action", "plant")
                    if not cids or not key or not desc:
                        continue
                    if action == "plant" and key not in fs_map:
                        fs_map[key] = Foreshadowing(
                            id=f"fs_{len(fs_map) + 1:02d}",
                            title=str(item.get("title", key)),
                            planted_ep=ep,
                            planted_ms=end_ms,
                            resolved_ep=total_ep + 1,
                            resolved_ms=None,
                            planted_desc=desc,
                            resolved_desc="",
                        )
                    elif action == "resolve" and key in fs_map:
                        fs = fs_map[key]
                        fs.resolved_ep = ep
                        fs.resolved_ms = end_ms
                        fs.resolved_desc = desc

                # 5. 未来高危词表
                for item in parsed.get("spoiler_terms", []):
                    cids, _, end_ms = _resolve_cues(item.get("cue_ids"))
                    term = str(item.get("term", "")).strip()
                    if not cids or not term:
                        continue
                    ename = str(item.get("entity_name", "")).strip()
                    eid = _slug(ename) if ename and _slug(ename) in entity_map else None
                    lexicon.append(
                        SpoilerTerm(
                            term=term,
                            revealed_at_ep=ep,
                            revealed_at_ms=end_ms,
                            category=str(item.get("category", "plot")),
                            entity_id=eid,
                        )
                    )

        return SpoilerPack(
            pack_id=pack_id,
            title=title,
            aliases=[title],
            total_episodes=total_ep,
            description=f"由 SpoilerLock AI 字幕溯源构建器生成（共 {len(ep_cues)} 集，全部事实附带字幕编号与毫秒证据）。",
            entities=list(entity_map.values()),
            edges=edges,
            facts=facts,
            foreshadowings=list(fs_map.values()),
            spoiler_lexicon=lexicon,
        )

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
