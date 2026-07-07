"""Streaming FastAPI backend (step 4a) — what the Next.js UI (step 4b) consumes.

    uvicorn app.main:app --reload

POST /api/chat streams Server-Sent Events:
    meta    {branch: "kb"|"web"|"fallback", top_similarity, threshold}  (first)
    token   {text}                                                      (many)
    sources {sources: [Source...]}                                      (end)
    done    {answer_found}
    error   {message}

Citation integrity is preserved under streaming: the model streams answer TEXT
with [n] markers only; markers are parsed from the finished text and resolved to
real metadata in code (kb_sources/web_sources) — the model never emits source
metadata. The NOT_FOUND sentinel is intercepted via a small buffer before any
token reaches the client, so grounded refusals stream the branded fallback
instead (answer_found=false, sources=[]).
"""

from __future__ import annotations

import json
import re

from fastapi import FastAPI
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from openai import AsyncOpenAI
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

from app.db import connect
from app.graph import (
    BRANDED_FALLBACK,
    GENERATION_MODEL,
    KB_STREAM_PROMPT,
    NOT_FOUND_SENTINEL,
    SIMILARITY_THRESHOLD,
    WEB_STREAM_PROMPT,
    kb_blocks,
    kb_sources,
    tavily_search,
    web_blocks,
    web_sources,
)
from app.retriever import retrieve

app = FastAPI(title="Hybrid-RAG Engine API")

# Comma-separated origins; add your deployed frontend URL via env, e.g.
# CORS_ORIGINS=http://localhost:3000,https://your-app.vercel.app
import os as _os  # noqa: E402

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in _os.getenv("CORS_ORIGINS", "http://localhost:3000").split(",") if o.strip()],
    allow_methods=["*"],
    allow_headers=["*"],
)

_MARKER_RE = re.compile(r"\[(\d+)\]")
_MAX_HISTORY = 6

# The demo script — the UI renders these as clickable chips. One per branch
# behavior: KB multi-country, KB single source, web fallback, grounded refusal.
EXAMPLE_QUERIES = [
    "What is GitLab's parental leave policy?",
    "How much paternity leave in the UK?",
    "What is the capital of France?",
    "What is GitLab's lunar office leave policy?",
]


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    query: str
    history: list[ChatMessage] = []


@app.get("/api/health")
def health() -> dict:
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT (SELECT count(*) FROM parents), (SELECT count(*) FROM children)")
            parents, children = cur.fetchone()
        return {"status": "ok", "db": True, "parents": parents, "children": children}
    except Exception:
        return {"status": "degraded", "db": False, "parents": 0, "children": 0}


@app.get("/api/examples")
def examples() -> dict:
    return {"examples": EXAMPLE_QUERIES}


@app.post("/api/eval/answer")
async def eval_answer(req: ChatRequest) -> dict:
    """Non-streaming full pipeline state for the eval harness (step 5): the
    harness runs in a separate Python env and needs retrieved parent texts
    (RAGAS contexts) alongside the answer. Not used by the chat UI."""
    from app.graph import run_graph

    state = await run_in_threadpool(run_graph, req.query)
    result = state["result"]
    return {
        "answer": result.answer,
        "answer_found": result.answer_found,
        "sources": [s.model_dump() for s in result.sources],
        "branch": state["branch"],
        "top_similarity": state["top_similarity"],
        "threshold": SIMILARITY_THRESHOLD,
        "parents": [p.model_dump() for p in state["retrieval"].parents],
    }


@app.post("/api/chat")
async def chat(req: ChatRequest) -> EventSourceResponse:
    return EventSourceResponse(_chat_events(req))


def _event(name: str, payload: dict) -> dict:
    return {"event": name, "data": json.dumps(payload)}


async def _chat_events(req: ChatRequest):
    try:
        retrieval = await run_in_threadpool(retrieve, req.query)
        sim = retrieval.top_similarity

        if sim >= SIMILARITY_THRESHOLD:
            branch = "kb"
            system_prompt, blocks = KB_STREAM_PROMPT, kb_blocks(retrieval.parents)
        else:
            web_results = await run_in_threadpool(tavily_search, req.query)
            if web_results:
                branch = "web"
                system_prompt, blocks = WEB_STREAM_PROMPT, web_blocks(web_results)
            else:
                branch = "fallback"

        yield _event(
            "meta",
            {"branch": branch, "top_similarity": sim, "threshold": SIMILARITY_THRESHOLD},
        )

        if branch == "fallback":
            yield _event("token", {"text": BRANDED_FALLBACK})
            yield _event("sources", {"sources": []})
            yield _event("done", {"answer_found": False})
            return

        messages = [
            {"role": "system", "content": system_prompt},
            *[m.model_dump() for m in req.history[-_MAX_HISTORY:]],
            {
                "role": "user",
                "content": f"Context:\n\n{chr(10).join(blocks)}\n\nQuestion: {req.query}",
            },
        ]
        stream = await AsyncOpenAI().chat.completions.create(
            model=GENERATION_MODEL, messages=messages, stream=True
        )

        # Buffer the first few characters: if the model is emitting the
        # NOT_FOUND sentinel, no token may reach the client.
        buffer, flushed, full_text = "", False, ""
        async for chunk in stream:
            delta = chunk.choices[0].delta.content or ""
            if not delta:
                continue
            full_text += delta
            if flushed:
                yield _event("token", {"text": delta})
                continue
            buffer += delta
            stripped = buffer.lstrip()
            if NOT_FOUND_SENTINEL.startswith(stripped[: len(NOT_FOUND_SENTINEL)]):
                # Still a possible sentinel prefix — keep buffering.
                continue
            yield _event("token", {"text": buffer})
            buffer, flushed = "", True

        if not flushed and full_text.strip().startswith(NOT_FOUND_SENTINEL):
            # Grounded refusal: stream the branded fallback instead. If this was
            # a WEB attempt, correct the branch so the badge never contradicts
            # the outcome ("web" badge on a refusal). KB refusals keep the kb
            # badge deliberately — "the handbook was searched, nothing grounded".
            if branch == "web":
                print(f"[web_fallback] generation rejected web results for {req.query!r} -> correcting branch to 'fallback'", flush=True)
                yield _event(
                    "meta",
                    {"branch": "fallback", "top_similarity": sim, "threshold": SIMILARITY_THRESHOLD},
                )
            yield _event("token", {"text": BRANDED_FALLBACK})
            yield _event("sources", {"sources": []})
            yield _event("done", {"answer_found": False})
            return
        if not flushed and buffer:
            yield _event("token", {"text": buffer})

        markers = [int(m) for m in _MARKER_RE.findall(full_text)]
        sources = (
            kb_sources(markers, retrieval.parents)
            if branch == "kb"
            else web_sources(markers, web_results)
        )
        yield _event("sources", {"sources": [s.model_dump() for s in sources]})
        yield _event("done", {"answer_found": True})

    except Exception as exc:  # surface as a typed SSE event, not a broken stream
        yield _event("error", {"message": f"{type(exc).__name__}: {exc}"})
