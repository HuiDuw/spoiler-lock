"""时间版本化知识图谱与剧情事实 SQLite 存储引擎。"""

from __future__ import annotations

import json
import math
import re
import sqlite3
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from typing import Iterable, Iterator, Literal

import numpy as np

from spoiler_lock.schemas import (
    ForeshadowingView,
    GraphEdgeView,
    GraphNodeView,
    GraphSnapshot,
    PackSummary,
    RetrievedFactItem,
    SpoilerPack,
    SpoilerTerm,
)
from spoiler_lock.store.hybrid_retriever import (
    LocalSemanticEmbedder,
    reciprocal_rank_fusion,
)

_TOKEN_CLEAN_RE = re.compile(r"[^\w\u4e00-\u9fff]+")


def _extract_cjk_ngrams(text: str) -> list[str]:
    """针对中文/英文混合文本提取词元与字符 2-gram/3-gram，规避 SQLite FTS5 中文不分词问题。"""
    cleaned = _TOKEN_CLEAN_RE.sub(" ", text.lower()).strip()
    if not cleaned:
        return []
    tokens: list[str] = []
    for chunk in cleaned.split():
        if re.fullmatch(r"[a-z0-9_]+", chunk):
            tokens.append(chunk)
        else:
            # 保留完整块及 2-gram / 3-gram 滑窗，兼顾短词与长词匹配
            if len(chunk) >= 2:
                tokens.append(chunk)
            for i in range(len(chunk)):
                tokens.append(chunk[i])
                if i + 2 <= len(chunk):
                    tokens.append(chunk[i : i + 2])
                if i + 3 <= len(chunk):
                    tokens.append(chunk[i : i + 3])
    return tokens


