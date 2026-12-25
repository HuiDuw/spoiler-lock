"""SpoilerLock 全链路 Pydantic 数据模型定义。"""

import ipaddress
import os
import re
from typing import Annotated, Literal, Optional
from urllib.parse import urlparse

from pydantic import BaseModel, Field, StringConstraints, field_validator, model_validator

_CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")
_METADATA_HOSTS = {"metadata.google.internal", "metadata.internal"}
_NONCANONICAL_IPV4_LABEL_RE = re.compile(r"^(?:0x[0-9a-f]+|[0-9]+)$")


def is_noncanonical_ipv4(host: str) -> bool:
    """识别会被 inet_aton / WHATWG 解析为 IPv4 的非规范字面量（十进制、hex、八进制或简写）。"""
    parts = host.split(".")
    if not (1 <= len(parts) <= 4):
        return False
    return all(bool(p) and _NONCANONICAL_IPV4_LABEL_RE.fullmatch(p) is not None for p in parts)


def check_llm_host_policy(hostname: str, *, allow_private: bool | None = None) -> str | None:
    """统一校验 LLM API 主机 SSRF 策略；返回拒绝原因，返回 None 表示允许。

    无条件拦截：空主机、云元数据域名、非规范 IPv4 字面量与链路本地 IP（含 IPv4 映射 IPv6）。
    默认拦截（allow_private=False）：私网、CGNAT(100.64.0.0/10)、多播、保留与未指定 IP。
    """
    host = (hostname or "").strip().strip("[]").lower().rstrip(".")
    if not host:
        return "empty_host"
    if host in _METADATA_HOSTS:
        return "metadata_host"
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        if is_noncanonical_ipv4(host):
            return "noncanonical_ipv4"
        return None
    mapped = ip.ipv4_mapped if isinstance(ip, ipaddress.IPv6Address) else None
    effective = mapped or ip
    if effective.is_loopback:
        return None
    if effective.is_link_local:
        return "link_local"
    if allow_private is None:
        allow_private = os.getenv("SPOILER_LOCK_ALLOW_PRIVATE_LLM_URL", "").strip().lower() in {
            "1",
            "true",
            "yes",
        }
    if not allow_private:
        is_cgnat = isinstance(effective, ipaddress.IPv4Address) and effective in _CGNAT_NETWORK
        if (
            effective.is_private
            or effective.is_multicast
            or effective.is_reserved
            or effective.is_unspecified
            or is_cgnat
        ):
            return "private_or_reserved"
    return None


Millis = Annotated[int, Field(ge=0, le=2_147_483_647, strict=True)]


def moment(ep: int, ms: int | None) -> tuple[int, int]:
    """未标注时刻的旧数据只在整集看完后生效，0 毫秒表示刚开播。"""
    return ep, 2_147_483_648 if ms is None else ms


class RevealTime(BaseModel):
    revealed_at_ms: Millis | None = None


class Evidence(BaseModel):
    source: str
    cue_ids: list[int] = Field(min_length=1)
    start_ms: Millis | None = None
    end_ms: Millis | None = None


class AliasEntry(RevealTime):
    """带首次揭晓集数的实体别名条目。"""

    alias: str = Field(..., description="别名文本")
    revealed_at_ep: int = Field(..., ge=1, description="观众首次知晓该别名的集数")


class EntityProfile(RevealTime):
    """按集数演化的角色/组织阶段性档案。"""

    revealed_at_ep: int = Field(..., ge=1, description="该阶段描述生效的起始集数")
    summary: str = Field(..., description="截至该集数不剧透的阶段简介")


class Entity(RevealTime):
    """知识图谱实体（角色或组织）。"""

    id: str = Field(..., description="标准实体唯一 ID")
    name: str = Field(..., description="标准显示名称")
    role_type: Literal["character", "organization", "concept"] = "character"
    revealed_at_ep: int = Field(..., ge=1, description="实体首次登场集数")
    aliases: list[AliasEntry] = Field(default_factory=list)
    profiles: list[EntityProfile] = Field(default_factory=list)


