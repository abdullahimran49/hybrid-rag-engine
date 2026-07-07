"""LangGraph answer pipeline: retrieve -> router -> KB generation | web fallback.

Flow:
    START -> retrieve -> [top_similarity >= SIMILARITY_THRESHOLD?]
                             yes -> generate_from_kb -> END
                             no  -> web_fallback     -> END

Anti-hallucination design, two layers:
  1. The router: weak retrieval (top child similarity below threshold) never
     reaches the KB generator at all.
  2. The KB prompt: the LLM must answer strictly from the numbered context
     blocks and set answer_found=false when they don't contain the answer —
     catching "chunks retrieved but not actually relevant".
Citations are enforced structurally: the LLM only emits [n] markers + the list
of marker numbers it used; document/section/chunk_id are attached from the
retrieval result by code, so it cannot invent sources.

When nothing grounded is available the graph returns BRANDED_FALLBACK verbatim
with answer_found=false (the `answer` field carries the fallback text so callers
can display it directly).

Entry point: answer_query(query) -> Answer.  (run_graph exposes the full state
for debugging/tests.)  No UI, no eval here — steps 4-5.
"""

from __future__ import annotations

import os
from typing import Literal, TypedDict

from dotenv import load_dotenv
from langgraph.graph import END, START, StateGraph
from openai import OpenAI
from pydantic import BaseModel

from app.retriever import retrieve
from app.schemas import Answer, RetrievalResult, Source

load_dotenv()

SIMILARITY_THRESHOLD = float(os.getenv("SIMILARITY_THRESHOLD", "0.55"))
GENERATION_MODEL = os.getenv("GENERATION_MODEL", "gpt-4o-mini")
TAVILY_MAX_RESULTS = 5

BRANDED_FALLBACK = (
    "I couldn't find this in the internal handbook. "
    "Let me connect you with a human who can help."
)

_KB_SYSTEM_PROMPT = """You are an internal knowledge assistant answering questions \
about GitLab's company handbook.

You are given numbered context blocks [1]..[N]. Rules — follow them exactly:

1. Answer STRICTLY from the context blocks. Never use outside knowledge, even if
   you know the answer. If the blocks do not contain the answer to the question,
   set answer_found=false and leave the answer empty.
2. The handbook is partitioned by country/entity, so several blocks may describe
   the SAME policy for DIFFERENT jurisdictions (e.g. UK, Switzerland, Costa Rica).
   Never merge these into one blended or averaged figure. If the question names a
   jurisdiction, answer for that jurisdiction from its block(s). If it doesn't,
   briefly note that the policy varies by country/entity and present the distinct
   answers grouped per jurisdiction, each with its own citation.
3. Every factual statement must carry an inline citation marker like [2] that
   refers to the context block it came from. Use only block numbers that exist.
4. List every block number you actually cited in used_markers.
"""

_WEB_SYSTEM_PROMPT = """You answer questions using the numbered web search results \
[1]..[N] provided as context.

1. Answer only from the provided results. If they don't contain the answer, set
   answer_found=false and leave the answer empty.
2. Every factual statement must carry an inline citation marker like [2]
   referring to the result it came from. Use only numbers that exist.
3. List every result number you actually cited in used_markers.
"""

# Streaming variants (step 4a): plain-text output so tokens can stream; the
# NOT_FOUND sentinel replaces answer_found=false and is intercepted before any
# token reaches the client. Markers [n] are parsed from the finished text and
# resolved to real sources in code. Keep the RULES in sync with the structured
# prompts above.
NOT_FOUND_SENTINEL = "NOT_FOUND"

KB_STREAM_PROMPT = f"""You are an internal knowledge assistant answering questions \
about GitLab's company handbook.

You are given numbered context blocks [1]..[N]. Rules — follow them exactly:

1. Answer STRICTLY from the context blocks. Never use outside knowledge, even if
   you know the answer. If the blocks do not contain the answer to the question,
   output exactly {NOT_FOUND_SENTINEL} and nothing else.
2. The handbook is partitioned by country/entity, so several blocks may describe
   the SAME policy for DIFFERENT jurisdictions (e.g. UK, Switzerland, Costa Rica).
   Never merge these into one blended or averaged figure. If the question names a
   jurisdiction, answer for that jurisdiction from its block(s). If it doesn't,
   briefly note that the policy varies by country/entity and present the distinct
   answers grouped per jurisdiction, each with its own citation.
3. Every factual statement must carry an inline citation marker like [2] that
   refers to the context block it came from. Use only block numbers that exist.
4. Output only the answer text (with inline [n] markers) — no preamble, no
   source list at the end.
"""

WEB_STREAM_PROMPT = f"""You answer questions using the numbered web search results \
[1]..[N] provided as context.

1. Answer only from the provided results. If they don't contain the answer,
   output exactly {NOT_FOUND_SENTINEL} and nothing else.
2. Every factual statement must carry an inline citation marker like [2]
   referring to the result it came from. Use only numbers that exist.
3. Output only the answer text (with inline [n] markers) — no preamble, no
   source list at the end.
"""


class _Draft(BaseModel):
    """LLM-facing structured output; final Answer is assembled in code."""

    answer_found: bool
    answer: str
    used_markers: list[int]


