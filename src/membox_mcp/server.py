from __future__ import annotations

import json
from typing import Any, Dict, List, Literal, Optional

from fastmcp import FastMCP

from .cache import DEFAULT_CACHE_THRESHOLD, DEFAULT_CACHE_TTL_SECONDS
from .db import DEFAULT_STM_TTL_SECONDS, MemboxDB

mcp = FastMCP(name="membox-mcp")
db = MemboxDB()


def _as_json(payload: Dict[str, Any]) -> str:
    return json.dumps(payload, indent=2, ensure_ascii=False)


@mcp.tool
def cache_lookup_or_store(
    query: str,
    response: Optional[str] = None,
    user_id: str = "default",
    threshold: float = DEFAULT_CACHE_THRESHOLD,
    ttl_seconds: int = DEFAULT_CACHE_TTL_SECONDS,
    metadata: Optional[Dict[str, Any]] = None,
) -> str:
    """
    Tier 0 exact + semantic cache to bypass the LLM and save tokens.
    - If `response` is omitted, looks up `query` in LRU + SQLite/sqlite-vec cache.
    - If `response` is provided, stores/refreshes `(query, response)` with TTL.
    """
    if response is not None:
        result = db.cache_store(
            query=query,
            response=response,
            user_id=user_id,
            ttl_seconds=ttl_seconds,
            metadata=metadata,
        )
        return _as_json(result)

    result = db.cache_lookup(query=query, user_id=user_id, threshold=threshold)
    return _as_json(result)


@mcp.tool
def remember(
    content: str,
    tier: Literal["stm", "factual", "episodic", "semantic"] = "episodic",
    user_id: str = "default",
    session_id: str = "default",
    key: Optional[str] = None,
    subject: Optional[str] = None,
    relation: Optional[str] = None,
    obj: Optional[str] = None,
    tags: Optional[List[str]] = None,
    importance: float = 1.0,
    confidence: float = 1.0,
    ttl_seconds: int = DEFAULT_STM_TTL_SECONDS,
) -> str:
    """
    Store a memory in the right tier:
    - `stm`: session-scoped temporary buffer (requires `key`, expires via `ttl_seconds`).
    - `factual`: global per-user fact/preference that persists across all chat sessions (requires `key`).
    - `episodic`: verbatim interaction/log indexed with FTS5 + sqlite-vec (global per user_id, tagged by session_id).
    - `semantic`: temporal knowledge graph triple (`subject`, `relation`, `obj`) that supersedes old values.
    """
    if tier == "stm":
        if not key:
            return _as_json({"error": "tier='stm' requires a `key`."})
        return _as_json(
            db.put_stm(
                content=content,
                key=key,
                user_id=user_id,
                session_id=session_id,
                ttl_seconds=ttl_seconds,
            )
        )

    if tier == "factual":
        fact_key = key or "general"
        return _as_json(
            db.put_factual(
                key=fact_key,
                value=content,
                user_id=user_id,
                confidence=confidence,
                tags=tags,
            )
        )

    if tier == "semantic":
        if not (subject and relation and obj):
            return _as_json(
                {"error": "tier='semantic' requires `subject`, `relation`, and `obj`."}
            )
        return _as_json(
            db.add_semantic_triple(
                subject=subject,
                relation=relation,
                obj=obj,
                user_id=user_id,
                confidence=confidence,
            )
        )

    # Default: episodic
    return _as_json(
        db.add_episodic(
            content=content,
            user_id=user_id,
            session_id=session_id,
            tags=tags,
            importance=importance,
        )
    )


@mcp.tool
def recall(
    query: str,
    user_id: str = "default",
    session_id: str = "default",
    top_k: int = 5,
    include_expired: bool = False,
    check_cache: bool = True,
) -> str:
    """
    Unified 5-tier recall:
    1. Checks Tier 0 Cache first (bypasses LLM on hit).
    2. Returns active STM for `session_id`.
    3. Returns global Factual LTM for `user_id` (name, preferences across all past chats).
    4. Runs hybrid FTS5 + sqlite-vec RRF search across Episodic LTM for `user_id`.
    5. Returns matching active Semantic LTM triples.
    """
    result = db.recall(
        query=query,
        user_id=user_id,
        session_id=session_id,
        top_k=top_k,
        include_expired=include_expired,
        check_cache=check_cache,
    )
    return _as_json(result)


@mcp.tool
def forget(
    user_id: str = "default",
    session_id: str = "default",
    memory_id: Optional[int] = None,
    key: Optional[str] = None,
    tier: Literal["all", "cache", "stm", "factual", "episodic", "semantic"] = "all",
) -> str:
    """Delete a memory by `memory_id`, `key`, or wipe `tier='cache'` for a user."""
    result = db.forget(
        user_id=user_id,
        session_id=session_id,
        memory_id=memory_id,
        key=key,
        tier=tier,
    )
    return _as_json(result)


@mcp.tool
def timeline(
    entity: Optional[str] = None,
    user_id: str = "default",
    include_history: bool = True,
) -> str:
    """Inspect how semantic knowledge graph facts evolved over time for an entity."""
    triples = db.get_semantic_triples(
        user_id=user_id,
        entity=entity,
        include_history=include_history,
    )
    return _as_json(
        {
            "user_id": user_id,
            "entity": entity,
            "include_history": include_history,
            "triples": triples,
        }
    )


@mcp.tool
def stats(user_id: str = "default") -> str:
    """Return compact health metrics and memory counts per tier."""
    return _as_json(db.stats(user_id=user_id))


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()