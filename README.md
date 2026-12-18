# membox-mcp

[![PyPI version](https://img.shields.io/pypi/v/membox-mcp.svg)](https://pypi.org/project/membox-mcp/)
[![Python](https://img.shields.io/pypi/pyversions/membox-mcp.svg)](https://pypi.org/project/membox-mcp/)

`membox-mcp` is a local 5-tier memory layer (Cache, STM, Factual, Episodic, Temporal Semantic Graph) built on SQLite with zero external services. It runs as both an MCP server and a Python SDK.

## Quick Install (Python SDK)

```bash
pip install git+https://github.com/Prajwal-ishwar-naik/MemBox-mcp.git
```

## Python SDK Usage

```python
import asyncio
from membox import MemBox


async def main():
    async with MemBox() as mem:
        # Store a global user fact across sessions
        await mem.remember(
            content="Prefers dark mode and concise answers",
            tier="factual",
            user_id="prajwal",
            key="preferences",
        )

        # Store an episodic interaction
        await mem.remember(
            content="User asked about setting up sqlite-vec on macOS.",
            tier="episodic",
            user_id="prajwal",
            session_id="chat-1",
        )

        # Store session-scoped short-term memory with a TTL
        await mem.remember(
            content="Currently debugging MCP stdio transport",
            tier="stm",
            user_id="prajwal",
            session_id="chat-1",
            key="current_task",
            ttl_seconds=1800,
        )

        # Recall across all tiers (checks Tier 0 cache first)
        memories = await mem.recall(
            query="What are my preferences and current task?",
            user_id="prajwal",
            session_id="chat-1",
        )
        print(memories)

        # Cache a response in Tier 0
        await mem.cache_lookup_or_store(
            query="How do I install membox-mcp?",
            response="Run: pip install git+https://github.com/Prajwal-ishwar-naik/MemBox-mcp.git",
            user_id="prajwal",
        )

        # Check memory counts per tier
        print(await mem.stats(user_id="prajwal"))


asyncio.run(main())
```

## MCP Server Setup (`mcp_config.json` / `mcp.json`)

```json
{
  "mcpServers": {
    "membox": {
      "command": "uvx",
      "args": [
        "--from",
        "git+https://github.com/Prajwal-ishwar-naik/MemBox-mcp.git",
        "membox-mcp"
      ]
    }
  }
}
```

## Available MCP Tools

- `remember` — Store a memory in `stm`, `factual`, `episodic`, or `semantic` (subject/relation/obj triple).
- `recall` — Query across all 5 tiers (checks Tier 0 semantic cache first, then STM, Factual, Episodic FTS5+vector, and Semantic triples).
- `cache_lookup_or_store` — Look up a cached response by exact or semantic similarity, or store/refresh a `(query, response)` pair with a TTL.
- `forget` — Delete memories by `memory_id`, `key`, or clear an entire `tier` (such as `cache`).
- `stats` — Return memory counts per tier and SQLite database size for a `user_id`.
- `timeline` — Inspect active and historical semantic knowledge graph triples for an entity.

## macOS Python Note

Official python.org Python 3.14 builds disable `sqlite3.Connection.enable_load_extension`, which `sqlite-vec` requires. On macOS, use Homebrew Python or create your environment with:

```bash
uv venv --python 3.12
```
