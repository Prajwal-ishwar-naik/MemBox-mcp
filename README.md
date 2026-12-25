# membox-mcp

[![PyPI version](https://img.shields.io/pypi/v/membox-mcp.svg)](https://pypi.org/project/membox-mcp/)

**Requirements:** Python 3.10+

`membox-mcp` is a local 5-tier memory layer (Cache, STM, Factual, Episodic, Temporal Semantic Graph) built on SQLite with zero external services. It runs as both an MCP server and a Python SDK.

## Installation

### Choose your command based on your situation

- **Want to run it directly as an MCP server (recommended — works both inside and outside a `venv` on macOS, Linux, and Windows):**
  ```bash
  uvx membox-mcp
  ```
  `uvx` runs it in an isolated environment automatically without touching your active `venv` or needing manual `pip` setup.

- **Want to import it in Python (`from membox import MemBox`) inside an already active `venv` / `conda`:**
  ```bash
  pip install membox-mcp
  ```

- **On macOS / Linux outside a `venv` when `pip` gives `command not found`:**
  ```bash
  python3 -m pip install membox-mcp
  ```

- **On Windows outside a `venv` when `pip` isn't recognized:**
  ```bash
  py -m pip install membox-mcp
  ```

- **Hit `externally-managed-environment` (Homebrew Python) or your system Python is older than 3.10:**
  ```bash
  uv venv --python 3.10
  source .venv/bin/activate   # Windows: .venv\Scripts\activate
  uv pip install membox-mcp
  ```

> The PyPI package name is `membox-mcp` (not `membox`). In Python code, import it as `from membox import MemBox`.

### Troubleshooting

| Error | Fix |
| --- | --- |
| `zsh: command not found: pip` | Use `python3 -m pip install membox-mcp` (or `uvx membox-mcp` for MCP server usage). |
| `ERROR: externally-managed-environment` | Activate a virtual environment or run `uv pip install membox-mcp`. |
| `requires a different Python` | Upgrade to Python 3.10+, or use `uvx membox-mcp`. |
| `No matching distribution found for membox` | Install `membox-mcp`, not `membox`. |
| `No solution found` / newly published version not found by `uvx` | Run `uvx --refresh membox-mcp` (or `uv cache clean membox-mcp`). |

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
            response="Run: pip install membox-mcp",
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
      "args": ["membox-mcp"]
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

Official python.org Python 3.14 builds disable `sqlite3.Connection.enable_load_extension`, which `sqlite-vec` requires. On macOS, use Homebrew Python or the `uv venv --python 3.10` setup above.
