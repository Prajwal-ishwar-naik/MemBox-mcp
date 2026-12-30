from __future__ import annotations

import os
from contextlib import asynccontextmanager
from typing import Any, Literal

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from membox import MemBox
from openai import AsyncOpenAI
from pydantic import BaseModel, Field

load_dotenv()

LLM_API_KEY = os.getenv("LLM_API_KEY", "").strip()
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").strip()
LLM_MODEL = os.getenv("LLM_MODEL", "gpt-4o-mini").strip()
DEFAULT_USER_ID = os.getenv("MEMBOX_USER_ID", "default").strip() or "default"

membox_client = MemBox()


def _build_llm_client() -> AsyncOpenAI | None:
    if not LLM_API_KEY or LLM_API_KEY == "your-api-key-here":
        return None
    return AsyncOpenAI(api_key=LLM_API_KEY, base_url=LLM_BASE_URL)


@asynccontextmanager
async def lifespan(_: FastAPI):
    await membox_client.start()
    try:
        yield
    finally:
        await membox_client.close()


app = FastAPI(title="MemBox Chatbot API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class HistoryMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    session_id: str = "default"
    message: str = Field(..., min_length=1)
    history: list[HistoryMessage] = Field(default_factory=list)
    user_id: str = DEFAULT_USER_ID
    use_cache: bool = True


class RememberRequest(BaseModel):
    content: str = Field(..., min_length=1)
    tier: Literal["stm", "factual", "episodic", "semantic"] = "factual"
    user_id: str = DEFAULT_USER_ID
    session_id: str | None = None
    key: str | None = None
    ttl_seconds: int | None = None
    subject: str | None = None
    relation: str | None = None
    obj: str | None = None


def _format_memories_for_prompt(recalled: dict[str, Any]) -> str:
    sections: list[str] = []

    factual = recalled.get("factual") or []
    if factual:
        lines = []
        for item in factual:
            if isinstance(item, dict):
                k = item.get("key") or "fact"
                v = item.get("value") or item.get("content") or str(item)
                lines.append(f"- {k}: {v}")
            else:
                lines.append(f"- {item}")
        sections.append("Factual User Memory:\n" + "\n".join(lines))

    stm = recalled.get("stm") or []
    if stm:
        lines = []
        for item in stm:
            if isinstance(item, dict):
                k = item.get("key") or "note"
                v = item.get("content") or item.get("value") or str(item)
                lines.append(f"- {k}: {v}")
            else:
                lines.append(f"- {item}")
        sections.append("Short-Term Session Memory:\n" + "\n".join(lines))

    episodic = recalled.get("episodic") or []
    if episodic:
        lines = []
        for item in episodic:
            if isinstance(item, dict):
                c = item.get("content") or str(item)
                lines.append(f"- {c}")
            else:
                lines.append(f"- {item}")
        sections.append("Relevant Past Interactions (Episodic):\n" + "\n".join(lines))

    semantic = recalled.get("semantic") or []
    if semantic:
        lines = []
        for item in semantic:
            if isinstance(item, dict):
                s = item.get("subject", "")
                r = item.get("relation", "")
                o = item.get("object") or item.get("obj", "")
                lines.append(f"- ({s}) -[{r}]-> ({o})")
            else:
                lines.append(f"- {item}")
        sections.append("Semantic Knowledge Graph:\n" + "\n".join(lines))

    return "\n\n".join(sections)


def _summarize_recall_meta(recalled: dict[str, Any], cache_hit: bool) -> dict[str, Any]:
    return {
        "cache_hit": cache_hit,
        "tier_hit": recalled.get("tier_hit"),
        "counts": {
            "factual": len(recalled.get("factual") or []),
            "stm": len(recalled.get("stm") or []),
            "episodic": len(recalled.get("episodic") or []),
            "semantic": len(recalled.get("semantic") or []),
        },
        "recalled": {
            "factual": recalled.get("factual") or [],
            "stm": recalled.get("stm") or [],
            "episodic": recalled.get("episodic") or [],
            "semantic": recalled.get("semantic") or [],
        },
    }


@app.get("/api/health")
async def health() -> dict[str, Any]:
    llm_ready = bool(LLM_API_KEY and LLM_API_KEY != "your-api-key-here")
    return {
        "status": "ok",
        "llm_configured": llm_ready,
        "model": LLM_MODEL,
        "base_url": LLM_BASE_URL,
    }


@app.get("/api/memory/stats")
async def memory_stats(user_id: str = DEFAULT_USER_ID) -> dict[str, Any]:
    return await membox_client.stats(user_id=user_id)


@app.post("/api/memory/remember")
async def remember_memory(req: RememberRequest) -> dict[str, Any]:
    kwargs: dict[str, Any] = {}
    if req.subject:
        kwargs["subject"] = req.subject
    if req.relation:
        kwargs["relation"] = req.relation
    if req.obj:
        kwargs["obj"] = req.obj

    return await membox_client.remember(
        content=req.content,
        tier=req.tier,
        user_id=req.user_id,
        key=req.key,
        session_id=req.session_id,
        ttl_seconds=req.ttl_seconds,
        **kwargs,
    )


@app.post("/api/chat")
async def chat(req: ChatRequest) -> dict[str, Any]:
    user_text = req.message.strip()
    if not user_text:
        raise HTTPException(status_code=400, detail="Message cannot be empty")

    # 1. Recall from MemBox across all 5 tiers
    recalled = await membox_client.recall(
        query=user_text,
        user_id=req.user_id,
        session_id=req.session_id,
    )

    cache_info = recalled.get("cache") or {}
    if req.use_cache and cache_info.get("hit") and cache_info.get("response"):
        reply_text = str(cache_info["response"])
        return {
            "reply": reply_text,
            "memory": _summarize_recall_meta(recalled, cache_hit=True),
        }

    # 2. Build LLM prompt with recalled MemBox context + recent history from frontend
    llm = _build_llm_client()
    if llm is None:
        raise HTTPException(
            status_code=400,
            detail="LLM_API_KEY is not configured. Copy backend/.env.example to backend/.env and set LLM_API_KEY.",
        )

    memory_context = _format_memories_for_prompt(recalled)
    system_prompt = (
        "You are a helpful, concise AI assistant backed by MemBox persistent memory."
    )
    if memory_context:
        system_prompt += (
            "\n\nUse the following recalled memories when relevant, without fabricating details:\n\n"
            f"{memory_context}"
        )

    llm_messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
    for msg in req.history[-12:]:
        llm_messages.append({"role": msg.role, "content": msg.content})
    llm_messages.append({"role": "user", "content": user_text})

    try:
        completion = await llm.chat.completions.create(
            model=LLM_MODEL,
            messages=llm_messages,
        )
        reply_text = (completion.choices[0].message.content or "").strip()
        if not reply_text:
            reply_text = "(Empty response from model)"
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"LLM request failed: {exc}") from exc

    # 3. Store turn in MemBox (episodic + Tier 0 cache)
    await membox_client.remember(
        content=f"User: {user_text}\nAssistant: {reply_text}",
        tier="episodic",
        user_id=req.user_id,
        session_id=req.session_id,
    )
    if req.use_cache:
        await membox_client.cache_lookup_or_store(
            query=user_text,
            response=reply_text,
            user_id=req.user_id,
        )

    return {
        "reply": reply_text,
        "memory": _summarize_recall_meta(recalled, cache_hit=False),
    }
