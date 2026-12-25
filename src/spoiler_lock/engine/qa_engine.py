"""防剧透伴看问答主流水线：时间切片检索 -> 实体盲化 -> 封闭推理 -> 还原 -> 护栏审计。"""

from __future__ import annotations

import asyncio
import json
import time
from typing import AsyncIterator

import httpx

from spoiler_lock.config import Settings, get_settings
from spoiler_lock.engine.guardrail import SpoilerGuardrail
from spoiler_lock.engine.llm_client import LLMClient
from spoiler_lock.engine.masker import EntityMasker
from spoiler_lock.schemas import (
    ArenaRequest,
    ArenaResponse,
    GuardrailReport,
    MaskingTrace,
    QARequest,
    QAResponse,
    RecapRequest,
    RecapResponse,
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
        from spoiler_lock.danmaku.shield import matches_normalized_term, normalize_danmaku_text

        facts = self.store.search_facts(req.pack_id, safe_ep, req.query, top_k=req.top_k, position_ms=req.position_ms)
        nodes = self.store.get_revealed_entities(req.pack_id, safe_ep, req.position_ms)
        q_clean = normalize_danmaku_text(req.query)
        q_lower = q_clean.lower()
        query_entity_ids = {
            node.id
            for node in nodes
            if any(matches_normalized_term(q_clean, q_lower, c) for c in (node.name, *node.aliases) if c and c.strip())
        }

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
        masker = EntityMasker(nodes=nodes, show_titles=[meta.title, *meta.aliases])
        if req.enable_masking:
            masked_query = masker.mask(req.query)
            masked_entity_lines = [masker.mask(line) for line in entity_lines]
            masked_facts = [
                f.model_copy(update={"summary": masker.mask(f.summary)})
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
        if req.position_ms is not None:
            system_prompt += f"本集只看到 {req.position_ms / 1000:g} 秒，未看完本集。"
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
            runtime_llm=req.runtime_llm,
        )

        # 4. 占位符还原
        unmasked_answer = masker.unmask(raw_output) if req.enable_masking else raw_output

        # 5. 预载护栏规则并生成基于当前时间切片的安全兜底文本
        future_terms = self.store.get_future_spoiler_terms(req.pack_id, safe_ep, req.position_ms)
        events = self.store.get_events(req.pack_id)
        safe_fallback = self._build_safe_fallback(safe_ep, facts, entity_lines)

        # 6. 第三层生成后剧透审计护栏
        final_answer, report = self.guardrail.audit(
            answer=unmasked_answer,
            pack_id=req.pack_id,
            episode=safe_ep,
            store=self.store,
            position_ms=req.position_ms,
            safe_fallback_text=safe_fallback,
            future_terms=future_terms,
            events=events,
        )

        # 观众接口（含 SSE done）不回传审计前原文、命中词或未来集数。
        if not report.passed:
            report = report.model_copy(update={
                "violations": ["检测到未解锁的剧情信息"],
                "original_leaked_preview": None,
            })

        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
        return QAResponse(
            pack_id=req.pack_id,
            episode=safe_ep,
            position_ms=req.position_ms,
            query=req.query,
            answer=final_answer,
            retrieved_facts=facts,
            masking_trace=MaskingTrace(
                enabled=req.enable_masking,
                masked_query=masked_query,
                masked_context_preview=context_text[:600],
                raw_llm_output="",
                mappings=masker.get_active_mappings() if req.enable_masking else [],
            ),
            guardrail_report=report,
            latency_ms=elapsed_ms,
        )

    async def compare_arena(self, req: ArenaRequest) -> ArenaResponse:
        """同屏对比：并发运行「无保护裸奔大模型」与「SpoilerLock 三层防剧透引擎」。"""
        meta = self.store.get_pack_meta(req.pack_id)
        safe_ep = max(1, min(req.episode, meta.total_episodes))

        async def _run_naked() -> tuple[str, float]:
            t0 = time.perf_counter()
            ans = await self.llm.generate_naked(
                query=req.query,
                anime_title=meta.title,
                episode=safe_ep,
                runtime_llm=req.runtime_llm,
            )
            return ans, round((time.perf_counter() - t0) * 1000.0, 2)

        protected_req = QARequest(
            pack_id=req.pack_id,
            episode=safe_ep,
            position_ms=req.position_ms,
            query=req.query,
            enable_masking=req.enable_masking,
            simulate_leaky_llm=False,
            top_k=req.top_k,
            runtime_llm=req.runtime_llm,
        )
        (naked_answer, naked_ms), protected_resp = await asyncio.gather(
            _run_naked(),
            self.answer(protected_req),
        )

        # 用第三层护栏审计裸奔结果（仅输出脱敏风险类别，避免违规列表二次泄露具体未来词条与集数）
        _, naked_report = self.guardrail.audit(
            answer=naked_answer,
            pack_id=req.pack_id,
            episode=safe_ep,
            store=self.store,
            position_ms=req.position_ms,
        )
        sanitized_violations = [self._sanitize_violation_label(v) for v in naked_report.violations]
        return ArenaResponse(
            pack_id=req.pack_id,
            episode=safe_ep,
            query=req.query,
            naked_answer=naked_answer,
            naked_leaked=not naked_report.passed,
            naked_violations=sanitized_violations,
            naked_latency_ms=naked_ms,
            protected=protected_resp,
        )

    async def stream_answer(self, req: QARequest) -> AsyncIterator[str]:
        """以 SSE 事件流形式逐步产出检索、盲化、Token 输出与护栏审计结果。"""
        def _fmt(event: str, payload: dict) -> str:
            return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"

        yield _fmt("stage", {"stage": "retrieval", "label": "第一层：物理时间切片检索中..."})
        await asyncio.sleep(0.02)
        yield _fmt("stage", {"stage": "masking", "label": "第二层：实体匿名化盲化中..."})

        try:
            resp = await self.answer(req)
        except httpx.TimeoutException:
            yield _fmt("error", {"message": "模型响应超时，请稍后重试或检查本地/远端接口配置。"})
            return
        except httpx.HTTPStatusError as exc:
            yield _fmt("error", {"message": f"模型服务返回异常状态码 ({exc.response.status_code})，请核对接口地址与密钥配置。"})
            return
        except httpx.HTTPError:
            yield _fmt("error", {"message": "无法连接模型服务，请检查网络或服务是否已启动。"})
            return
        except Exception:
            yield _fmt("error", {"message": "问答处理失败，请检查知识包进度或稍后重试。"})
            return

        yield _fmt(
            "stage",
            {
                "stage": "generating",
                "label": f"生成完成，准备还原 {len(resp.masking_trace.mappings)} 个实体并执行护栏审计...",
            },
        )

        # 分片流式推送回答文本，提升打字机实时体验
        chunk_size = 18
        text = resp.answer
        for i in range(0, len(text), chunk_size):
            yield _fmt("token", {"delta": text[i : i + chunk_size]})
            await asyncio.sleep(0.015)

        yield _fmt("stage", {"stage": "guardrail", "label": "第三层：剧透审计已完成"})
        yield _fmt("done", resp.model_dump())

    @staticmethod
    def _sanitize_violation_label(raw: str) -> str:
        """将护栏违规明细脱敏为风险类别标签，保留计数但不泄露未来词条与揭晓集数。"""
        if "未来词条" in raw:
            return "检测到未解锁的剧情词条"
        if "跨实体剧透关联" in raw:
            return "检测到未解锁的跨实体关联剧透"
        if "事件共现规则" in raw:
            return "检测到未解锁的事件共现剧透"
        if "未来集数预告" in raw:
            return "检测到未来集数预告表述"
        if "本版未揭晓信息" in raw:
            return "命中本版未揭晓信息"
        if ":" in raw:
            return raw.split(":", 1)[0].strip()
        return "检测到未解锁的剧情信息"

    @staticmethod
    def _infer_entities_in_fact(fact: RetrievedFactItem, nodes: list) -> list[str]:
        from spoiler_lock.danmaku.shield import matches_normalized_term, normalize_danmaku_text

        clean = normalize_danmaku_text(fact.summary)
        lower = clean.lower()
        hits: list[str] = []
        for n in nodes:
            if any(matches_normalized_term(clean, lower, term) for term in (n.name, *n.aliases) if term and term.strip()):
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

    def _build_audited_offline_recap(
        self,
        pack_id: str,
        safe_to: int,
        position_ms: int | None,
        range_label: str,
        meta_title: str,
        safe_offline: str,
        key_facts: list[RetrievedFactItem],
        active_characters: list,
        open_fs: list,
        future_terms: list,
        events: list,
    ) -> tuple[str, GuardrailReport]:
        """构建经逐条未来词与事件护栏审计的干净离线前情提要（既作离线输出，也作远端兜底）。"""
        final_summary, pre_report = self.guardrail.audit(
            answer=safe_offline,
            pack_id=pack_id,
            episode=safe_to,
            store=self.store,
            position_ms=position_ms,
            safe_fallback_text=safe_offline,
            future_terms=future_terms,
            events=events,
        )
        if pre_report.passed:
            return final_summary, pre_report

        filtered_facts = [
            f for f in key_facts[-8:]
            if self.guardrail.audit(
                answer=f.summary,
                pack_id=pack_id,
                episode=safe_to,
                store=self.store,
                position_ms=position_ms,
                future_terms=future_terms,
                events=events,
            )[1].passed
        ]
        rebuilt = [f"《{meta_title}》{range_label}无剧透前情提要："]
        if active_characters:
            rebuilt.append("【当前已登场角色】")
            for ch in active_characters[:6]:
                line = f"- {ch.name}" + (f"：{ch.summary}" if ch.summary else "")
                if self.guardrail.audit(
                    answer=line,
                    pack_id=pack_id,
                    episode=safe_to,
                    store=self.store,
                    position_ms=position_ms,
                    future_terms=future_terms,
                    events=events,
                )[1].passed:
                    rebuilt.append(line)
        rebuilt.append("【核心已发生剧情】")
        for f in filtered_facts:
            tentative = "\n".join([*rebuilt, f"- [EP{f.revealed_at_ep:02d}] {f.summary}"])
            if self.guardrail.audit(
                answer=tentative,
                pack_id=pack_id,
                episode=safe_to,
                store=self.store,
                position_ms=position_ms,
                future_terms=future_terms,
                events=events,
            )[1].passed:
                rebuilt.append(f"- [EP{f.revealed_at_ep:02d}] {f.summary}")
        if open_fs:
            rebuilt.append("【当前待解伏笔（未揭晓真相已锁定）】")
            for fs in open_fs[:4]:
                fline = f"- {fs.title}：{fs.planted_desc}"
                tentative = "\n".join([*rebuilt, fline])
                if self.guardrail.audit(
                    answer=tentative,
                    pack_id=pack_id,
                    episode=safe_to,
                    store=self.store,
                    position_ms=position_ms,
                    future_terms=future_terms,
                    events=events,
                )[1].passed:
                    rebuilt.append(fline)
        fallback_text = "\n".join(rebuilt)
        minimal_safe = f"截至第 {safe_to} 集，当前区间暂无可安全展示的已解锁摘要。"
        return self.guardrail.audit(
            answer=fallback_text,
            pack_id=pack_id,
            episode=safe_to,
            store=self.store,
            position_ms=position_ms,
            safe_fallback_text=minimal_safe,
            future_terms=future_terms,
            events=events,
        )

    async def recap(self, req: RecapRequest) -> RecapResponse:
        """生成严格受当前播放进度约束的无剧透前情提要（Recap）。"""
        start = time.perf_counter()
        meta = self.store.get_pack_meta(req.pack_id)
        safe_to = max(1, min(req.to_ep, meta.total_episodes))
        safe_from = max(1, min(req.from_ep, safe_to))

        key_facts = self.store.get_facts_in_range(req.pack_id, safe_from, safe_to, req.position_ms)
        snap = self.store.get_graph_snapshot(req.pack_id, safe_to, req.position_ms)
        active_characters = snap.nodes
        open_fs = (
            [fs for fs in snap.foreshadowings if fs.status == "open"]
            if req.include_open_foreshadowings
            else []
        )

        # 离线结构化前情提要（作为基准与护栏兜底）
        range_label = f"第 {safe_to} 集" if safe_from == safe_to else f"第 {safe_from}～{safe_to} 集"
        if req.position_ms is not None:
            range_label += f"（截至本集 {req.position_ms / 1000:.1f} 秒）"
        offline_lines = [f"《{meta.title}》{range_label}无剧透前情提要："]
        if active_characters:
            offline_lines.append("【当前已登场角色】")
            for ch in active_characters[:6]:
                offline_lines.append(f"- {ch.name}" + (f"：{ch.summary}" if ch.summary else ""))
        if key_facts:
            offline_lines.append("【核心已发生剧情】")
            for f in key_facts[-8:]:
                offline_lines.append(f"- [EP{f.revealed_at_ep:02d}] {f.summary}")
        else:
            offline_lines.append("【核心已发生剧情】\n- 当前选定区间内暂无已解锁事实记录。")
        if open_fs:
            offline_lines.append("【当前待解伏笔（未揭晓真相已锁定）】")
            for fs in open_fs[:4]:
                offline_lines.append(f"- {fs.title}：{fs.planted_desc}")
        safe_offline = "\n".join(offline_lines)

        # 一次性预载未来词条与事件，统一供离线安全摘要及远端模型护栏复用
        future_terms = self.store.get_future_spoiler_terms(req.pack_id, safe_to, req.position_ms)
        events = self.store.get_events(req.pack_id)
        audited_offline, offline_report = self._build_audited_offline_recap(
            pack_id=req.pack_id,
            safe_to=safe_to,
            position_ms=req.position_ms,
            range_label=range_label,
            meta_title=meta.title,
            safe_offline=safe_offline,
            key_facts=key_facts,
            active_characters=active_characters,
            open_fs=open_fs,
            future_terms=future_terms,
            events=events,
        )

        mode, _base, key, _mdl = self.llm._resolve_runtime(req.runtime_llm)
        use_remote = self.llm.is_remote_configured(mode, _base, key)
        if use_remote:
            masker = EntityMasker(nodes=active_characters, show_titles=[meta.title, *meta.aliases])
            masked_facts = "\n".join(
                f"- [EP{f.revealed_at_ep:02d}] {masker.mask(f.summary)}" for f in key_facts[-10:]
            ) or "- 暂无"
            masked_fs = "\n".join(
                f"- {masker.mask(fs.title)}：{masker.mask(fs.planted_desc)}" for fs in open_fs[:4]
            ) or "- 暂无"
            sys_prompt = (
                f"你是一个严禁剧透的动漫伴看助手，请严格基于提供的第 1～{safe_to} 集已解锁事实撰写一段简明连贯的前情提要。"
                "严禁补充任何外部记忆、未来身份或未回收伏笔答案，并原样保留所有 [CHAR_XX] 占位符。"
            )
            usr_prompt = f"作品：第 {safe_from}～{safe_to} 集\n已解锁事件：\n{masked_facts}\n待解伏笔：\n{masked_fs}"
            raw = await self.llm.generate(
                system_prompt=sys_prompt,
                user_prompt=usr_prompt,
                episode=safe_to,
                facts=key_facts[-6:],
                masked_query="前情提要",
                entity_summary_lines=[masker.mask(f"{c.name}：{c.summary}") for c in active_characters[:4] if c.summary],
                runtime_llm=req.runtime_llm,
            )
            candidate_summary = masker.unmask(raw)
            final_summary, report = self.guardrail.audit(
                answer=candidate_summary,
                pack_id=req.pack_id,
                episode=safe_to,
                store=self.store,
                position_ms=req.position_ms,
                safe_fallback_text=audited_offline,
                future_terms=future_terms,
                events=events,
            )
        else:
            final_summary = audited_offline
            report = offline_report
        if not report.passed:
            report = report.model_copy(
                update={"violations": ["检测到未解锁的剧情信息"], "original_leaked_preview": None}
            )

        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
        return RecapResponse(
            pack_id=req.pack_id,
            title=meta.title,
            from_ep=safe_from,
            to_ep=safe_to,
            position_ms=req.position_ms,
            summary=final_summary,
            key_facts=key_facts,
            active_characters=active_characters,
            open_foreshadowings=open_fs,
            guardrail_report=report,
            latency_ms=elapsed_ms,
        )
