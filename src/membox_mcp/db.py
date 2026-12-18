from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import sqlite_vec

from .cache import DEFAULT_CACHE_THRESHOLD, DEFAULT_CACHE_TTL_SECONDS, SemanticCache
from .embeddings import EMBED_DIM, embed_text, serialize_f32

DEFAULT_DB_PATH = Path(os.getenv("MEMBOX_DB_PATH", str(Path.home() / ".membox" / "memory.db")))
DEFAULT_STM_TTL_SECONDS = 3600 * 6  # 6 hours


class MemboxDB:
    """
    Single-file, zero-config 5-tier memory engine:
      - Tier 0: Exact + Semantic TTL Cache (via SemanticCache)
      - Tier 1: Short-Term Memory (STM) scoped by (user_id, session_id) + TTL
      - Tier 2: Factual LTM scoped globally by user_id (overwrite semantics)
      - Tier 3: Episodic LTM scoped globally by user_id + session_id tag (FTS5 + sqlite-vec hybrid RRF)
      - Tier 4: Semantic LTM temporal knowledge graph scoped globally by user_id (valid_from/valid_until)
    """

    def __init__(self, db_path: Path | str = DEFAULT_DB_PATH) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.enable_load_extension(True)
        sqlite_vec.load(self._conn)
        self._conn.enable_load_extension(False)

        self._configure_pragmas()
        self._init_schema()
        self.cache = SemanticCache(self._conn, self._lock)

    def _configure_pragmas(self) -> None:
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA synchronous=NORMAL;")
            self._conn.execute("PRAGMA temp_store=MEMORY;")
            self._conn.execute("PRAGMA foreign_keys=ON;")
            self._conn.commit()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                f"""
                -- Tier 0: Persistent Exact + Semantic Cache
                CREATE TABLE IF NOT EXISTS cache_entries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL,
                    query_hash TEXT NOT NULL,
                    query_text TEXT NOT NULL,
                    response_text TEXT NOT NULL,
                    metadata_json TEXT,
                    created_at REAL NOT NULL,
                    expires_at REAL NOT NULL,
                    hits INTEGER NOT NULL DEFAULT 0,
                    UNIQUE(user_id, query_hash)
                );
                CREATE INDEX IF NOT EXISTS idx_cache_lookup
                    ON cache_entries(user_id, query_hash, expires_at);

                CREATE VIRTUAL TABLE IF NOT EXISTS cache_vec USING vec0(
                    embedding float[{EMBED_DIM}]
                );

                -- Tier 1: Short-Term Memory (session-scoped buffer with TTL)
                CREATE TABLE IF NOT EXISTS stm_entries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    key TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    expires_at REAL NOT NULL,
                    UNIQUE(user_id, session_id, key)
                );
                CREATE INDEX IF NOT EXISTS idx_stm_session
                    ON stm_entries(user_id, session_id, expires_at);

                -- Tier 2: Factual Long-Term Memory (global per user_id)
                CREATE TABLE IF NOT EXISTS factual_memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL,
                    key TEXT NOT NULL,
                    value TEXT NOT NULL,
                    confidence REAL NOT NULL DEFAULT 1.0,
                    tags_json TEXT,
                    updated_at REAL NOT NULL,
                    UNIQUE(user_id, key)
                );
                CREATE INDEX IF NOT EXISTS idx_factual_user
                    ON factual_memories(user_id, key);

                -- Tier 3: Episodic Long-Term Memory (verbatim logs, global per user_id + session_id tag)
                CREATE TABLE IF NOT EXISTS episodic_memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    content TEXT NOT NULL,
                    tags_json TEXT,
                    importance REAL NOT NULL DEFAULT 1.0,
                    created_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_episodic_user
                    ON episodic_memories(user_id, created_at DESC);

                CREATE VIRTUAL TABLE IF NOT EXISTS episodic_fts USING fts5(
                    content,
                    tags,
                    content='',
                    tokenize='porter unicode61'
                );

                CREATE VIRTUAL TABLE IF NOT EXISTS episodic_vec USING vec0(
                    embedding float[{EMBED_DIM}]
                );

                -- Tier 4: Semantic Long-Term Memory (Temporal Knowledge Graph, global per user_id)
                CREATE TABLE IF NOT EXISTS semantic_triples (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    relation TEXT NOT NULL,
                    object TEXT NOT NULL,
                    confidence REAL NOT NULL DEFAULT 1.0,
                    valid_from REAL NOT NULL,
                    valid_until REAL,
                    superseded_by INTEGER
                );
                CREATE INDEX IF NOT EXISTS idx_semantic_active
                    ON semantic_triples(user_id, subject, relation, valid_until);
                """
            )
            self._conn.commit()

    # Tier 0: Cache helpers
    
    def cache_lookup(
        self,
        query: str,
        user_id: str = "default",
        threshold: float = DEFAULT_CACHE_THRESHOLD,
    ) -> Dict[str, Any]:
        return self.cache.lookup(query=query, user_id=user_id, threshold=threshold)

    def cache_store(
        self,
        query: str,
        response: str,
        user_id: str = "default",
        ttl_seconds: int = DEFAULT_CACHE_TTL_SECONDS,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        return self.cache.store(
            query=query,
            response=response,
            user_id=user_id,
            ttl_seconds=ttl_seconds,
            metadata=metadata,
        )

    
    # Tier 1: Short-Term Memory (STM)
    
    def put_stm(
        self,
        content: str,
        key: str,
        user_id: str = "default",
        session_id: str = "default",
        ttl_seconds: int = DEFAULT_STM_TTL_SECONDS,
    ) -> Dict[str, Any]:
        now = time.time()
        expires_at = now + max(1, int(ttl_seconds))
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO stm_entries (user_id, session_id, key, content, created_at, expires_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id, session_id, key) DO UPDATE SET
                    content = excluded.content,
                    created_at = excluded.created_at,
                    expires_at = excluded.expires_at
                """,
                (user_id, session_id, key.strip().lower(), content, now, expires_at),
            )
            self._conn.commit()
        return {
            "tier": "stm",
            "user_id": user_id,
            "session_id": session_id,
            "key": key.strip().lower(),
            "expires_at": expires_at,
        }

    def get_stm(
        self,
        user_id: str = "default",
        session_id: str = "default",
        include_expired: bool = False,
    ) -> List[Dict[str, Any]]:
        now = time.time()
        with self._lock:
            if include_expired:
                rows = self._conn.execute(
                    """
                    SELECT key, content, created_at, expires_at
                    FROM stm_entries
                    WHERE user_id = ? AND session_id = ?
                    ORDER BY created_at DESC
                    """,
                    (user_id, session_id),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    """
                    SELECT key, content, created_at, expires_at
                    FROM stm_entries
                    WHERE user_id = ? AND session_id = ? AND expires_at > ?
                    ORDER BY created_at DESC
                    """,
                    (user_id, session_id, now),
                ).fetchall()
        return [
            {"key": r[0], "content": r[1], "created_at": r[2], "expires_at": r[3]}
            for r in rows
        ]

    
    # Tier 2: Factual LTM (global across all sessions for a user_id)
    
    def put_factual(
        self,
        key: str,
        value: str,
        user_id: str = "default",
        confidence: float = 1.0,
        tags: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        now = time.time()
        norm_key = key.strip().lower()
        tags_json = json.dumps(tags or [])
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO factual_memories (user_id, key, value, confidence, tags_json, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id, key) DO UPDATE SET
                    value = excluded.value,
                    confidence = excluded.confidence,
                    tags_json = excluded.tags_json,
                    updated_at = excluded.updated_at
                """,
                (user_id, norm_key, value, float(confidence), tags_json, now),
            )
            self._conn.commit()
        return {
            "tier": "factual",
            "user_id": user_id,
            "key": norm_key,
            "value": value,
            "updated_at": now,
        }

    def get_factual(
        self,
        user_id: str = "default",
        query: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        with self._lock:
            if query:
                like = f"%{query.strip().lower()}%"
                rows = self._conn.execute(
                    """
                    SELECT key, value, confidence, tags_json, updated_at
                    FROM factual_memories
                    WHERE user_id = ? AND (LOWER(key) LIKE ? OR LOWER(value) LIKE ? OR LOWER(tags_json) LIKE ?)
                    ORDER BY updated_at DESC
                    """,
                    (user_id, like, like, like),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    """
                    SELECT key, value, confidence, tags_json, updated_at
                    FROM factual_memories
                    WHERE user_id = ?
                    ORDER BY updated_at DESC
                    """,
                    (user_id,),
                ).fetchall()
        return [
            {
                "key": r[0],
                "value": r[1],
                "confidence": r[2],
                "tags": json.loads(r[3]) if r[3] else [],
                "updated_at": r[4],
            }
            for r in rows
        ]

    
    # Tier 3: Episodic LTM (verbatim text + FTS5 + sqlite-vec hybrid RRF)
    
    def add_episodic(
        self,
        content: str,
        user_id: str = "default",
        session_id: str = "default",
        tags: Optional[List[str]] = None,
        importance: float = 1.0,
    ) -> Dict[str, Any]:
        now = time.time()
        tag_list = tags or []
        tags_text = " ".join(tag_list)
        tags_json = json.dumps(tag_list)
        emb_blob = serialize_f32(embed_text(content))

        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO episodic_memories (user_id, session_id, content, tags_json, importance, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (user_id, session_id, content, tags_json, float(importance), now),
            )
            ep_id = int(cur.lastrowid)
            self._conn.execute(
                "INSERT INTO episodic_fts (rowid, content, tags) VALUES (?, ?, ?)",
                (ep_id, content, tags_text),
            )
            self._conn.execute(
                "INSERT INTO episodic_vec (rowid, embedding) VALUES (?, ?)",
                (ep_id, emb_blob),
            )
            self._conn.commit()
        return {
            "tier": "episodic",
            "id": ep_id,
            "user_id": user_id,
            "session_id": session_id,
            "created_at": now,
        }

    def search_episodic(
        self,
        query: str,
        user_id: str = "default",
        top_k: int = 5,
    ) -> List[Dict[str, Any]]:
        if not query.strip():
            return []

        emb_blob = serialize_f32(embed_text(query))
        rrf_k = 60.0
        scores: Dict[int, float] = {}
        now = time.time()

        with self._lock:
            # Vector search (semantic meaning)
            vec_rows = self._conn.execute(
                """
                SELECT v.rowid, v.distance
                FROM episodic_vec v
                JOIN episodic_memories m ON m.id = v.rowid
                WHERE v.embedding MATCH ? AND k = ? AND m.user_id = ?
                ORDER BY v.distance ASC
                """,
                (emb_blob, max(top_k * 4, 20), user_id),
            ).fetchall()
            for rank, (rowid, _dist) in enumerate(vec_rows, start=1):
                scores[int(rowid)] = scores.get(int(rowid), 0.0) + 1.0 / (rrf_k + rank)

            # FTS5 keyword search (exact terms, error codes, names)
            safe_terms = [t.replace('"', "") for t in query.split() if t.strip()]
            if safe_terms:
                fts_query = " OR ".join(f'"{t}"' for t in safe_terms)
                try:
                    fts_rows = self._conn.execute(
                        """
                        SELECT f.rowid, bm25(episodic_fts) AS rank_score
                        FROM episodic_fts f
                        JOIN episodic_memories m ON m.id = f.rowid
                        WHERE episodic_fts MATCH ? AND m.user_id = ?
                        ORDER BY rank_score ASC
                        LIMIT ?
                        """,
                        (fts_query, user_id, max(top_k * 4, 20)),
                    ).fetchall()
                    for rank, (rowid, _score) in enumerate(fts_rows, start=1):
                        scores[int(rowid)] = scores.get(int(rowid), 0.0) + 1.0 / (rrf_k + rank)
                except sqlite3.OperationalError:
                    pass

            if not scores:
                return []

            ids = list(scores.keys())
            placeholders = ",".join("?" for _ in ids)
            rows = self._conn.execute(
                f"""
                SELECT id, session_id, content, tags_json, importance, created_at
                FROM episodic_memories
                WHERE user_id = ? AND id IN ({placeholders})
                """,
                (user_id, *ids),
            ).fetchall()

        results: List[Dict[str, Any]] = []
        for ep_id, session_id, content, tags_json, importance, created_at in rows:
            age_days = max(0.0, (now - created_at) / 86400.0)
            recency_boost = 1.0 / (1.0 + 0.02 * age_days)
            final_score = scores[ep_id] * float(importance) * (0.7 + 0.3 * recency_boost)
            results.append(
                {
                    "id": ep_id,
                    "session_id": session_id,
                    "content": content,
                    "tags": json.loads(tags_json) if tags_json else [],
                    "importance": importance,
                    "created_at": created_at,
                    "score": round(final_score, 5),
                }
            )

        results.sort(key=lambda x: x["score"], reverse=True)
        return results[:top_k]

    # 
    # Tier 4: Semantic LTM (Temporal Knowledge Graph)
    # 
    def add_semantic_triple(
        self,
        subject: str,
        relation: str,
        obj: str,
        user_id: str = "default",
        confidence: float = 1.0,
    ) -> Dict[str, Any]:
        now = time.time()
        s = subject.strip().lower()
        r = relation.strip().lower()
        o = obj.strip()

        with self._lock:
            # Supersede any currently active triple with the same (user_id, subject, relation)
            active = self._conn.execute(
                """
                SELECT id FROM semantic_triples
                WHERE user_id = ? AND subject = ? AND relation = ? AND valid_until IS NULL
                """,
                (user_id, s, r),
            ).fetchall()

            cur = self._conn.execute(
                """
                INSERT INTO semantic_triples (user_id, subject, relation, object, confidence, valid_from, valid_until)
                VALUES (?, ?, ?, ?, ?, ?, NULL)
                """,
                (user_id, s, r, o, float(confidence), now),
            )
            new_id = int(cur.lastrowid)

            if active:
                old_ids = [(now, new_id, row[0]) for row in active]
                self._conn.executemany(
                    "UPDATE semantic_triples SET valid_until = ?, superseded_by = ? WHERE id = ?",
                    old_ids,
                )
            self._conn.commit()

        return {
            "tier": "semantic",
            "id": new_id,
            "user_id": user_id,
            "subject": s,
            "relation": r,
            "object": o,
            "valid_from": now,
            "superseded_count": len(active),
        }

    def get_semantic_triples(
        self,
        user_id: str = "default",
        entity: Optional[str] = None,
        include_history: bool = False,
    ) -> List[Dict[str, Any]]:
        with self._lock:
            clauses = ["user_id = ?"]
            params: List[Any] = [user_id]
            if not include_history:
                clauses.append("valid_until IS NULL")
            if entity:
                like = f"%{entity.strip().lower()}%"
                clauses.append("(LOWER(subject) LIKE ? OR LOWER(object) LIKE ? OR LOWER(relation) LIKE ?)")
                params.extend([like, like, like])

            where_sql = " AND ".join(clauses)
            rows = self._conn.execute(
                f"""
                SELECT id, subject, relation, object, confidence, valid_from, valid_until, superseded_by
                FROM semantic_triples
                WHERE {where_sql}
                ORDER BY valid_from DESC
                """,
                tuple(params),
            ).fetchall()

        return [
            {
                "id": r[0],
                "subject": r[1],
                "relation": r[2],
                "object": r[3],
                "confidence": r[4],
                "valid_from": r[5],
                "valid_until": r[6],
                "active": r[6] is None,
                "superseded_by": r[7],
            }
            for r in rows
        ]

    # 
    # Unified Recall & Forget
    # 
    def recall(
        self,
        query: str,
        user_id: str = "default",
        session_id: str = "default",
        top_k: int = 5,
        include_expired: bool = False,
        check_cache: bool = True,
    ) -> Dict[str, Any]:
        # Tier 0: Bypass LLM if cache hits
        if check_cache:
            cached = self.cache_lookup(query=query, user_id=user_id)
            if cached.get("hit"):
                return {
                    "tier_hit": "cache",
                    "tokens_saved": True,
                    "cache": cached,
                    "stm": [],
                    "factual": [],
                    "episodic": [],
                    "semantic": [],
                }

        stm = self.get_stm(user_id=user_id, session_id=session_id, include_expired=include_expired)
        # Always include global user facts (e.g., name, preferences) across every session
        factual = self.get_factual(user_id=user_id)
        episodic = self.search_episodic(query=query, user_id=user_id, top_k=top_k)
        semantic = self.get_semantic_triples(user_id=user_id, entity=query, include_history=False)

        return {
            "tier_hit": "memory_tiers",
            "tokens_saved": False,
            "cache": {"hit": False},
            "stm": stm,
            "factual": factual,
            "episodic": episodic,
            "semantic": semantic,
        }

    def forget(
        self,
        user_id: str = "default",
        session_id: str = "default",
        memory_id: Optional[int] = None,
        key: Optional[str] = None,
        tier: str = "all",
    ) -> Dict[str, Any]:
        deleted = {"cache": 0, "stm": 0, "factual": 0, "episodic": 0, "semantic": 0}
        t = tier.strip().lower()

        with self._lock:
            if memory_id is not None:
                if t in ("all", "episodic"):
                    cur = self._conn.execute(
                        "DELETE FROM episodic_memories WHERE id = ? AND user_id = ?",
                        (memory_id, user_id),
                    )
                    if cur.rowcount:
                        self._conn.execute("DELETE FROM episodic_fts WHERE rowid = ?", (memory_id,))
                        self._conn.execute("DELETE FROM episodic_vec WHERE rowid = ?", (memory_id,))
                        deleted["episodic"] += cur.rowcount
                if t in ("all", "semantic"):
                    cur = self._conn.execute(
                        "DELETE FROM semantic_triples WHERE id = ? AND user_id = ?",
                        (memory_id, user_id),
                    )
                    deleted["semantic"] += cur.rowcount
            elif key:
                norm_key = key.strip().lower()
                if t in ("all", "stm"):
                    cur = self._conn.execute(
                        "DELETE FROM stm_entries WHERE user_id = ? AND session_id = ? AND key = ?",
                        (user_id, session_id, norm_key),
                    )
                    deleted["stm"] += cur.rowcount
                if t in ("all", "factual"):
                    cur = self._conn.execute(
                        "DELETE FROM factual_memories WHERE user_id = ? AND key = ?",
                        (user_id, norm_key),
                    )
                    deleted["factual"] += cur.rowcount
            elif t == "cache":
                rows = self._conn.execute(
                    "SELECT id FROM cache_entries WHERE user_id = ?", (user_id,)
                ).fetchall()
                if rows:
                    ids = [(r[0],) for r in rows]
                    self._conn.executemany("DELETE FROM cache_vec WHERE rowid = ?", ids)
                    self._conn.executemany("DELETE FROM cache_entries WHERE id = ?", ids)
                    deleted["cache"] += len(rows)

            self._conn.commit()

        return {"deleted": deleted, "user_id": user_id, "tier": t}

    def stats(self, user_id: str = "default") -> Dict[str, Any]:
        self.cache.purge_expired()
        now = time.time()
        with self._lock:
            cache_n = self._conn.execute(
                "SELECT COUNT(*) FROM cache_entries WHERE user_id = ? AND expires_at > ?",
                (user_id, now),
            ).fetchone()[0]
            stm_n = self._conn.execute(
                "SELECT COUNT(*) FROM stm_entries WHERE user_id = ? AND expires_at > ?",
                (user_id, now),
            ).fetchone()[0]
            factual_n = self._conn.execute(
                "SELECT COUNT(*) FROM factual_memories WHERE user_id = ?", (user_id,)
            ).fetchone()[0]
            episodic_n = self._conn.execute(
                "SELECT COUNT(*) FROM episodic_memories WHERE user_id = ?", (user_id,)
            ).fetchone()[0]
            semantic_n = self._conn.execute(
                "SELECT COUNT(*) FROM semantic_triples WHERE user_id = ? AND valid_until IS NULL",
                (user_id,),
            ).fetchone()[0]
        db_size_kb = round(self.db_path.stat().st_size / 1024, 2) if self.db_path.exists() else 0.0
        return {
            "db_path": str(self.db_path),
            "db_size_kb": db_size_kb,
            "user_id": user_id,
            "counts": {
                "cache": cache_n,
                "stm": stm_n,
                "factual": factual_n,
                "episodic": episodic_n,
                "semantic_active": semantic_n,
            },
        }