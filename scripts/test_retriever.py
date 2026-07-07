"""Manual retriever check: python -m scripts.test_retriever "your question" [k]

Prints the raw child hits (similarity + section), then the deduped parents that
would be handed to the LLM.
"""

from __future__ import annotations

import sys

from app.retriever import retrieve

# Windows consoles default to cp1252, which chokes on handbook unicode.
sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def run(query: str, k: int = 8) -> None:
    r = retrieve(query, k=k)
    print(f'\nquery: "{r.query}"   (k={k})')
    print(f"top child similarity: {r.top_similarity:.4f}")

    print(f"\n--- child hits ({len(r.children)}) ---")
    for hit in r.children:
        snippet = hit.text[:70].replace("\n", " ")
        print(f"  {hit.similarity:.4f}  [{hit.section}]  {snippet}...")

    print(f"\n--- deduped parents ({len(r.parents)}) -> LLM ---")
    for p in r.parents:
        print(f"  {p.best_child_similarity:.4f}  {p.document}")
        print(f"          [{p.section}]  ({len(p.text)} chars)")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit('usage: python -m scripts.test_retriever "your question" [k]')
    run(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 8)
