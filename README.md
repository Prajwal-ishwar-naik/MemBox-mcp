# membox-mcp

[![PyPI version](https://img.shields.io/pypi/v/membox-mcp.svg)](https://pypi.org/project/membox-mcp/)

**Requirements:** Python 3.10+

`membox-mcp` is a local 5-tier memory layer (Cache, STM, Factual, Episodic, Temporal Semantic Graph) built on SQLite with zero external services.

- **PyPI package name:** `membox-mcp` (not `membox`)
- **Python import name:** `from membox import MemBox`
- **Two ways to use it:**
  - **MCP Server (`uvx membox-mcp`):** For AI IDEs (Antigravity, Cursor, Claude Desktop) and MCP clients over `stdio`. No `pip install` or `from membox import MemBox` needed.
  - **Python SDK (`python -m pip install membox-mcp`):** For custom chatbots/backends (FastAPI, Flask, Django, scripts). No `uvx` or `mcp.json` needed.

## Step 1: Check your setup

macOS / Linux:

```bash
python3 --version && which uv || echo "uv not installed"
```

Windows (PowerShell):

```powershell
py --version; where uv
```

## Step 2: Pick the exact command for your situation

| Situation | Command | Notes |
| --- | --- | --- |
| AI IDE / MCP Client (macOS, Linux, Windows — works inside or outside a `venv`) | `uvx membox-mcp` | Runs in an isolated environment automatically. No `pip install` or `from membox import MemBox` needed. |
| Custom Chatbot inside an active `venv` / `conda` (recommended) | `python -m pip install membox-mcp` | Best for FastAPI / Flask / Django / scripts. Import with `from membox import MemBox`. |
| Custom Chatbot outside a `venv` on macOS / Linux (`pip` not found) | `python3 -m pip install membox-mcp` | Global install. If you hit `externally-managed-environment`, use a `venv`. |
| Custom Chatbot outside a `venv` on Windows (`pip` not recognized) | `py -m pip install membox-mcp` | Global install on Windows. |
| Homebrew Python (`externally-managed-environment`) or Python < 3.10 | `uv venv --python 3.10 && source .venv/bin/activate && uv pip install membox-mcp` | On Windows activate with `.venv\Scripts\activate`. |

## Option A: Custom Chatbot (Python SDK — No `uvx` needed)

### Step 1: Create and activate `.venv`

macOS / Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

Windows (PowerShell / CMD):

```powershell
py -m venv .venv
.venv\Scripts\activate
```

### Step 2: Install inside `.venv`

```bash
python -m pip install membox-mcp
```

Or if using `uv`:

```bash
uv pip install membox-mcp
```

### Step 3: Verify installation

```bash
python -c "from membox import MemBox; print('OK')"
```

### Python SDK Usage Example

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
            response="Run: python -m pip install membox-mcp",
            user_id="prajwal",
        )

        # Check memory counts per tier
        print(await mem.stats(user_id="prajwal"))


asyncio.run(main())
```

## Option B: MCP Server (AI IDEs & MCP Clients — No `from membox import MemBox` needed)

### AI IDEs (`mcp_config.json` / `mcp.json`)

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

### Custom Python MCP Client (`stdio_client`)

If your chatbot already speaks MCP, connect over `stdio` without importing `MemBox`:

```python
import asyncio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main():
    params = StdioServerParameters(command="uvx", args=["membox-mcp"])
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool(
                "remember",
                {
                    "content": "Prefers Python over JavaScript",
                    "tier": "factual",
                    "user_id": "prajwal",
                    "key": "language_preference",
                },
            )
            print(result.content[0].text)


asyncio.run(main())
```

### Available MCP Tools

- `remember` — Store a memory in `stm`, `factual`, `episodic`, or `semantic` (`subject`, `relation`, `obj` triple).
- `recall` — Query across all 5 tiers (checks Tier 0 semantic cache first, then STM, Factual, Episodic FTS5+vector, and Semantic triples).
- `cache_lookup_or_store` — Look up a cached response by exact or semantic similarity, or store/refresh a `(query, response)` pair with a TTL.
- `forget` — Delete memories by `memory_id`, `key`, or clear an entire `tier` (such as `cache`).
- `stats` — Return memory counts per tier and SQLite database size for a `user_id`.
- `timeline` — Inspect active and historical semantic knowledge graph triples for an entity.

## Troubleshooting (Common Errors & Exact Fixes)

| Error | Fix |
| --- | --- |
| `zsh: command not found: pip` | Use `python3 -m pip install membox-mcp` (or `python -m pip install membox-mcp` inside a `venv`). |
| `ERROR: externally-managed-environment` | Create/activate a `venv`, or use `uv pip install membox-mcp`. |
| `requires a different Python` | Upgrade to Python 3.10+, or use `uv venv --python 3.10` / `uvx membox-mcp`. |
| `No matching distribution found for membox` | Install `membox-mcp`, not `membox`. |
| `No solution found` / newly published version not found by `uvx` | Run `uvx --refresh membox-mcp` or `uv cache clean membox-mcp`. |
| macOS Python 3.14 `enable_load_extension` error | Official python.org Python 3.14 builds disable `sqlite3.Connection.enable_load_extension` required by `sqlite-vec`; use Homebrew Python or `uv venv --python 3.10`. |
