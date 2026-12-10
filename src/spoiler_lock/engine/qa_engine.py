"""防剧透伴看问答主流水线：时间切片检索 -> 实体盲化 -> 封闭推理 -> 还原 -> 护栏审计。"""

from __future__ import annotations

import time

from spoiler_lock.config import Settings, get_settings
from spoiler_lock.engine.guardrail import SpoilerGuardrail
from spoiler_lock.engine.llm_client import LLMClient
from spoiler_lock.engine.masker import EntityMasker
from spoiler_lock.schemas import (
    MaskingTrace,
    QARequest,
    QAResponse,
    RetrievedFactItem,
)
from spoiler_lock.store.temporal_store import TemporalStore

_SYSTEM_PROMPT = """你是一个严格遵守“剧透零容忍”原则的动漫伴看助手。
你正在陪伴用户观看作品，当前用户仅观看到第 {episode} 集。
核心铁律：
1. 你必须且只能依据下方【已解锁档案】和【已知剧情事实】作答，绝对禁止调用任何外部记忆、未提及的设定或后续剧情。
2. 文中的所有实体均已匿名化为 [CHAR_XX] / [ORG_XX] / [SHOW_01] 占位符，请在回答中原样保留这些占位符，不要自行猜测或还原真实角色名。
3. 如果某件事在当前上下文中没有给出原因或真相，请如实回答“截至第 {episode} 集尚未揭晓”，不要做剧透性暗示。"""


class AntiSpoilerQAEngine:
    """SpoilerLock 核心防剧透伴看引擎。"""

    def __init__(
        self,
        store: TemporalStore,
        settings: Settings | None = None,
    ) -> None:
        self.store = store
        self.settings = settings or get_settings()
        self.llm = LLMClient(self.settings)
        self.guardrail = SpoilerGuardrail()

    async def answer(self, req: QARequest) -> QAResponse:
        """执行完整六步防剧透问答并返回可观测链路追踪。"""
        start = time.perf_counter()
        meta = self.store.get_pack_meta(req.pack_id)
        safe_ep = max(1, min(req.episode, meta.total_episodes))

        # 1. 物理时间切片检索（仅 ep <= safe_ep）
        facts = self.store.search_facts(req.pack_id, safe_ep, req.query, top_k=req.top_k)
        nodes = self.store.get_revealed_entities(req.pack_id, safe_ep)
        query_entity_ids = set(self.store.identify_query_entities(req.pack_id, safe_ep, req.query))

        # 若有精准命中的实体，附带它们的当前集数档案；否则附带最相关事实涉及的实体
        target_ids = set(query_entity_ids)
        if not target_ids:
            for f in facts[:2]:
                for eid in self._infer_entities_in_fact(f, nodes):
                    target_ids.add(eid)

        entity_lines = [
            f"{n.name}：{n.summary}" for n in nodes if n.id in target_ids and n.summary
        ]

        # 2. 实体匿名化盲化（第二层防线）
        masker = EntityMasker(nodes=nodes, show_titles=self.store.get_pack_titles(req.pack_id))
        if req.enable_masking:
            masked_query = masker.mask(req.query)
            masked_entity_lines = [masker.mask(line) for line in entity_lines]
            masked_facts = [
                RetrievedFactItem(
                    id=f.id,
                    revealed_at_ep=f.revealed_at_ep,
                    summary=masker.mask(f.summary),
                    score=f.score,
                    matched_entities=f.matched_entities,
                )
                for f in facts
            ]
        else:
            masked_query = req.query
            masked_entity_lines = entity_lines
            masked_facts = facts

        context_lines = [
            f"【已解锁档案（截至 EP{safe_ep:02d}）】",
            *([f"- {l}" for l in masked_entity_lines] or ["- 暂无特定角色档案命中"]),
            "",
            f"【已知剧情事实（仅限 EP01~EP{safe_ep:02d}）】",
            *([f"- [EP{f.revealed_at_ep:02d}] {f.summary}" for f in masked_facts] or ["- 暂无匹配事实"]),
        ]
        context_text = "\n".join(context_lines)
        system_prompt = _SYSTEM_PROMPT.format(episode=safe_ep)
        user_prompt = f"{context_text}\n\n用户问题：{masked_query}"

        # 3. 调用模型（或 Mock / 模拟泄密模式）
        raw_output = await self.llm.generate(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            episode=safe_ep,
            facts=masked_facts,
            masked_query=masked_query,
            entity_summary_lines=masked_entity_lines,
            simulate_leaky=req.simulate_leaky_llm,
            raw_query=req.query,
        )

        # 4. 占位符还原
        unmasked_answer = masker.unmask(raw_output) if req.enable_masking else raw_output

        # 5. 生成兜底安全文本（万一护栏触发，确保仍有有价值的无剧透答复）
        safe_fallback = self._build_safe_fallback(safe_ep, facts, entity_lines)

        # 6. 第三层生成后剧透审计护栏
        final_answer, report = self.guardrail.audit(
            answer=unmasked_answer,
            pack_id=req.pack_id,
            episode=safe_ep,
            store=self.store,
            safe_fallback_text=safe_fallback,
        )

        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
        return QAResponse(
            pack_id=req.pack_id,
            episode=safe_ep,
            query=req.query,
            answer=final_answer,
            retrieved_facts=facts,
            masking_trace=MaskingTrace(
                enabled=req.enable_masking,
                masked_query=masked_query,
                masked_context_preview=context_text[:600],
                raw_llm_output=raw_output,
                mappings=masker.get_active_mappings() if req.enable_masking else [],
            ),
            guardrail_report=report,
            latency_ms=elapsed_ms,
        )

    @staticmethod
    def _infer_entities_in_fact(fact: RetrievedFactItem, nodes: list) -> list[str]:
        hits: list[str] = []
        for n in nodes:
            if n.name in fact.summary or any(a in fact.summary for a in n.aliases):
                hits.append(n.id)
        return hits

    @staticmethod
    def _build_safe_fallback(
        episode: int,
        facts: list[RetrievedFactItem],
        entity_lines: list[str],
    ) -> str:
        """当模型发生剧透泄密被护栏拦截时，生成纯基于当前切片的干净回退回答。"""
        lines = [
            f"【SpoilerLock 第三层护栏已拦截原模型剧透输出，自动切换为第 {episode} 集安全模式】"
        ]
        if entity_lines:
            lines.append("当前进度已公开档案：")
            lines.extend(f"- {l}" for l in entity_lines[:2])
        if facts:
            lines.append("当前进度相关剧情：")
            lines.extend(f"- [EP{f.revealed_at_ep:02d}] {f.summary}" for f in facts[:2])
        lines.append(f"更高集数的隐藏身份或未来事件截至第 {episode} 集尚未揭晓。")
        return "\n".join(lines)
