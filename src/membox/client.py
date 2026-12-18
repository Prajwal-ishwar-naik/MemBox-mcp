import json
import os
import shutil
import sys
from contextlib import AsyncExitStack
from typing import Any, Optional

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class MemBox:
    """Simple Python SDK wrapper for membox-mcp."""

    def __init__(self, command: Optional[str] = None, args: Optional[list[str]] = None):
        if command is not None:
            self.command = command
            self.args = args or []
        elif os.getenv("MEMBOX_COMMAND"):
            self.command = os.environ["MEMBOX_COMMAND"]
            self.args = os.getenv("MEMBOX_ARGS", "").split()
        elif shutil.which("membox-mcp"):
            self.command = "membox-mcp"
            self.args = []
        else:
            self.command = sys.executable
            self.args = ["-m", "membox_mcp.server"]

        self._stack: Optional[AsyncExitStack] = None
        self.session: Optional[ClientSession] = None

    async def start(self) -> None:
        if self.session is not None:
            return
        self._stack = AsyncExitStack()
        params = StdioServerParameters(command=self.command, args=self.args)
        read, write = await self._stack.enter_async_context(stdio_client(params))
        self.session = await self._stack.enter_async_context(ClientSession(read, write))
        await self.session.initialize()

    async def close(self) -> None:
        if self._stack is not None:
            await self._stack.aclose()
            self._stack = None
            self.session = None

    async def __aenter__(self) -> "MemBox":
        await self.start()
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        await self.close()

    def _parse(self, result: Any) -> dict:
        if not result.content:
            return {}
        raw = getattr(result.content[0], "text", "{}")
        try:
            return json.loads(raw)
        except Exception:
            return {"raw": raw}

    async def recall(
        self, query: str, user_id: str = "default", session_id: Optional[str] = None
    ) -> dict:
        await self.start()
        payload: dict[str, Any] = {"query": query, "user_id": user_id}
        if session_id is not None:
            payload["session_id"] = session_id
        res = await self.session.call_tool("recall", payload)
        return self._parse(res)

    async def remember(
        self,
        content: str,
        tier: str = "episodic",
        user_id: str = "default",
        key: Optional[str] = None,
        session_id: Optional[str] = None,
        ttl_seconds: Optional[int] = None,
        **kwargs,
    ) -> dict:
        await self.start()
        payload: dict[str, Any] = {
            "content": content,
            "tier": tier,
            "user_id": user_id,
            **kwargs,
        }
        if key is not None:
            payload["key"] = key
        if session_id is not None:
            payload["session_id"] = session_id
        if ttl_seconds is not None:
            payload["ttl_seconds"] = ttl_seconds
        res = await self.session.call_tool("remember", payload)
        return self._parse(res)

    async def cache_lookup_or_store(
        self, query: str, response: Optional[str] = None, user_id: str = "default"
    ) -> dict:
        await self.start()
        payload: dict[str, Any] = {"query": query, "user_id": user_id}
        if response is not None:
            payload["response"] = response
        res = await self.session.call_tool("cache_lookup_or_store", payload)
        return self._parse(res)

    async def stats(self, user_id: str = "default") -> dict:
        await self.start()
        res = await self.session.call_tool("stats", {"user_id": user_id})
        return self._parse(res)