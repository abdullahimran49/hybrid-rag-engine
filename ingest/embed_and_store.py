"""Embed child chunks and store parents + children in Postgres/pgvector.

Run the full pipeline (load -> chunk -> embed -> store):

    python -m ingest.embed_and_store            # full ingestion
    python -m ingest.embed_and_store --dry-run  # chunk only: no DB, no API calls

Idempotency: each run TRUNCATEs both tables and re-inserts everything (full
refresh). This is the simplest safe strategy for a corpus this size — re-running
never duplicates rows. Chunk ids are stable uuid5s, so switching to ON CONFLICT
upserts later is a one-line change if incremental ingestion is ever needed.

Only CHILDREN are embedded (text-embedding-3-small, 1536 dims), in batches.
Parents are stored as plain text for the generation stage.
"""

from __future__ import annotations

import argparse
import os
import sys

from dotenv import load_dotenv

from ingest.chunk import ChildChunk, ParentChunk, chunk_all
from ingest.load_docs import load_documents

load_dotenv()

EMBED_MODEL = "text-embedding-3-small"
EMBED_DIMS = 1536
EMBED_BATCH = 256


def embed_texts(texts: list[str], progress: bool = False) -> list[list[float]]:
    """Embed texts with text-embedding-3-small, batched. Single source of truth
    for embedding config — the retriever reuses this for queries so query and
    corpus vectors can never diverge."""
    from openai import OpenAI

    client = OpenAI()
    starts: object = range(0, len(texts), EMBED_BATCH)
    if progress:
        from tqdm import tqdm

        starts = tqdm(starts, desc="embedding", unit="batch")
    vectors: list[list[float]] = []
    for start in starts:
        batch = texts[start : start + EMBED_BATCH]
        resp = client.embeddings.create(model=EMBED_MODEL, input=batch, dimensions=EMBED_DIMS)
        vectors.extend(d.embedding for d in resp.data)
    return vectors


def embed_children(children: list[ChildChunk]) -> list[list[float]]:
    return embed_texts([c.text for c in children], progress=True)


def store(parents: list[ParentChunk], children: list[ChildChunk], vectors: list[list[float]]) -> None:
    from pgvector import Vector

    from app.db import connect

    with connect() as conn:
        with conn.cursor() as cur:
            # Full refresh: safe to re-run without duplicating (see module docstring).
            cur.execute("TRUNCATE children, parents RESTART IDENTITY")
            cur.executemany(
                "INSERT INTO parents (id, text, document, section, n_chars) VALUES (%s, %s, %s, %s, %s)",
                [(p.id, p.text, p.document, p.section, len(p.text)) for p in parents],
            )
            cur.executemany(
                "INSERT INTO children (chunk_id, parent_id, text, embedding, document, section) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                [
                    (c.chunk_id, c.parent_id, c.text, Vector(v), c.document, c.section)
                    for c, v in zip(children, vectors)
                ],
            )
        conn.commit()


def print_summary(n_docs: int, parents: list[ParentChunk], children: list[ChildChunk]) -> None:
    avg = len(children) / len(parents) if parents else 0.0
    print("\n=== ingestion summary ===")
    print(f"documents:           {n_docs}")
    print(f"parents:             {len(parents)}")
    print(f"children:            {len(children)}")
    print(f"children per parent: {avg:.2f}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true", help="chunk only; skip embedding and DB writes")
    args = ap.parse_args()

    docs = load_documents()
    parents, children = chunk_all(docs)

    if args.dry_run:
        print_summary(len(docs), parents, children)
        print("(dry run: nothing embedded or stored)")
        return

    if not os.getenv("OPENAI_API_KEY"):
        sys.exit("OPENAI_API_KEY is not set — copy .env.example to .env and fill it in.")

    vectors = embed_children(children)
    store(parents, children, vectors)
    print_summary(len(docs), parents, children)
    print("stored to Postgres.")


if __name__ == "__main__":
    main()
