# membox-mcp

[![PyPI version](https://img.shields.io/pypi/v/membox-mcp.svg)](https://pypi.org/project/membox-mcp/)

A local 5-tier memory layer (Cache, STM, Factual, Episodic, Temporal Semantic Graph) built on SQLite with zero external services.

![MemBox Chat recalling persistent memories across turns](memory-maintained.png)

- **Requires:** Python 3.10+
- **PyPI package name:** `membox-mcp` (not `membox`)
- **Python import name:** `from membox import MemBox`

Pick the section that matches what you are doing:

---

## 1. Using with AI IDEs (Antigravity, Cursor, Claude Desktop)

Use this if you just want your AI IDE to remember things across chats. **You do NOT need `pip install` or `from membox import MemBox`.**

### Prerequisite: Make sure `uv` is installed

`uvx` comes bundled with `uv`. Check if you already have it:
- **macOS / Linux:** `which uvx`
- **Windows (PowerShell):** `where uvx`

If it prints nothing, install `uv` once:
- **macOS / Linux:** `curl -LsSf https://astral.sh/uv/install.sh | sh`
- **Windows (PowerShell):** `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`

### Add to your `mcp_config.json` / `mcp.json`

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

Or run it directly from your terminal anytime to test:

```bash
uvx membox-mcp
```

*(It will wait silently over stdio with no errors—press `Ctrl+C` to exit.)*

`uvx` downloads and runs `membox-mcp` in an isolated environment automatically—no `venv` or manual `pip` needed.

---

## 2. Building a Custom Chatbot (Python SDK)

Use this if you are importing `MemBox` in FastAPI, Flask, Django, or a Python script. **You do NOT need `uvx` or `mcp.json`.**

### Step 1: Create and activate a virtual environment

Keeps dependencies isolated and avoids macOS/Linux system-Python errors (`externally-managed-environment`).

- **macOS / Linux:**
  ```bash
  python3 -m venv .venv
  source .venv/bin/activate
  ```
- **Windows (PowerShell / CMD):**
  ```powershell
  py -m venv .venv
  .venv\Scripts\activate
  ```
- **If your system Python is older than 3.10 (or Homebrew blocks `pip`):**
  ```bash
  uv venv --python 3.10
  source .venv/bin/activate   # Windows: .venv\Scripts\activate
  ```

### Step 2: Install `membox-mcp`

- **Inside an active `venv` / `conda` (recommended):**
  ```bash
  python -m pip install membox-mcp
  ```
  Uses the active virtual environment's `pip` directly.

- **If you created the `venv` with `uv`:**
  ```bash
  uv pip install membox-mcp
  ```
  Faster drop-in `pip` replacement inside a `uv` environment.

- **Outside a `venv` on macOS / Linux (`pip` not found):**
  ```bash
  python3 -m pip install membox-mcp
  ```
  Avoids `zsh: command not found: pip` by calling `pip` through `python3`.

- **Outside a `venv` on Windows (`pip` not recognized):**
  ```powershell
  py -m pip install membox-mcp
  ```
  On Windows outside a `.venv`, `pip install membox-mcp` only works if "Add Python to PATH" was checked during Python installation. Using `py -m pip install membox-mcp` works either way.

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

---

## 3. Connecting Over MCP in Python (Optional)

Use this if your chatbot already speaks MCP and you want to call `membox-mcp` over `stdio` without importing `MemBox`.

> **Which should I choose?** For normal FastAPI/Flask/Django chatbots, using the Python SDK (`from membox import MemBox`) is usually simpler and faster. Use the `stdio_client` + `uvx membox-mcp` snippet below only if your backend speaks MCP and you do **not** want to import `MemBox` directly.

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

---

## Available MCP Tools

- `remember` — Store a memory in `stm`, `factual`, `episodic`, or `semantic` (`subject`, `relation`, `obj` triple).
- `recall` — Query across all 5 tiers (checks Tier 0 semantic cache first, then STM, Factual, Episodic FTS5+vector, and Semantic triples).
- `cache_lookup_or_store` — Look up a cached response by exact or semantic similarity, or store/refresh a `(query, response)` pair with a TTL.
- `forget` — Delete memories by `memory_id`, `key`, or clear an entire `tier` (such as `cache`).
- `stats` — Return memory counts per tier and SQLite database size for a `user_id`.
- `timeline` — Inspect active and historical semantic knowledge graph triples for an entity.

---

## Troubleshooting

- **`zsh: command not found: pip`** — Run `python3 -m pip install membox-mcp` (or `python -m pip install membox-mcp` inside a `venv`).
- **`ERROR: externally-managed-environment`** — Create and activate a `.venv` first, or use `uv pip install membox-mcp`.
- **`requires a different Python`** — Upgrade to Python 3.10+, or use `uv venv --python 3.10` / `uvx membox-mcp`.
- **`No matching distribution found for membox`** — Install `membox-mcp`, not `membox`.
- **`No solution found` / `uvx` doesn't see the latest version** — Run `uvx --refresh membox-mcp` or `uv cache clean membox-mcp`.
- **macOS Python 3.14 `enable_load_extension` error** — Official python.org Python 3.14 builds disable `sqlite3.Connection.enable_load_extension` required by `sqlite-vec`. Use Homebrew Python or `uv venv --python 3.10`.
