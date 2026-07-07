"""Shared data models. Step 2: retrieval result types.

Score convention (used everywhere downstream): SIMILARITY = 1 - cosine_distance,
so higher = better, 1.0 = identical direction. Step 3's router thresholds on
this value.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class ChildHit(BaseModel):
    """A raw vector-search hit on the children table (for debugging/telemetry)."""

    chunk_id: str
    parent_id: str
    text: str
    document: str
    section: str
    similarity: float  # 1 - cosine_distance; higher = better


class RetrievedParent(BaseModel):
    """A deduped parent chunk, ranked — what generation (step 3+) consumes."""

    id: str
    text: str
    document: str
    section: str
    best_child_similarity: float  # highest similarity among this parent's hit children


class RetrievalResult(BaseModel):
    query: str
    parents: list[RetrievedParent]  # deduped, ranked by best child similarity
    top_similarity: float  # best child similarity overall — router thresholds on this
    children: list[ChildHit]  # raw hits, ranked


# --- step 3: answer pipeline output -----------------------------------------


class Source(BaseModel):
    """One cited source. `marker` matches the [n] markers inline in the answer."""

    marker: int
    document: str  # KB: relative file path; web: URL
    section: str   # KB: header path; web: page title
    chunk_id: str | None = None  # parent chunk id for KB sources, None for web
    origin: Literal["kb", "web"]


class Answer(BaseModel):
    """Final output of the answer graph. When answer_found is False, `answer`
    carries the branded human-handoff fallback text and `sources` is empty."""

    answer_found: bool
    answer: str
    sources: list[Source] = []