class TemporalEdge(BaseModel):
    """带有效集数区间的时间版本化关系边。"""

    id: str
    source: str
    target: str
    relation: str
    valid_from_ms: Millis | None = None
    valid_from_ep: int = Field(..., ge=1)
    valid_to_ep: Optional[int] = Field(default=None, ge=1)
    evidence: str = ""


class EpisodeFact(RevealTime):
    """按首次观影揭晓集数标记的剧情事实单元。"""

    evidence: Evidence | None = None
    id: str
    revealed_at_ep: int = Field(..., ge=1)
    entity_ids: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    summary: str


class Foreshadowing(BaseModel):
    """伏笔埋设与回收追踪条目。"""

    id: str
    title: str
    planted_ms: Millis | None = None
    resolved_ms: Millis | None = None
    planted_ep: int = Field(..., ge=1)
    resolved_ep: int = Field(..., ge=1)
    planted_desc: str
    resolved_desc: str


class SpoilerTerm(RevealTime):
    """未来集数专属高危剧透词汇表条目。"""

    term: str
    revealed_at_ep: int = Field(..., ge=1)
    category: str = Field("plot", description="outside_edition 表示本版永不解锁，集数填总集数加一，毫秒和实体留空")
    entity_id: Optional[str] = None


Trigger = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
TriggerGroup = Annotated[list[Trigger], Field(min_length=1, max_length=16)]


class PlotEvent(RevealTime):
    """All groups must match. Within one group any literal synonym suffices."""

    id: Trigger
    kind: Literal["identity", "death", "return", "betrayal", "alliance", "plot"] = "plot"
    revealed_at_ep: int = Field(ge=1)
    groups: list[TriggerGroup] = Field(min_length=2, max_length=8)
    entity_ids: list[str] = Field(default_factory=list)
    evidence: Evidence | None = None

    @model_validator(mode="after")
    def validate_event(self):
        if self.evidence and moment(1, self.revealed_at_ms) < moment(1, self.evidence.end_ms):
            raise ValueError("事件解锁不能早于证据结束")
        if self.revealed_at_ms is not None and not self.evidence:
            raise ValueError("秒级事件需要字幕证据")
        return self


class SpoilerPack(BaseModel):
    """单部番剧的完整防剧透知识包协议结构。"""

    pack_id: str
    title: str
    aliases: list[str] = Field(default_factory=list)
    total_episodes: int = Field(..., ge=1)
    description: str = ""
    entities: list[Entity] = Field(default_factory=list)
    edges: list[TemporalEdge] = Field(default_factory=list)
    facts: list[EpisodeFact] = Field(default_factory=list)
    foreshadowings: list[Foreshadowing] = Field(default_factory=list)
    spoiler_lexicon: list[SpoilerTerm] = Field(default_factory=list)
    schema_version: Literal[1, 2] = 1
    events: list[PlotEvent] = Field(default_factory=list, max_length=500)

    @model_validator(mode="after")
    def check_events(self):
        if self.events and self.schema_version != 2:
            raise ValueError("事件规则需要 schema_version=2")
        if len({e.id for e in self.events}) != len(self.events):
            raise ValueError("事件 ID 重复")
        ids = {e.id for e in self.entities}
        for e in self.events:
            if e.revealed_at_ep > self.total_episodes or not set(e.entity_ids) <= ids:
                raise ValueError("事件集数或角色引用无效")
            ev = e.evidence
            if ev and (not ev.source.strip() or len(set(ev.cue_ids)) != len(ev.cue_ids)
                       or min(ev.cue_ids) < 0 or (ev.start_ms is None) != (ev.end_ms is None)
                       or (ev.start_ms is not None and ev.start_ms > ev.end_ms)):
                raise ValueError("事件证据无效")
        return self


class PackSummary(BaseModel):
    """知识包列表接口摘要信息。"""

    pack_id: str
    title: str
    aliases: list[str]
    total_episodes: int
    description: str
    entity_count: int
    fact_count: int


class GraphNodeView(RevealTime):
    """供前端渲染的截至指定集数的角色/组织节点视图。"""

    id: str
    name: str
    role_type: str
    revealed_at_ep: int
    aliases: list[str]
    summary: str


