"""时间版本化知识图谱与剧情事实 SQLite 存储引擎。"""

from __future__ import annotations

import hashlib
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
    PlotEvent,
    RetrievedFactItem,
    SpoilerPack,
    SpoilerTerm,
    moment,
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

    def __init__(self, db_path: str | Path, embedder=None) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._local_embedder = LocalSemanticEmbedder()
        self._embedder = embedder or self._local_embedder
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

                CREATE TABLE IF NOT EXISTS plot_events (
                    pack_id TEXT PRIMARY KEY REFERENCES packs(pack_id) ON DELETE CASCADE,
                    events_json TEXT NOT NULL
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

                CREATE TABLE IF NOT EXISTS fact_embeddings (
                    pack_id TEXT NOT NULL,
                    fact_id TEXT NOT NULL,
                    model_key TEXT NOT NULL,
                    dim INTEGER NOT NULL,
                    text_sha256 TEXT NOT NULL,
                    vec_blob BLOB NOT NULL,
                    PRIMARY KEY (pack_id, fact_id, model_key),
                    FOREIGN KEY (pack_id) REFERENCES packs(pack_id) ON DELETE CASCADE
                );
                """
            )

            # 旧版数据库原地升级，NULL 时刻表示整集结束。
            for table, columns in {
                "entities": {"revealed_at_ms": "INTEGER"},
                "entity_profiles": {"revealed_at_ms": "INTEGER"},
                "spoiler_lexicon": {"revealed_at_ms": "INTEGER"},
                "facts": {"revealed_at_ms": "INTEGER", "evidence_json": "TEXT"},
                "edges": {"valid_from_ms": "INTEGER"},
                "foreshadowings": {"planted_ms": "INTEGER", "resolved_ms": "INTEGER"},
            }.items():
                existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
                for name, kind in columns.items():
                    if name not in existing:
                        conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")

    def ingest_pack(self, pack: SpoilerPack) -> None:
        """幂等导入或更新一部番剧的时间切片知识包。"""
        from spoiler_lock.builder.pack_builder import AntiSpoilerPackAuditor

        pack, _ = AntiSpoilerPackAuditor().audit_and_clean(pack.model_copy(deep=True))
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

            if pack.events:
                conn.execute("INSERT INTO plot_events VALUES (?, ?)", (
                    pack.pack_id, json.dumps([e.model_dump() for e in pack.events], ensure_ascii=False)))

            for entity in pack.entities:
                aliases_payload = [a.model_dump() for a in entity.aliases]
                conn.execute(
                    """
                    INSERT INTO entities (pack_id, entity_id, name, role_type, revealed_at_ep, aliases_json, revealed_at_ms)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        pack.pack_id,
                        entity.id,
                        entity.name,
                        entity.role_type,
                        entity.revealed_at_ep,
                        json.dumps(aliases_payload, ensure_ascii=False),
                        entity.revealed_at_ms,
                    ),
                )
                for prof in entity.profiles:
                    conn.execute(
                        """
                        INSERT INTO entity_profiles (pack_id, entity_id, revealed_at_ep, summary, revealed_at_ms)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (pack.pack_id, entity.id, prof.revealed_at_ep, prof.summary, prof.revealed_at_ms),
                    )

            for edge in pack.edges:
                conn.execute(
                    """
                    INSERT INTO edges (pack_id, edge_id, source, target, relation, valid_from_ep, valid_to_ep, evidence, valid_from_ms)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                        edge.valid_from_ms,
                    ),
                )

            for fact in pack.facts:
                conn.execute(
                    """
                    INSERT INTO facts (pack_id, fact_id, revealed_at_ep, entity_ids_json, tags_json, summary, revealed_at_ms, evidence_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        pack.pack_id,
                        fact.id,
                        fact.revealed_at_ep,
                        json.dumps(fact.entity_ids, ensure_ascii=False),
                        json.dumps(fact.tags, ensure_ascii=False),
                        fact.summary,
                        fact.revealed_at_ms,
                        fact.evidence.model_dump_json() if fact.evidence else None,
                    ),
                )

            for fs in pack.foreshadowings:
                conn.execute(
                    """
                    INSERT INTO foreshadowings (pack_id, fs_id, title, planted_ep, resolved_ep, planted_desc, resolved_desc, planted_ms, resolved_ms)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        pack.pack_id,
                        fs.id,
                        fs.title,
                        fs.planted_ep,
                        fs.resolved_ep,
                        fs.planted_desc,
                        fs.resolved_desc,
                        fs.planted_ms, fs.resolved_ms,
                    ),
                )

            for term in pack.spoiler_lexicon:
                conn.execute(
                    """
                    INSERT INTO spoiler_lexicon (pack_id, term, revealed_at_ep, category, entity_id, revealed_at_ms)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        pack.pack_id,
                        term.term,
                        term.revealed_at_ep,
                        term.category,
                        term.entity_id,
                        term.revealed_at_ms,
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

    def get_revealed_entities(self, pack_id: str, episode: int, position_ms: int | None = None) -> list[GraphNodeView]:
        """获取截至指定集数已登场的所有实体，并仅返回已揭晓别名与最新阶段简介。"""
        with self._connect() as conn:
            entity_rows = conn.execute(
                """
                SELECT * FROM entities
                WHERE pack_id = ? AND (revealed_at_ep, COALESCE(revealed_at_ms, 2147483648)) <= (?, ?)
                ORDER BY revealed_at_ep ASC, entity_id ASC
                """,
                (pack_id, *moment(episode, position_ms)),
            ).fetchall()

            nodes: list[GraphNodeView] = []
            for row in entity_rows:
                raw_aliases = json.loads(row["aliases_json"])
                revealed_aliases = [
                    a["alias"] for a in raw_aliases if moment(a["revealed_at_ep"], a.get("revealed_at_ms")) <= moment(episode, position_ms)
                ]
                prof_row = conn.execute(
                    """
                    SELECT summary FROM entity_profiles
                    WHERE pack_id = ? AND entity_id = ? AND (revealed_at_ep, COALESCE(revealed_at_ms, 2147483648)) <= (?, ?)
                    ORDER BY revealed_at_ep DESC, COALESCE(revealed_at_ms, 2147483648) DESC, id DESC
                    LIMIT 1
                    """,
                    (pack_id, row["entity_id"], *moment(episode, position_ms)),
                ).fetchone()
                nodes.append(
                    GraphNodeView(
                        id=row["entity_id"],
                        name=row["name"],
                        revealed_at_ms=row["revealed_at_ms"],
                        role_type=row["role_type"],
                        revealed_at_ep=row["revealed_at_ep"],
                        aliases=revealed_aliases,
                        summary=prof_row["summary"] if prof_row else "",
                    )
                )
        return nodes

    def get_graph_snapshot(self, pack_id: str, episode: int, position_ms: int | None = None) -> GraphSnapshot:
        """获取指定集数进度的动态知识图谱与伏笔状态快照。"""
        meta = self.get_pack_meta(pack_id)
        safe_ep = max(1, min(episode, meta.total_episodes))
        nodes = self.get_revealed_entities(pack_id, safe_ep, position_ms)
        visible_ids = {n.id for n in nodes}

        with self._connect() as conn:
            edge_rows = conn.execute(
                """
                SELECT * FROM edges
                WHERE pack_id = ?
                  AND (valid_from_ep, COALESCE(valid_from_ms, 2147483648)) <= (?, ?)
                  AND (valid_to_ep IS NULL OR valid_to_ep >= ?)
                ORDER BY valid_from_ep ASC, edge_id ASC
                """,
                (pack_id, *moment(safe_ep, position_ms), safe_ep),
            ).fetchall()

            fs_rows = conn.execute(
                """
                SELECT * FROM foreshadowings
                WHERE pack_id = ? AND (planted_ep, COALESCE(planted_ms, 2147483648)) <= (?, ?)
                ORDER BY planted_ep ASC, fs_id ASC
                """,
                (pack_id, *moment(safe_ep, position_ms)),
            ).fetchall()

        edges = [
            GraphEdgeView(
                id=r["edge_id"],
                source=r["source"],
                target=r["target"],
                relation=r["relation"],
                valid_from_ms=r["valid_from_ms"],
                valid_from_ep=r["valid_from_ep"],
                evidence=r["evidence"],
            )
            for r in edge_rows
            if r["source"] in visible_ids and r["target"] in visible_ids
        ]

        foreshadowings: list[ForeshadowingView] = []
        for r in fs_rows:
            is_resolved = moment(r["resolved_ep"], r["resolved_ms"]) <= moment(safe_ep, position_ms)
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
            position_ms=position_ms,
            total_episodes=meta.total_episodes,
            nodes=nodes,
            edges=edges,
            foreshadowings=foreshadowings,
        )

    def identify_query_entities(self, pack_id: str, episode: int, query: str, position_ms: int | None = None) -> list[str]:
        """根据当前集数已揭晓的名称/别名，识别提问中指代的标准实体 ID。"""
        q_lower = query.lower()
        nodes = self.get_revealed_entities(pack_id, episode, position_ms)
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
        position_ms: int | None = None,
    ) -> list[RetrievedFactItem]:
        """严格物理时间切片混合检索（Sparse BM25 + Dense 语义向量 + RRF 融合）。"""
        meta = self.get_pack_meta(pack_id)
        safe_ep = max(1, min(episode, meta.total_episodes))
        query_entities = set(self.identify_query_entities(pack_id, safe_ep, query, position_ms))

        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM facts
                WHERE pack_id = ? AND (revealed_at_ep, COALESCE(revealed_at_ms, 2147483648)) <= (?, ?)
                ORDER BY revealed_at_ep ASC, fact_id ASC
                """,
                (pack_id, *moment(safe_ep, position_ms)),
            ).fetchall()

        if not rows:
            return []

        q_tokens = _extract_cjk_ngrams(query)
        q_counter = Counter(q_tokens)
        q_vec = self._embedder.embed(query) if mode == "hybrid" else None
        used_dense_remote = (
            q_vec is not None
            and getattr(self._embedder, "model_key", "local_hash_128") != "local_hash_128"
            and not getattr(self._embedder, "using_fallback", False)
        )
        active_embedder = self._local_embedder if (q_vec is not None and getattr(self._embedder, "using_fallback", False)) else self._embedder
        model_key = getattr(active_embedder, "model_key", "local_hash_128")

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

        doc_vecs: dict[str, np.ndarray] = {}
        if q_vec is not None and docs:
            hashes = {
                row["fact_id"]: hashlib.sha256(full_text.encode("utf-8")).hexdigest()
                for row, *_rest, full_text in docs
            }
            with self._connect() as conn:
                cached_rows = conn.execute(
                    "SELECT fact_id, dim, text_sha256, vec_blob FROM fact_embeddings WHERE pack_id = ? AND model_key = ?",
                    (pack_id, model_key),
                ).fetchall()
                cached_map = {r["fact_id"]: r for r in cached_rows}
                missing: list[tuple[str, str]] = []
                for row, *_rest, full_text in docs:
                    fid = row["fact_id"]
                    c = cached_map.get(fid)
                    if c and c["text_sha256"] == hashes[fid] and c["dim"] == q_vec.shape[0]:
                        doc_vecs[fid] = np.frombuffer(c["vec_blob"], dtype=np.float32)
                    else:
                        missing.append((fid, full_text))

                if missing:
                    missing_texts = [t for _, t in missing]
                    computed = (
                        active_embedder.embed_batch(missing_texts)
                        if hasattr(active_embedder, "embed_batch")
                        else [active_embedder.embed(t) for t in missing_texts]
                    )
                    if getattr(active_embedder, "using_fallback", False):
                        used_dense_remote = False
                        q_vec = self._local_embedder.embed(query)
                        doc_vecs.clear()
                        model_key = self._local_embedder.model_key
                        computed = self._local_embedder.embed_batch([t for _, _, _, _, t in docs])
                        missing = [(r["fact_id"], t) for r, *_rest, t in docs]
                    for (fid, full_text), d_vec in zip(missing, computed, strict=True):
                        arr = np.asarray(d_vec, dtype=np.float32)
                        doc_vecs[fid] = arr
                        conn.execute(
                            """
                            INSERT OR REPLACE INTO fact_embeddings (pack_id, fact_id, model_key, dim, text_sha256, vec_blob)
                            VALUES (?, ?, ?, ?, ?, ?)
                            """,
                            (pack_id, fid, model_key, int(arr.shape[0]), hashes[fid], arr.tobytes()),
                        )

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

            if q_vec is not None and fid in doc_vecs and doc_vecs[fid].shape == q_vec.shape:
                dense_map[fid] = float(np.dot(q_vec, doc_vecs[fid]))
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
                    revealed_at_ms=meta_by_id[fid][0]["revealed_at_ms"],
                    evidence=json.loads(meta_by_id[fid][0]["evidence_json"] or "null"),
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
        # 结合 Sparse BM25 实体加权与 Dense 概念向量相似度执行 RRF 融合
        rrf_scores: dict[str, float] = {}
        for rank, fid in enumerate(sparse_rank, start=1):
            w = 1.25 if sparse_map[fid] > 1.5 else 0.75
            rrf_scores[fid] = rrf_scores.get(fid, 0.0) + w / (60 + rank)
        for rank, fid in enumerate(dense_rank, start=1):
            w = 1.25 if dense_map[fid] > 0.2 else 0.6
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
                revealed_at_ms=meta_by_id[fid][0]["revealed_at_ms"],
                evidence=json.loads(meta_by_id[fid][0]["evidence_json"] or "null"),
                score=round(rrf_scores[fid], 6),
                matched_entities=meta_by_id[fid][1],
                retrieval_mode="hybrid_rrf_dense" if used_dense_remote else "hybrid_rrf",
                sparse_score=round(sparse_map[fid], 4),
                dense_score=round(dense_map[fid], 4),
            )
            for fid in ordered_ids[:top_k]
        ]

    def get_facts_in_range(
        self,
        pack_id: str,
        from_ep: int,
        to_ep: int,
        position_ms: int | None = None,
    ) -> list[RetrievedFactItem]:
        """按严格集数/毫秒区间获取已解锁事实，供无剧透前情提要（Recap）使用。"""
        meta = self.get_pack_meta(pack_id)
        safe_to = max(1, min(to_ep, meta.total_episodes))
        safe_from = max(1, min(from_ep, safe_to))
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM facts
                WHERE pack_id = ?
                  AND revealed_at_ep >= ?
                  AND (revealed_at_ep, COALESCE(revealed_at_ms, 2147483648)) <= (?, ?)
                ORDER BY revealed_at_ep ASC, COALESCE(revealed_at_ms, 2147483648) ASC, fact_id ASC
                """,
                (pack_id, safe_from, *moment(safe_to, position_ms)),
            ).fetchall()
        return [
            RetrievedFactItem(
                id=row["fact_id"],
                revealed_at_ep=row["revealed_at_ep"],
                summary=row["summary"],
                revealed_at_ms=row["revealed_at_ms"],
                evidence=json.loads(row["evidence_json"] or "null"),
                score=1.0,
                matched_entities=json.loads(row["entity_ids_json"]),
                retrieval_mode="recap_slice",
            )
            for row in rows
        ]

    def get_timed_scenes(self, pack_id: str, episode: int) -> list[tuple[int, str, list[str]]]:
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT revealed_at_ms, summary, entity_ids_json FROM facts
                   WHERE pack_id = ? AND revealed_at_ep = ? AND revealed_at_ms IS NOT NULL""",
                (pack_id, episode),
            )
            return [(row[0], row[1], json.loads(row[2])) for row in rows]

    def get_events(self, pack_id: str) -> list[PlotEvent]:
        with self._connect() as conn:
            row = conn.execute("SELECT events_json FROM plot_events WHERE pack_id=?", (pack_id,)).fetchone()
        return [PlotEvent.model_validate(e) for e in json.loads(row[0])] if row else []

    def get_future_spoiler_terms(self, pack_id: str, episode: int, position_ms: int | None = None) -> list[SpoilerTerm]:
        """获取在当前集数之后（revealed_at_ep > episode）才首次揭晓的剧透词与未来别名。"""
        cutoff = moment(episode, position_ms)
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT term, revealed_at_ep, revealed_at_ms, category, entity_id
                   FROM spoiler_lexicon WHERE pack_id = ?
                   AND (revealed_at_ep, COALESCE(revealed_at_ms, 2147483648)) > (?, ?)""",
                (pack_id, *cutoff),
            )
            terms = [SpoilerTerm(**dict(row)) for row in rows]
            for row in conn.execute("SELECT * FROM entities WHERE pack_id = ?", (pack_id,)):
                if moment(row["revealed_at_ep"], row["revealed_at_ms"]) > cutoff:
                    terms.append(SpoilerTerm(
                        term=row["name"], revealed_at_ep=row["revealed_at_ep"],
                        revealed_at_ms=row["revealed_at_ms"], category="future_entity", entity_id=row["entity_id"],
                    ))
                for alias in json.loads(row["aliases_json"]):
                    if moment(alias["revealed_at_ep"], alias.get("revealed_at_ms")) > cutoff:
                        terms.append(SpoilerTerm(
                            term=alias["alias"], revealed_at_ep=alias["revealed_at_ep"],
                            revealed_at_ms=alias.get("revealed_at_ms"), category="future_alias", entity_id=row["entity_id"],
                        ))
        return terms

    def get_pack_titles(self, pack_id: str) -> Iterable[str]:
        """返回番剧主标题及所有别名，供实体盲化使用。"""
        meta = self.get_pack_meta(pack_id)
        return [meta.title, *meta.aliases]

    def get_stats_summary(self) -> dict[str, int]:
        """返回当前知识库核心规模汇总指标（单次只读查询）。"""
        with self._connect() as conn:
            pack_count = conn.execute("SELECT COUNT(*) FROM packs").fetchone()[0]
            total_entities = conn.execute("SELECT COUNT(*) FROM entities").fetchone()[0]
            total_facts = conn.execute("SELECT COUNT(*) FROM facts").fetchone()[0]
            total_foreshadowings = conn.execute("SELECT COUNT(*) FROM foreshadowings").fetchone()[0]
        return {
            "pack_count": int(pack_count),
            "total_entities": int(total_entities),
            "total_facts": int(total_facts),
            "total_foreshadowings": int(total_foreshadowings),
        }