class TemporalStore:
    """基于 SQLite 的严格时间切片知识库。

    所有检索、图谱与伏笔查询均在数据库/物理过滤层强制执行 `revealed_at_ep <= current_ep`，
    确保未来集数数据无法进入推理上下文。
    """

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._embedder = LocalSemanticEmbedder()
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """创建数据库连接并在上下文结束时自动提交/回滚且关闭文件句柄。"""
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        """初始化 SQLite 表结构与索引。"""
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS packs (
                    pack_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    aliases_json TEXT NOT NULL,
                    total_episodes INTEGER NOT NULL,
                    description TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS entities (
                    pack_id TEXT NOT NULL,
                    entity_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    role_type TEXT NOT NULL,
                    revealed_at_ep INTEGER NOT NULL,
                    aliases_json TEXT NOT NULL,
                    PRIMARY KEY (pack_id, entity_id),
                    FOREIGN KEY (pack_id) REFERENCES packs(pack_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS entity_profiles (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    pack_id TEXT NOT NULL,
                    entity_id TEXT NOT NULL,
                    revealed_at_ep INTEGER NOT NULL,
                    summary TEXT NOT NULL,
                    FOREIGN KEY (pack_id, entity_id) REFERENCES entities(pack_id, entity_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS edges (
                    pack_id TEXT NOT NULL,
                    edge_id TEXT NOT NULL,
                    source TEXT NOT NULL,
                    target TEXT NOT NULL,
                    relation TEXT NOT NULL,
                    valid_from_ep INTEGER NOT NULL,
                    valid_to_ep INTEGER,
                    evidence TEXT NOT NULL,
                    PRIMARY KEY (pack_id, edge_id),
                    FOREIGN KEY (pack_id) REFERENCES packs(pack_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS facts (
                    pack_id TEXT NOT NULL,
                    fact_id TEXT NOT NULL,
                    revealed_at_ep INTEGER NOT NULL,
                    entity_ids_json TEXT NOT NULL,
                    tags_json TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    PRIMARY KEY (pack_id, fact_id),
                    FOREIGN KEY (pack_id) REFERENCES packs(pack_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS foreshadowings (
                    pack_id TEXT NOT NULL,
                    fs_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    planted_ep INTEGER NOT NULL,
                    resolved_ep INTEGER NOT NULL,
                    planted_desc TEXT NOT NULL,
                    resolved_desc TEXT NOT NULL,
                    PRIMARY KEY (pack_id, fs_id),
                    FOREIGN KEY (pack_id) REFERENCES packs(pack_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS spoiler_lexicon (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    pack_id TEXT NOT NULL,
                    term TEXT NOT NULL,
                    revealed_at_ep INTEGER NOT NULL,
                    category TEXT NOT NULL,
                    entity_id TEXT,
                    FOREIGN KEY (pack_id) REFERENCES packs(pack_id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_facts_ep ON facts(pack_id, revealed_at_ep);
                CREATE INDEX IF NOT EXISTS idx_edges_ep ON edges(pack_id, valid_from_ep, valid_to_ep);
                CREATE INDEX IF NOT EXISTS idx_lexicon_ep ON spoiler_lexicon(pack_id, revealed_at_ep);
                """
            )

    def ingest_pack(self, pack: SpoilerPack) -> None:
        """幂等导入或更新一部番剧的时间切片知识包。"""
        with self._connect() as conn:
            conn.execute("DELETE FROM packs WHERE pack_id = ?", (pack.pack_id,))
            conn.execute(
                """
                INSERT INTO packs (pack_id, title, aliases_json, total_episodes, description)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    pack.pack_id,
                    pack.title,
                    json.dumps(pack.aliases, ensure_ascii=False),
                    pack.total_episodes,
                    pack.description,
                ),
            )

            for entity in pack.entities:
                aliases_payload = [a.model_dump() for a in entity.aliases]
                conn.execute(
                    """
                    INSERT INTO entities (pack_id, entity_id, name, role_type, revealed_at_ep, aliases_json)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        pack.pack_id,
                        entity.id,
                        entity.name,
                        entity.role_type,
                        entity.revealed_at_ep,
                        json.dumps(aliases_payload, ensure_ascii=False),
                    ),
                )
                for prof in entity.profiles:
                    conn.execute(
                        """
                        INSERT INTO entity_profiles (pack_id, entity_id, revealed_at_ep, summary)
                        VALUES (?, ?, ?, ?)
                        """,
                        (pack.pack_id, entity.id, prof.revealed_at_ep, prof.summary),
                    )

            for edge in pack.edges:
                conn.execute(
                    """
                    INSERT INTO edges (pack_id, edge_id, source, target, relation, valid_from_ep, valid_to_ep, evidence)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        pack.pack_id,
                        edge.id,
                        edge.source,
                        edge.target,
                        edge.relation,
                        edge.valid_from_ep,
                        edge.valid_to_ep,
                        edge.evidence,
                    ),
                )

            for fact in pack.facts:
                conn.execute(
                    """
                    INSERT INTO facts (pack_id, fact_id, revealed_at_ep, entity_ids_json, tags_json, summary)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        pack.pack_id,
                        fact.id,
                        fact.revealed_at_ep,
                        json.dumps(fact.entity_ids, ensure_ascii=False),
                        json.dumps(fact.tags, ensure_ascii=False),
                        fact.summary,
                    ),
                )

            for fs in pack.foreshadowings:
                conn.execute(
                    """
                    INSERT INTO foreshadowings (pack_id, fs_id, title, planted_ep, resolved_ep, planted_desc, resolved_desc)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        pack.pack_id,
                        fs.id,
                        fs.title,
                        fs.planted_ep,
                        fs.resolved_ep,
                        fs.planted_desc,
                        fs.resolved_desc,
                    ),
                )

            for term in pack.spoiler_lexicon:
                conn.execute(
                    """
                    INSERT INTO spoiler_lexicon (pack_id, term, revealed_at_ep, category, entity_id)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        pack.pack_id,
                        term.term,
                        term.revealed_at_ep,
                        term.category,
                        term.entity_id,
                    ),
                )

    def ingest_from_dir(self, packs_dir: str | Path) -> int:
        """扫描目录内所有 JSON 知识包并写入 SQLite，返回导入数量。"""
        path = Path(packs_dir)
        if not path.exists():
            return 0
        count = 0
        for json_file in sorted(path.glob("*.json")):
            data = json.loads(json_file.read_text(encoding="utf-8"))
            pack = SpoilerPack.model_validate(data)
            self.ingest_pack(pack)
            count += 1
        return count

    def list_packs(self) -> list[PackSummary]:
        """列出当前数据库中的所有可用番剧知识包。"""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT p.*,
                       (SELECT COUNT(*) FROM entities e WHERE e.pack_id = p.pack_id) AS entity_count,
                       (SELECT COUNT(*) FROM facts f WHERE f.pack_id = p.pack_id) AS fact_count
                FROM packs p
                ORDER BY p.pack_id
                """
            ).fetchall()
        return [
            PackSummary(
                pack_id=r["pack_id"],
                title=r["title"],
                aliases=json.loads(r["aliases_json"]),
                total_episodes=r["total_episodes"],
                description=r["description"],
                entity_count=r["entity_count"],
                fact_count=r["fact_count"],
            )
            for r in rows
        ]

    def get_pack_meta(self, pack_id: str) -> PackSummary:
        """获取指定知识包元数据，不存在时抛出 ValueError。"""
        for p in self.list_packs():
            if p.pack_id == pack_id:
                return p
        raise ValueError(f"未找到知识包: {pack_id}")

    def get_revealed_entities(self, pack_id: str, episode: int) -> list[GraphNodeView]:
        """获取截至指定集数已登场的所有实体，并仅返回已揭晓别名与最新阶段简介。"""
        with self._connect() as conn:
            entity_rows = conn.execute(
                """
                SELECT * FROM entities
                WHERE pack_id = ? AND revealed_at_ep <= ?
                ORDER BY revealed_at_ep ASC, entity_id ASC
                """,
                (pack_id, episode),
            ).fetchall()

            nodes: list[GraphNodeView] = []
            for row in entity_rows:
                raw_aliases = json.loads(row["aliases_json"])
                revealed_aliases = [
                    a["alias"] for a in raw_aliases if a["revealed_at_ep"] <= episode
                ]
                prof_row = conn.execute(
                    """
                    SELECT summary FROM entity_profiles
                    WHERE pack_id = ? AND entity_id = ? AND revealed_at_ep <= ?
                    ORDER BY revealed_at_ep DESC
                    LIMIT 1
                    """,
                    (pack_id, row["entity_id"], episode),
                ).fetchone()
                nodes.append(
                    GraphNodeView(
                        id=row["entity_id"],
                        name=row["name"],
                        role_type=row["role_type"],
                        revealed_at_ep=row["revealed_at_ep"],
                        aliases=revealed_aliases,
                        summary=prof_row["summary"] if prof_row else "",
                    )
                )
        return nodes

    def get_graph_snapshot(self, pack_id: str, episode: int) -> GraphSnapshot:
        """获取指定集数进度的动态知识图谱与伏笔状态快照。"""
        meta = self.get_pack_meta(pack_id)
        safe_ep = max(1, min(episode, meta.total_episodes))
        nodes = self.get_revealed_entities(pack_id, safe_ep)
        visible_ids = {n.id for n in nodes}

        with self._connect() as conn:
            edge_rows = conn.execute(
                """
                SELECT * FROM edges
                WHERE pack_id = ?
                  AND valid_from_ep <= ?
                  AND (valid_to_ep IS NULL OR valid_to_ep >= ?)
                ORDER BY valid_from_ep ASC, edge_id ASC
                """,
                (pack_id, safe_ep, safe_ep),
            ).fetchall()

            fs_rows = conn.execute(
                """
                SELECT * FROM foreshadowings
                WHERE pack_id = ? AND planted_ep <= ?
                ORDER BY planted_ep ASC, fs_id ASC
                """,
                (pack_id, safe_ep),
            ).fetchall()

        edges = [
            GraphEdgeView(
                id=r["edge_id"],
                source=r["source"],
                target=r["target"],
                relation=r["relation"],
                valid_from_ep=r["valid_from_ep"],
                evidence=r["evidence"],
            )
            for r in edge_rows
            if r["source"] in visible_ids and r["target"] in visible_ids
        ]

        foreshadowings: list[ForeshadowingView] = []
        for r in fs_rows:
            is_resolved = r["resolved_ep"] <= safe_ep
            foreshadowings.append(
                ForeshadowingView(
                    id=r["fs_id"],
                    title=r["title"],
                    planted_ep=r["planted_ep"],
                    status="resolved" if is_resolved else "open",
                    planted_desc=r["planted_desc"],
                    # 未回收的伏笔严禁将 resolved_ep / resolved_desc 暴露给前端或上下文
                    resolved_ep=r["resolved_ep"] if is_resolved else None,
                    resolved_desc=r["resolved_desc"] if is_resolved else None,
                )
            )

        return GraphSnapshot(
            pack_id=meta.pack_id,
            title=meta.title,
            episode=safe_ep,
            total_episodes=meta.total_episodes,
            nodes=nodes,
            edges=edges,
            foreshadowings=foreshadowings,
        )

    def identify_query_entities(self, pack_id: str, episode: int, query: str) -> list[str]:
        """根据当前集数已揭晓的名称/别名，识别提问中指代的标准实体 ID。"""
        q_lower = query.lower()
        nodes = self.get_revealed_entities(pack_id, episode)
        matched: list[str] = []
        for node in nodes:
            candidates = [node.name, *node.aliases]
            if any(c.lower() in q_lower for c in candidates if c):
                matched.append(node.id)
        return matched

    def search_facts(
        self,
        pack_id: str,
        episode: int,
        query: str,
        top_k: int = 6,
        mode: Literal["hybrid", "sparse_only"] = "hybrid",
    ) -> list[RetrievedFactItem]:
        """严格物理时间切片混合检索（Sparse BM25 + Dense 语义向量 + RRF 融合）。"""
        meta = self.get_pack_meta(pack_id)
        safe_ep = max(1, min(episode, meta.total_episodes))
        query_entities = set(self.identify_query_entities(pack_id, safe_ep, query))

        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM facts
                WHERE pack_id = ? AND revealed_at_ep <= ?
                ORDER BY revealed_at_ep ASC, fact_id ASC
                """,
                (pack_id, safe_ep),
            ).fetchall()

        if not rows:
            return []

        q_tokens = _extract_cjk_ngrams(query)
        q_counter = Counter(q_tokens)
        q_vec = self._embedder.embed(query) if mode == "hybrid" else None

        docs: list[tuple[sqlite3.Row, list[str], list[str], list[str], str]] = []
        df: Counter[str] = Counter()
        for row in rows:
            entity_ids: list[str] = json.loads(row["entity_ids_json"])
            tags: list[str] = json.loads(row["tags_json"])
            full_text = f"{row['summary']} {' '.join(tags)}"
            doc_tokens = _extract_cjk_ngrams(full_text)
            for tok in set(doc_tokens):
                df[tok] += 1
            docs.append((row, entity_ids, tags, doc_tokens, full_text))

        num_docs = len(docs)
        avg_len = sum(len(d[3]) for d in docs) / max(1, num_docs)
        k1 = 1.5
        b = 0.75

        sparse_map: dict[str, float] = {}
        dense_map: dict[str, float] = {}
        meta_by_id: dict[str, tuple[sqlite3.Row, list[str]]] = {}

        for row, entity_ids, _tags, doc_tokens, full_text in docs:
            fid = row["fact_id"]
            doc_counter = Counter(doc_tokens)
            doc_len = max(1, len(doc_tokens))
            bm25 = 0.0
            for tok, q_tf in q_counter.items():
                if tok not in doc_counter:
                    continue
                tf = doc_counter[tok]
                idf = math.log(1.0 + (num_docs - df[tok] + 0.5) / (df[tok] + 0.5))
                denom = tf + k1 * (1.0 - b + b * doc_len / max(1.0, avg_len))
                bm25 += idf * (tf * (k1 + 1.0) / denom) * min(2, q_tf)

            overlap_entities = [eid for eid in entity_ids if eid in query_entities]
            entity_bonus = 4.5 * len(overlap_entities)
            recency_bonus = 0.05 * row["revealed_at_ep"]
            sparse_map[fid] = bm25 + entity_bonus + recency_bonus
            meta_by_id[fid] = (row, overlap_entities)

            if q_vec is not None:
                d_vec = self._embedder.embed(full_text)
                dense_map[fid] = float(np.dot(q_vec, d_vec))
            else:
                dense_map[fid] = 0.0

        if mode == "sparse_only":
            ordered_ids = sorted(
                sparse_map.keys(),
                key=lambda fid: (sparse_map[fid], meta_by_id[fid][0]["revealed_at_ep"]),
                reverse=True,
            )
            return [
                RetrievedFactItem(
                    id=fid,
                    revealed_at_ep=meta_by_id[fid][0]["revealed_at_ep"],
                    summary=meta_by_id[fid][0]["summary"],
                    score=round(sparse_map[fid], 4),
                    matched_entities=meta_by_id[fid][1],
                    retrieval_mode="sparse_bm25",
                    sparse_score=round(sparse_map[fid], 4),
                    dense_score=0.0,
                )
                for fid in ordered_ids[:top_k]
            ]

        sparse_rank = sorted(sparse_map.keys(), key=lambda fid: sparse_map[fid], reverse=True)
        dense_rank = sorted(dense_map.keys(), key=lambda fid: dense_map[fid], reverse=True)
        # 当某一路存在明确高于基线的相关性时给予更高权重（Dense 语义锚点擅长跨词，Sparse 擅长精确实体）
        rrf_scores: dict[str, float] = {}
        for rank, fid in enumerate(sparse_rank, start=1):
            w = 1.0 if sparse_map[fid] > 0.5 else 0.35
            rrf_scores[fid] = rrf_scores.get(fid, 0.0) + w / (60 + rank)
        for rank, fid in enumerate(dense_rank, start=1):
            w = 1.35 if dense_map[fid] > 0.15 else 0.5
            rrf_scores[fid] = rrf_scores.get(fid, 0.0) + w / (60 + rank)

        ordered_ids = sorted(
            rrf_scores.keys(),
            key=lambda fid: (rrf_scores[fid], dense_map[fid], sparse_map[fid]),
            reverse=True,
        )
        return [
            RetrievedFactItem(
                id=fid,
                revealed_at_ep=meta_by_id[fid][0]["revealed_at_ep"],
                summary=meta_by_id[fid][0]["summary"],
                score=round(rrf_scores[fid], 6),
                matched_entities=meta_by_id[fid][1],
                retrieval_mode="hybrid_rrf",
                sparse_score=round(sparse_map[fid], 4),
                dense_score=round(dense_map[fid], 4),
            )
            for fid in ordered_ids[:top_k]
        ]

    def get_future_spoiler_terms(self, pack_id: str, episode: int) -> list[SpoilerTerm]:
        """获取在当前集数之后（revealed_at_ep > episode）才首次揭晓的剧透词与未来别名。"""
        terms: list[SpoilerTerm] = []
        seen: set[str] = set()

        with self._connect() as conn:
            lex_rows = conn.execute(
                """
                SELECT term, revealed_at_ep, category, entity_id
                FROM spoiler_lexicon
                WHERE pack_id = ? AND revealed_at_ep > ?
                ORDER BY revealed_at_ep ASC
                """,
                (pack_id, episode),
            ).fetchall()

            for r in lex_rows:
                t = r["term"]
                if t not in seen:
                    seen.add(t)
                    terms.append(
                        SpoilerTerm(
                            term=t,
                            revealed_at_ep=r["revealed_at_ep"],
                            category=r["category"],
                            entity_id=r["entity_id"],
                        )
                    )

            entity_rows = conn.execute(
                """
                SELECT entity_id, name, revealed_at_ep, aliases_json
                FROM entities
                WHERE pack_id = ?
                """,
                (pack_id,),
            ).fetchall()

            for r in entity_rows:
                if r["revealed_at_ep"] > episode and r["name"] not in seen:
                    seen.add(r["name"])
                    terms.append(
                        SpoilerTerm(
                            term=r["name"],
                            revealed_at_ep=r["revealed_at_ep"],
                            category="future_entity",
                            entity_id=r["entity_id"],
                        )
                    )
                for a in json.loads(r["aliases_json"]):
                    if a["revealed_at_ep"] > episode and a["alias"] not in seen:
                        seen.add(a["alias"])
                        terms.append(
                            SpoilerTerm(
                                term=a["alias"],
                                revealed_at_ep=a["revealed_at_ep"],
                                category="future_alias",
                                entity_id=r["entity_id"],
                            )
                        )

        return terms

    def get_pack_titles(self, pack_id: str) -> Iterable[str]:
        """返回番剧主标题及所有别名，供实体盲化使用。"""
        meta = self.get_pack_meta(pack_id)
        return [meta.title, *meta.aliases]