class GraphEdgeView(BaseModel):
    """供前端渲染的截至指定集数的关系边视图。"""

    id: str
    source: str
    target: str
    relation: str
    valid_from_ms: Millis | None = None
    valid_from_ep: int
    evidence: str


class ForeshadowingView(BaseModel):
    """供前端渲染的伏笔视图：未回收时严格隐藏 resolved_desc。"""

    id: str
    title: str
    planted_ep: int
    status: Literal["open", "resolved"]
    planted_desc: str
    resolved_ep: Optional[int] = None
    resolved_desc: Optional[str] = None


class GraphSnapshot(BaseModel):
    """某一集数进度的完整动态知识图谱快照。"""

    position_ms: Millis | None = None
    pack_id: str
    title: str
    episode: int
    total_episodes: int
    nodes: list[GraphNodeView]
    edges: list[GraphEdgeView]
    foreshadowings: list[ForeshadowingView]


class MaskMappingItem(BaseModel):
    """单个实体的盲化映射记录。"""

    placeholder: str
    entity_id: str
    original_name: str
    matched_terms: list[str] = Field(default_factory=list)


class MaskingTrace(BaseModel):
    """实体盲化脱敏全过程追踪，供界面展示透明原理。"""

    enabled: bool
    masked_query: str
    masked_context_preview: str
    raw_llm_output: str
    mappings: list[MaskMappingItem] = Field(default_factory=list)


class GuardrailReport(BaseModel):
    """生成后第三层剧透审计护栏报告。"""

    passed: bool
    risk_level: Literal["safe", "warning", "blocked"]
    violations: list[str] = Field(default_factory=list)
    action_taken: Literal["pass", "rewritten", "fallback_safe"] = "pass"
    original_leaked_preview: Optional[str] = None


class RetrievedFactItem(RevealTime):
    """检索命中的时间切片事实与相关性得分。"""

    evidence: Evidence | None = None
    id: str
    revealed_at_ep: int
    summary: str
    score: float
    matched_entities: list[str] = Field(default_factory=list)
    retrieval_mode: str = "hybrid_rrf"
    sparse_score: float = 0.0
    dense_score: float = 0.0


class RuntimeLLMConfig(BaseModel):
    """前端临时下发的运行时大模型配置（不落盘）。"""

    mode: Literal["mock", "openai"] = "mock"
    api_base: str = "https://api.deepseek.com/v1"
    api_key: str = ""
    model: str = "deepseek-chat"

    @field_validator("api_base")
    @classmethod
    def validate_api_base(cls, value: str) -> str:
        cleaned = (value or "").strip()
        if not cleaned:
            return ""
        try:
            parsed = urlparse(cleaned)
        except ValueError as exc:
            raise ValueError("api_base 必须为有效的 http/https 地址") from exc
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("api_base 必须为有效的 http/https 地址")
        if parsed.username is not None or parsed.password is not None:
            raise ValueError("api_base 不允许包含用户名或密码凭据")
        policy_err = check_llm_host_policy(parsed.hostname)
        if policy_err == "metadata_host":
            raise ValueError("api_base 不允许指向云元数据服务")
        if policy_err == "noncanonical_ipv4":
            raise ValueError("api_base 不允许使用非规范 IPv4 字面量")
        if policy_err == "link_local":
            raise ValueError("api_base 不允许指向链路本地或云元数据地址")
        if policy_err == "empty_host":
            raise ValueError("api_base 必须为有效的 http/https 地址")
        if policy_err == "private_or_reserved":
            raise ValueError("api_base 默认禁止非回环私网或保留 IP，如需放行请设置 SPOILER_LOCK_ALLOW_PRIVATE_LLM_URL=1")
        return cleaned


class QARequest(BaseModel):
    """防剧透伴看问答请求。"""

    position_ms: Millis | None = None
    pack_id: str = "steins_gate"
    episode: int = Field(..., ge=1)
    query: str = Field(..., min_length=1, max_length=500)
    enable_masking: bool = True
    simulate_leaky_llm: bool = False
    top_k: int = Field(default=6, ge=1, le=15)
    runtime_llm: Optional[RuntimeLLMConfig] = None


