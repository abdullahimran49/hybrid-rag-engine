"""Step-3 acceptance check: run the answer graph on the four calibration queries.

    python -m scripts.test_graph            # the four standard queries
    python -m scripts.test_graph "custom"   # any single query

Prints, per query: top_similarity, the branch the router chose, and the full
Answer JSON.
"""

from __future__ import annotations

import sys

from app.graph import SIMILARITY_THRESHOLD, run_graph

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

STANDARD_QUERIES = [
    "What is GitLab's parental leave policy?",
    "How much paternity leave do UK employees get?",
    "What is the capital of France?",
    "What is GitLab's policy on lunar office leave?",
]


def run(query: str) -> None:
    state = run_graph(query)
    sim = state["top_similarity"]
    margin = sim - SIMILARITY_THRESHOLD
    print("=" * 78)
    print(f'query: "{query}"')
    print(
        f"top_similarity: {sim:.4f}  threshold: {SIMILARITY_THRESHOLD}  "
        f"margin: {margin:+.4f}  ->  branch: {state['branch']}"
    )
    print(state["result"].model_dump_json(indent=2))


if __name__ == "__main__":
    queries = sys.argv[1:] or STANDARD_QUERIES
    for q in queries:
        run(q)
