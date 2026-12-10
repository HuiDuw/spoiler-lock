"""SpoilerLock 全链路 Pydantic 数据模型定义。"""

from typing import Literal, Optional

from pydantic import BaseModel, Field


class AliasEntry(BaseModel):
    """带首次揭晓集数的实体别名条目。"""

    alias: str = Field(..., description="别名文本")
    revealed_at_ep: int = Field(..., ge=1, description="观众首次知晓该别名的集数")


class EntityProfile(BaseModel):
    """按集数演化的角色/组织阶段性档案。"""

    revealed_at_ep: int = Field(..., ge=1, description="该阶段描述生效的起始集数")
    summary: str = Field(..., description="截至该集数不剧透的阶段简介")


class Entity(BaseModel):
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
    valid_from_ep: int = Field(..., ge=1)
    valid_to_ep: Optional[int] = Field(default=None, ge=1)
    evidence: str = ""


class EpisodeFact(BaseModel):
    """按首次观影揭晓集数标记的剧情事实单元。"""

    id: str
    revealed_at_ep: int = Field(..., ge=1)
    entity_ids: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    summary: str


class Foreshadowing(BaseModel):
    """伏笔埋设与回收追踪条目。"""

    id: str
    title: str
    planted_ep: int = Field(..., ge=1)
    resolved_ep: int = Field(..., ge=1)
    planted_desc: str
    resolved_desc: str


class SpoilerTerm(BaseModel):
    """未来集数专属高危剧透词汇表条目。"""

    term: str
    revealed_at_ep: int = Field(..., ge=1)
    category: str = "plot"
    entity_id: Optional[str] = None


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


class PackSummary(BaseModel):
    """知识包列表接口摘要信息。"""

    pack_id: str
    title: str
    aliases: list[str]
    total_episodes: int
    description: str
    entity_count: int
    fact_count: int


class GraphNodeView(BaseModel):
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


class RetrievedFactItem(BaseModel):
    """检索命中的时间切片事实与相关性得分。"""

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


class QARequest(BaseModel):
    """防剧透伴看问答请求。"""

    pack_id: str = "steins_gate"
    episode: int = Field(..., ge=1)
    query: str = Field(..., min_length=1, max_length=500)
    enable_masking: bool = True
    simulate_leaky_llm: bool = False
    top_k: int = Field(default=6, ge=1, le=15)
    runtime_llm: Optional[RuntimeLLMConfig] = None


class QAResponse(BaseModel):
    """防剧透伴看问答完整响应（含防剧透链路审计信息）。"""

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


class DanmakuItem(BaseModel):
    """单条待检测弹幕输入。"""

    id: str = ""
    text: str = Field(..., min_length=1)
    video_time_sec: Optional[float] = None


class DanmakuDecision(BaseModel):
    """单条弹幕经过三级漏斗后的判定结果。"""

    id: str
    text: str
    label: Literal["SAFE", "MILD_HINT", "HARD_SPOILER"]
    blocked: bool
    stage: Literal["L1_FAST_PASS", "L2_LOCAL_SCORER", "L2_ONNX_MODEL", "L3_CACHE", "L3_LLM_REVIEW"]
    confidence: float = Field(..., ge=0.0, le=1.0)
    reason: str
    matched_terms: list[str] = Field(default_factory=list)


class DanmakuFilterRequest(BaseModel):
    """批量弹幕过滤请求。"""

    pack_id: str = "generic"
    episode: int = Field(default=0, ge=0, description="已看完集数，0 表示未确认进度")
    items: list[DanmakuItem] = Field(..., min_length=1)
    use_llm_l3: bool = False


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

    pack_id: str
    episode: int
    decisions: list[DanmakuDecision]
    stats: DanmakuFilterStats