class QAResponse(BaseModel):
    """防剧透伴看问答完整响应（含防剧透链路审计信息）。"""

    position_ms: Millis | None = None
    pack_id: str
    episode: int
    query: str
    answer: str
    retrieved_facts: list[RetrievedFactItem]
    masking_trace: MaskingTrace
    guardrail_report: GuardrailReport
    latency_ms: float


class ArenaRequest(BaseModel):
    """裸奔 LLM vs SpoilerLock 同屏对比 PK 请求。"""

    position_ms: Millis | None = None
    pack_id: str = "steins_gate"
    episode: int = Field(..., ge=1)
    query: str = Field(..., min_length=1, max_length=500)
    enable_masking: bool = True
    top_k: int = Field(default=6, ge=1, le=15)
    runtime_llm: Optional[RuntimeLLMConfig] = None


class ArenaResponse(BaseModel):
    """裸奔 LLM vs SpoilerLock 同屏对比结果。"""

    pack_id: str
    episode: int
    query: str
    naked_answer: str
    naked_leaked: bool
    naked_violations: list[str] = Field(default_factory=list)
    naked_latency_ms: float
    protected: QAResponse


class RecapRequest(BaseModel):
    """严格进度锁死的无剧透前情提要请求。"""

    pack_id: str = "steins_gate"
    from_ep: int = Field(default=1, ge=1)
    to_ep: int = Field(..., ge=1)
    position_ms: Millis | None = None
    include_open_foreshadowings: bool = True
    runtime_llm: Optional[RuntimeLLMConfig] = None

    @model_validator(mode="after")
    def validate_range(self):
        if self.from_ep > self.to_ep:
            raise ValueError("起始集数不能大于结束集数")
        return self


class RecapResponse(BaseModel):
    """经过第三层护栏审计的无剧透前情提要响应。"""

    pack_id: str
    title: str
    from_ep: int
    to_ep: int
    position_ms: Millis | None = None
    summary: str
    key_facts: list[RetrievedFactItem]
    active_characters: list[GraphNodeView]
    open_foreshadowings: list[ForeshadowingView]
    guardrail_report: GuardrailReport
    latency_ms: float


class DanmakuItem(BaseModel):
    """单条待检测弹幕输入。"""

    id: str = ""
    text: str = Field(..., min_length=1, max_length=2000)
    video_time_sec: Optional[float] = Field(None, ge=0, le=2147483, allow_inf_nan=False)


class DanmakuDecision(BaseModel):
    """单条弹幕经过三级漏斗后的判定结果。"""

    id: str
    text: str
    label: Literal["SAFE", "MILD_HINT", "HARD_SPOILER"]
    blocked: bool
    stage: Literal["L1_FAST_PASS", "L2_LOCAL_SCORER", "L2_SEMANTIC", "L2_RISK_MODEL", "L2_CONTEXT", "L2_PRECISION", "L2_ONNX_MODEL", "L3_CACHE", "L3_LLM_REVIEW"]
    confidence: float = Field(..., ge=0.0, le=1.0)
    reason: str
    matched_terms: list[str] = Field(default_factory=list)


class DanmakuFilterRequest(BaseModel):
    """批量弹幕过滤请求。"""

    position_ms: Millis | None = None
    pack_id: str = "generic"
    episode: int = Field(default=0, ge=0, description="已看完集数，0 表示未确认进度")
    items: list[DanmakuItem] = Field(..., min_length=1, max_length=5000)
    use_llm_l3: bool = False
    use_context: bool = True
    use_history: bool = Field(False, description="实验性使用同批次前 12 秒弹幕，需开启上下文复核")
    risk_mode: Literal["protect", "balanced", "off"] = "protect"


class DanmakuFilterStats(BaseModel):
    """弹幕过滤批次性能与漏斗分布统计。"""

    total: int
    safe_count: int
    mild_hint_count: int
    hard_spoiler_count: int
    blocked_count: int
    l1_fast_pass_count: int
    l2_scored_count: int
    l3_reviewed_count: int
    elapsed_ms: float


class DanmakuFilterResponse(BaseModel):
    """批量弹幕过滤响应。"""

    position_ms: Millis | None = None
    pack_id: str
    episode: int
    decisions: list[DanmakuDecision]
    stats: DanmakuFilterStats