class GraphState(TypedDict, total=False):
    query: str
    retrieval: RetrievalResult
    top_similarity: float
    branch: str  # "generate_from_kb" | "web_fallback" (debug/telemetry)
    result: Answer


def _not_found() -> Answer:
    return Answer(answer_found=False, answer=BRANDED_FALLBACK, sources=[])


# --- shared helpers (used by the graph nodes AND the streaming API) ----------


def kb_blocks(parents) -> list[str]:
    return [
        f"[{i}] (document: {p.document} | section: {p.section})\n{p.text}"
        for i, p in enumerate(parents, start=1)
    ]


def web_blocks(results: list[dict]) -> list[str]:
    return [
        f"[{i}] (url: {r['url']} | title: {r.get('title', '')})\n{r['content']}"
        for i, r in enumerate(results, start=1)
    ]


def tavily_search(query: str) -> list[dict]:
    """Search Tavily; [] when the key is absent, the call fails, or nothing
    useful comes back (callers treat [] as 'use the branded fallback')."""
    api_key = os.getenv("TAVILY_API_KEY")
    print(f"[tavily] key loaded: {bool(api_key)}", flush=True)
    if not api_key:
        return []
    try:
        from tavily import TavilyClient

        raw = TavilyClient(api_key=api_key).search(query, max_results=TAVILY_MAX_RESULTS)
        results = raw["results"]
        print(
            f"[tavily] query={query!r} -> {len(results)} raw result(s): "
            + "; ".join(f"{r.get('url', '?')} (content {len(r.get('content') or '')} chars)" for r in results),
            flush=True,
        )
    except Exception as exc:
        print(f"[tavily] query={query!r} EXCEPTION {type(exc).__name__}: {exc}", flush=True)
        return []
    usable = [r for r in results if r.get("content")]
    print(f"[tavily] usable results (non-empty content): {len(usable)}", flush=True)
    return usable


def kb_sources(markers: list[int], parents) -> list[Source]:
    """Resolve cited marker numbers to real parent metadata. Out-of-range
    markers are dropped — the model cannot invent a source."""
    valid = range(1, len(parents) + 1)
    return [
        Source(
            marker=m,
            document=parents[m - 1].document,
            section=parents[m - 1].section,
            chunk_id=parents[m - 1].id,
            origin="kb",
        )
        for m in sorted(set(markers))
        if m in valid
    ]


def web_sources(markers: list[int], results: list[dict]) -> list[Source]:
    valid = range(1, len(results) + 1)
    return [
        Source(
            marker=m,
            document=results[m - 1]["url"],
            section=results[m - 1].get("title", ""),
            chunk_id=None,
            origin="web",
        )
        for m in sorted(set(markers))
        if m in valid
    ]


def _generate(system_prompt: str, query: str, blocks: list[str]) -> _Draft:
    client = OpenAI()
    context = "\n\n".join(blocks)
    completion = client.chat.completions.parse(
        model=GENERATION_MODEL,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"Context:\n\n{context}\n\nQuestion: {query}"},
        ],
        response_format=_Draft,
    )
    return completion.choices[0].message.parsed


# --- nodes -------------------------------------------------------------------


def retrieve_node(state: GraphState) -> GraphState:
    result = retrieve(state["query"])
    return {"retrieval": result, "top_similarity": result.top_similarity}


def route(state: GraphState) -> Literal["generate_from_kb", "web_fallback"]:
    if state["top_similarity"] >= SIMILARITY_THRESHOLD:
        return "generate_from_kb"
    return "web_fallback"


def generate_from_kb(state: GraphState) -> GraphState:
    parents = state["retrieval"].parents
    draft = _generate(_KB_SYSTEM_PROMPT, state["query"], kb_blocks(parents))

    if not draft.answer_found or not draft.answer.strip():
        return {"branch": "generate_from_kb", "result": _not_found()}

    return {
        "branch": "generate_from_kb",
        "result": Answer(
            answer_found=True,
            answer=draft.answer,
            sources=kb_sources(draft.used_markers, parents),
        ),
    }


def web_fallback(state: GraphState) -> GraphState:
    results = tavily_search(state["query"])
    if not results:
        return {"branch": "web_fallback", "result": _not_found()}

    draft = _generate(_WEB_SYSTEM_PROMPT, state["query"], web_blocks(results))

    if not draft.answer_found or not draft.answer.strip():
        return {"branch": "web_fallback", "result": _not_found()}

    return {
        "branch": "web_fallback",
        "result": Answer(
            answer_found=True,
            answer=draft.answer,
            sources=web_sources(draft.used_markers, results),
        ),
    }


# --- graph -------------------------------------------------------------------


def build_graph():
    builder = StateGraph(GraphState)
    builder.add_node("retrieve", retrieve_node)
    builder.add_node("generate_from_kb", generate_from_kb)
    builder.add_node("web_fallback", web_fallback)
    builder.add_edge(START, "retrieve")
    builder.add_conditional_edges("retrieve", route)
    builder.add_edge("generate_from_kb", END)
    builder.add_edge("web_fallback", END)
    return builder.compile()


_graph = build_graph()


def run_graph(query: str) -> GraphState:
    """Run the full graph and return the final state (incl. branch + similarity)."""
    return _graph.invoke({"query": query})


def answer_query(query: str) -> Answer:
    """The one clean entry point: question in, structured grounded Answer out."""
    return run_graph(query)["result"]
