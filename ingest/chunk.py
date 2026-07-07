"""Parent-child chunker.

Strategy (the hero feature of this engine):
1. Split each markdown page BY HEADERS (#, ##, ###) so every parent chunk is a
   semantically coherent section. The section's header path (page title +
   headers, e.g. "Benefits > PTO > Public holidays") travels with every chunk.
2. Any header section longer than PARENT_MAX_CHARS (~2000) is sub-split into
   ~2000-char parents with NO overlap (parents must not duplicate content —
   they are what the LLM reads).
3. Each parent is split into ~400-char children with ~80-char overlap using
   RecursiveCharacterTextSplitter. Children are what gets embedded/searched.

IDs are stable uuid5 values derived from (document | section | sequence), so
re-chunking unchanged input yields identical ids.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from langchain_text_splitters import (
    MarkdownHeaderTextSplitter,
    RecursiveCharacterTextSplitter,
)

from ingest.load_docs import HandbookDoc

PARENT_MAX_CHARS = 2000
CHILD_CHARS = 400
CHILD_OVERLAP = 80

_ID_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "hybrid-rag-engine")

_HEADERS = [("#", "h1"), ("##", "h2"), ("###", "h3")]

# strip_headers=False keeps the heading line inside the parent text, which
# helps the LLM see what section it is reading.
_header_splitter = MarkdownHeaderTextSplitter(_HEADERS, strip_headers=False)

_parent_splitter = RecursiveCharacterTextSplitter(
    chunk_size=PARENT_MAX_CHARS,
    chunk_overlap=0,
    separators=["\n\n", "\n", ". ", " ", ""],
)

_child_splitter = RecursiveCharacterTextSplitter(
    chunk_size=CHILD_CHARS,
    chunk_overlap=CHILD_OVERLAP,
    separators=["\n\n", "\n", ". ", " ", ""],
)


@dataclass
class ParentChunk:
    id: str
    text: str
    document: str
    section: str


@dataclass
class ChildChunk:
    chunk_id: str
    parent_id: str
    text: str
    document: str
    section: str


def _stable_id(*parts: object) -> str:
    return str(uuid.uuid5(_ID_NAMESPACE, "|".join(str(p) for p in parts)))


def chunk_document(doc: HandbookDoc) -> tuple[list[ParentChunk], list[ChildChunk]]:
    parents: list[ParentChunk] = []
    children: list[ChildChunk] = []

    for header_doc in _header_splitter.split_text(doc.text):
        headers = [header_doc.metadata[k] for k in ("h1", "h2", "h3") if k in header_doc.metadata]
        section = " > ".join([doc.title, *headers]) if headers else doc.title

        # Sub-split oversized header sections into <=2000-char parents, no overlap.
        texts = (
            _parent_splitter.split_text(header_doc.page_content)
            if len(header_doc.page_content) > PARENT_MAX_CHARS
            else [header_doc.page_content]
        )
        for text in texts:
            text = text.strip()
            if not text:
                continue
            seq = len(parents)
            parent = ParentChunk(
                id=_stable_id(doc.document, section, seq),
                text=text,
                document=doc.document,
                section=section,
            )
            parents.append(parent)

            for j, child_text in enumerate(_child_splitter.split_text(text)):
                child_text = child_text.strip()
                if not child_text:
                    continue
                children.append(
                    ChildChunk(
                        chunk_id=_stable_id(parent.id, j),
                        parent_id=parent.id,
                        text=child_text,
                        document=doc.document,
                        section=section,
                    )
                )

    return parents, children


def chunk_all(docs: list[HandbookDoc]) -> tuple[list[ParentChunk], list[ChildChunk]]:
    parents: list[ParentChunk] = []
    children: list[ChildChunk] = []
    for doc in docs:
        p, c = chunk_document(doc)
        parents.extend(p)
        children.extend(c)
    return parents, children
