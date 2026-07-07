"""Parent-child retriever — the hero retrieval pattern.

Search on CHILDREN for precision, return PARENTS for context:
1. embed the query (same model/dims as ingestion, via ingest.embed_and_store),
2. top-k nearest children by cosine distance (HNSW index),
3. dedupe their parent_ids, fetch parents, rank each parent by its
   best (highest-similarity) child.

Score convention: pgvector's `<=>` operator returns cosine DISTANCE
(0 = identical, 2 = opposite). We expose SIMILARITY = 1 - distance everywhere,
so higher = better. Step 3's router thresholds on `top_similarity`.

Retrieval only — no generation, no thresholds, no fallback (those are step 3+).
"""

from __future__ import annotations

from pgvector import Vector

from app.db import connect
from app.schemas import ChildHit, RetrievalResult, RetrievedParent
from ingest.embed_and_store import embed_texts

# ORDER BY embedding <=> %s (ascending distance) is the form pgvector's HNSW
# index accelerates; the similarity column is derived from the same expression.
_CHILD_SEARCH_SQL = """
SELECT chunk_id, parent_id, text, document, section,
       1 - (embedding <=> %(q)s) AS similarity
FROM children
ORDER BY embedding <=> %(q)s
LIMIT %(k)s
"""

_PARENTS_SQL = """
SELECT id, text, document, section
FROM parents
WHERE id = ANY(%(ids)s)
"""


def retrieve(query: str, k: int = 8) -> RetrievalResult:
    """Embed `query`, find the k nearest child chunks, return their deduped
    parents ranked by best child similarity (plus raw child hits for debugging)."""
    qvec = Vector(embed_texts([query])[0])

    with connect() as conn, conn.cursor() as cur:
        cur.execute(_CHILD_SEARCH_SQL, {"q": qvec, "k": k})
        children = [
            ChildHit(
                chunk_id=chunk_id,
                parent_id=parent_id,
                text=text,
                document=document,
                section=section,
                similarity=similarity,
            )
            for chunk_id, parent_id, text, document, section, similarity in cur.fetchall()
        ]

        # Dedupe parents, keeping the best child similarity per parent. Children
        # arrive ranked, so first occurrence of a parent_id is its best score.
        best: dict[str, float] = {}
        for hit in children:
            best.setdefault(hit.parent_id, hit.similarity)

        parents: list[RetrievedParent] = []
        if best:
            cur.execute(_PARENTS_SQL, {"ids": list(best)})
            rows = {row[0]: row for row in cur.fetchall()}
            # Preserve ranking: iterate parent_ids in best-child order.
            for pid in sorted(best, key=best.get, reverse=True):
                _, text, document, section = rows[pid]
                parents.append(
                    RetrievedParent(
                        id=pid,
                        text=text,
                        document=document,
                        section=section,
                        best_child_similarity=best[pid],
                    )
                )

    return RetrievalResult(
        query=query,
        parents=parents,
        top_similarity=children[0].similarity if children else 0.0,
        children=children,
    )
