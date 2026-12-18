from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from collections import OrderedDict
from typing import Any, Dict, Optional

from .embeddings import embed_text, serialize_f32

DEFAULT_CACHE_THRESHOLD = 0.92
DEFAULT_CACHE_TTL_SECONDS = 3600 * 24  # 24 hours
DEFAULT_LRU_SIZE = 512


def _normalize_query(text: str) -> str:
    return " ".join(text.strip().lower().split())


def _hash_key(user_id: str, query: str) -> str:
    payload = f"{user_id}::{_normalize_query(query)}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class SemanticCache:
    """Two-level cache: hot in-memory LRU + persistent SQLite/sqlite-vec semantic cache."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        lock: threading.RLock,
        lru_size: int = DEFAULT_LRU_SIZE,
    ) -> None:
        self._conn = conn
        self._lock = lock
        self._lru_size = lru_size
        self._lru: OrderedDict[str, tuple[float, str, Dict[str, Any]]] = OrderedDict()

    def _lru_get(self, key: str) -> Optional[Dict[str, Any]]:
        now = time.time()
        entry = self._lru.get(key)
        if not entry:
            return None
        expires_at, response_text, meta = entry
        if expires_at <= now:
            self._lru.pop(key, None)
            return None
        self._lru.move_to_end(key)
        return {
            "hit": True,
            "match_type": "exact_lru",
            "similarity": 1.0,
            "tokens_saved": True,
            "response": response_text,
            "metadata": meta,
        }

    def _lru_put(
        self,
        key: str,
        response_text: str,
        expires_at: float,
        meta: Dict[str, Any],
    ) -> None:
        self._lru[key] = (expires_at, response_text, meta)
        self._lru.move_to_end(key)
        while len(self._lru) > self._lru_size:
            self._lru.popitem(last=False)

    def purge_expired(self) -> int:
        """Delete expired cache entries from both LRU and SQLite."""
        now = time.time()
        with self._lock:
            expired_lru = [k for k, v in self._lru.items() if v[0] <= now]
            for k in expired_lru:
                self._lru.pop(k, None)

            rows = self._conn.execute(
                "SELECT id FROM cache_entries WHERE expires_at <= ?",
                (now,),
            ).fetchall()
            if not rows:
                return len(expired_lru)

            ids = [(r[0],) for r in rows]
            self._conn.executemany("DELETE FROM cache_vec WHERE rowid = ?", ids)
            self._conn.executemany("DELETE FROM cache_entries WHERE id = ?", ids)
            self._conn.commit()
            return len(rows)

    def lookup(
        self,
        query: str,
        user_id: str = "default",
        threshold: float = DEFAULT_CACHE_THRESHOLD,
    ) -> Dict[str, Any]:
        """Check exact LRU, exact SQLite hash, then semantic vector similarity."""
        if not query or not query.strip():
            return {"hit": False, "tokens_saved": False}

        now = time.time()
        key_hash = _hash_key(user_id, query)

        with self._lock:
            # 1) Hot in-memory exact match (microseconds)
            lru_hit = self._lru_get(key_hash)
            if lru_hit:
                return lru_hit

            # 2) Persistent exact match in SQLite
            row = self._conn.execute(
                """
                SELECT id, response_text, metadata_json, expires_at
                FROM cache_entries
                WHERE user_id = ? AND query_hash = ? AND expires_at > ?
                LIMIT 1
                """,
                (user_id, key_hash, now),
            ).fetchone()
            if row:
                cache_id, response_text, metadata_json, expires_at = row
                meta = json.loads(metadata_json) if metadata_json else {}
                self._conn.execute(
                    "UPDATE cache_entries SET hits = hits + 1 WHERE id = ?",
                    (cache_id,),
                )
                self._conn.commit()
                self._lru_put(key_hash, response_text, expires_at, meta)
                return {
                    "hit": True,
                    "match_type": "exact_sqlite",
                    "similarity": 1.0,
                    "tokens_saved": True,
                    "response": response_text,
                    "metadata": meta,
                }

        # 3) Semantic vector match via sqlite-vec (embedding computed outside lock)
        query_blob = serialize_f32(embed_text(query))
        with self._lock:
            vec_rows = self._conn.execute(
                """
                SELECT v.rowid, v.distance, c.query_text, c.response_text, c.metadata_json, c.expires_at, c.query_hash
                FROM cache_vec v
                JOIN cache_entries c ON c.id = v.rowid
                WHERE v.embedding MATCH ? AND k = 5
                  AND c.user_id = ? AND c.expires_at > ?
                ORDER BY v.distance ASC
                """,
                (query_blob, user_id, now),
            ).fetchall()

            for rowid, distance, matched_query, response_text, metadata_json, expires_at, matched_hash in vec_rows:
                # L2-normalized vectors: cos_sim = 1 - (L2_dist^2 / 2)
                dist = float(distance)
                similarity = max(0.0, min(1.0, 1.0 - (dist * dist) / 2.0))
                if similarity >= threshold:
                    meta = json.loads(metadata_json) if metadata_json else {}
                    self._conn.execute(
                        "UPDATE cache_entries SET hits = hits + 1 WHERE id = ?",
                        (rowid,),
                    )
                    self._conn.commit()
                    return {
                        "hit": True,
                        "match_type": "semantic",
                        "similarity": round(similarity, 4),
                        "matched_query": matched_query,
                        "tokens_saved": True,
                        "response": response_text,
                        "metadata": meta,
                    }

        return {"hit": False, "tokens_saved": False}

    def store(
        self,
        query: str,
        response: str,
        user_id: str = "default",
        ttl_seconds: int = DEFAULT_CACHE_TTL_SECONDS,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Store or refresh a cached query/response pair with TTL."""
        now = time.time()
        expires_at = now + max(1, int(ttl_seconds))
        key_hash = _hash_key(user_id, query)
        meta = metadata or {}
        meta_json = json.dumps(meta)
        emb_blob = serialize_f32(embed_text(query))

        with self._lock:
            existing = self._conn.execute(
                "SELECT id FROM cache_entries WHERE user_id = ? AND query_hash = ?",
                (user_id, key_hash),
            ).fetchone()

            if existing:
                cache_id = existing[0]
                self._conn.execute(
                    """
                    UPDATE cache_entries
                    SET query_text = ?, response_text = ?, metadata_json = ?,
                        created_at = ?, expires_at = ?
                    WHERE id = ?
                    """,
                    (query, response, meta_json, now, expires_at, cache_id),
                )
                self._conn.execute("DELETE FROM cache_vec WHERE rowid = ?", (cache_id,))
            else:
                cur = self._conn.execute(
                    """
                    INSERT INTO cache_entries (user_id, query_hash, query_text, response_text, metadata_json, created_at, expires_at, hits)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 0)
                    """,
                    (user_id, key_hash, query, response, meta_json, now, expires_at),
                )
                cache_id = int(cur.lastrowid)

            self._conn.execute(
                "INSERT INTO cache_vec (rowid, embedding) VALUES (?, ?)",
                (cache_id, emb_blob),
            )
            self._conn.commit()
            self._lru_put(key_hash, response, expires_at, meta)

        return {
            "stored": True,
            "cache_id": cache_id,
            "user_id": user_id,
            "expires_at": expires_at,
        }