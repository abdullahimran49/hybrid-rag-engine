"""Postgres connection helper — the one place connection config lives.

Both ingestion and the retriever use this; later steps (FastAPI) can swap in a
pool here without touching callers.
"""

from __future__ import annotations

import os

import psycopg
from dotenv import load_dotenv
from pgvector.psycopg import register_vector

load_dotenv()


def conninfo() -> str:
    return (
        f"host={os.getenv('POSTGRES_HOST', 'localhost')} "
        f"port={os.getenv('POSTGRES_PORT', '5432')} "
        f"user={os.getenv('POSTGRES_USER', 'rag')} "
        f"password={os.getenv('POSTGRES_PASSWORD', 'ragpass')} "
        f"dbname={os.getenv('POSTGRES_DB', 'ragdb')}"
    )


def connect() -> psycopg.Connection:
    """Open a connection with the pgvector type adapter registered."""
    conn = psycopg.connect(conninfo())
    register_vector(conn)
    return conn
