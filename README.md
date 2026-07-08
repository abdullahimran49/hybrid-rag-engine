# Hybrid-RAG Engine

### ▶ [Live demo — handbook-assistant.vercel.app](https://handbook-assistant.vercel.app)

Internal knowledge assistant over the [GitLab Handbook](https://handbook.gitlab.com):
answers strictly from the handbook with exact citations, falls back to Tavily web
search when the KB doesn't cover a question, and refuses when nothing grounded is
available.

> **Note:** the demo runs on free tiers that sleep when idle — the first request
> after a nap takes ~30–50s to wake (the header status dot shows "Offline" until
> then). Give it a moment on first load.

| | |
|---|---|
| 🖥️ **Live demo** | https://handbook-assistant.vercel.app |
| ⚙️ **Backend API** | https://abdxrep-hybrid-rag-api.hf.space/api/health |

![Answer with citations and source drawer](docs/screenshots/03-source-drawer.png)

*Every claim carries a clickable citation; opening one reveals the exact source document, section path, and chunk id — the answer is fully traceable to the handbook.*

**Hero feature — parent-child chunking:** documents are header-split into large
*parent* chunks (semantically coherent sections, fed to the LLM) and each parent is
sub-split into small *child* chunks (~400 chars, embedded with
`text-embedding-3-small`). Search happens on children for precision; generation
happens on parents for coverage.

**Measured quality (RAGAS + custom eval over 41 questions):** 0.95 faithfulness,
100% refusal accuracy on hallucination-trap questions, 93% retrieval hit rate.
See [Evaluation](#evaluation-step-5).

**Stack:** Next.js (UI) · FastAPI + SSE streaming · LangGraph (router) ·
PostgreSQL + pgvector · OpenAI embeddings · Tavily (web fallback) · RAGAS (eval).
Deployed free on Vercel · Hugging Face Spaces · Neon.

## Screenshots

| Empty state | Grounded answer + citations |
|---|---|
| ![Empty state](docs/screenshots/01-empty-state.png) | ![Answer with citations](docs/screenshots/02-answer-citations.png) |

## Repo layout

```
├── docker-compose.yml    Postgres 17 + pgvector
├── db/init/              schema applied on first container start
├── ingest/
│   ├── load_docs.py      download + load handbook markdown subset
│   ├── chunk.py          parent-child splitter (headers -> parents -> children)
│   └── embed_and_store.py  embed children, write both tables, print summary
├── app/                  (stubs) FastAPI + retriever + LangGraph — later steps
├── chat/                 (stub) Chainlit UI — later step
├── eval/                 (stub) RAGAS — later step
└── docs/handbook/        downloaded markdown lands here (gitignored-able)
```

## Setup (ingestion)

Requires Docker and Python 3.11+.

```bash
# 1. deps
python -m venv .venv
.venv\Scripts\activate            # Windows  (Linux/macOS: source .venv/bin/activate)
pip install -r requirements.txt

# 2. config
copy .env.example .env            # then set OPENAI_API_KEY

# 3. database (pgvector extension + schema created automatically on first start)
docker compose up -d

# 4. download the handbook subset (~43 pages by default, see scope below)
python -m ingest.load_docs

# 5. ingest: chunk -> embed children -> store parents + children
python -m ingest.embed_and_store
```

The ingestion prints a summary: `# documents, # parents, # children, avg
children-per-parent`. Add `--dry-run` to chunk without touching OpenAI or Postgres.

### Sanity check

```bash
docker exec -it hybrid-rag-db psql -U rag -d ragdb -c "
SELECT c.chunk_id, c.section, left(c.text, 60) AS child_text,
       vector_dims(c.embedding) AS dims, p.id AS parent_id, left(p.text, 60) AS parent_text
FROM children c JOIN parents p ON p.id = c.parent_id
WHERE c.embedding IS NOT NULL LIMIT 3;"
```

## Retriever (step 2)

`app/retriever.py` implements the parent-child pattern: `retrieve(query, k=8)`
embeds the query (same model/config as ingestion), finds the top-k child chunks
by cosine similarity (HNSW), then returns their **deduped parents** ranked by
best child similarity. **Score convention: similarity = 1 − cosine_distance
(higher = better)** — the step-3 router thresholds on `top_similarity`.

```bash
python -m scripts.test_retriever "How does GitLab's paid family leave work?"
```

Calibration so far: on-topic queries score ~0.78 top similarity; off-topic
("capital of France") ~0.36.

## Answer graph (step 3)

`app/graph.py` — LangGraph pipeline: `retrieve` → router on `top_similarity`
(env `SIMILARITY_THRESHOLD`, default 0.55) → `generate_from_kb` (strict grounded
generation, gpt-4o-mini, OpenAI structured outputs) or `web_fallback` (Tavily;
branded human-handoff fallback if no key / no results / nothing grounded).

Entry point: `answer_query(query) -> Answer` (see `app/schemas.py`):
`{answer_found, answer, sources: [{marker, document, section, chunk_id, origin}]}`.
Citations are attached in code from the LLM's marker numbers, so sources can't be
invented. Multi-jurisdiction handbook content is answered per country/entity,
never blended.

```bash
python -m scripts.test_graph                       # 4 calibration queries
python -m scripts.test_graph "your own question"
```

Calibration: on-topic 0.73–0.82 (KB branch), off-topic ~0.36 (web branch).
Plausible-but-absent topics can score ~0.72 — the router can't catch those; the
strict grounding prompt refuses them (answer_found=false).

## API (step 4a)

```bash
uvicorn app.main:app --reload        # http://127.0.0.1:8000
```

- `POST /api/chat` `{"query": str, "history": [{role, content}]?}` — SSE stream:
  `meta` (branch + top_similarity + threshold, sent first) → `token` (incremental
  answer text) → `sources` (real citation metadata, attached in code) → `done`
  (`answer_found`); `error` on failure.
- `GET /api/health` — `{status, db, parents, children}`.
- `GET /api/examples` — the four demo questions (one per branch behavior).

CORS allows `http://localhost:3000` (Next.js dev server, step 4b).

## Chat UI (step 4b)

Next.js 16 (App Router, TypeScript) in `web/`. Streams the SSE chat, renders
[n] citation markers as clickable pills that open a source drawer (document,
section path, chunk id, origin badge), branch badges per answer, live health
dot, light/dark, responsive.

```bash
cd web
npm install
npm run dev          # http://localhost:3000 (backend CORS already allows this)
```

API base is `NEXT_PUBLIC_API_BASE` (defaults to `http://127.0.0.1:8000`). No
secrets in the frontend. Colors/spacing live in `web/app/globals.css` tokens;
copy lives in `components/Chat.tsx` (empty state) and `components/Header.tsx`.

## Evaluation (step 5)

41 curated questions (`eval/questions.json`: 29 in-KB with ground-truth
document+section labels, 8 out-of-scope, 4 plausible-but-absent) scored against
the live pipeline. The harness runs in its own Python 3.11 env (`.venv-eval`,
see `eval/requirements-eval.txt` — ragas's compiled deps lack 3.14 Windows
wheels) and talks to the API over HTTP:

```bash
py -V:Astral/CPython3.11.14 -m venv .venv-eval
.venv-eval\Scripts\python -m pip install -r eval/requirements-eval.txt
# backend running, then:
.venv-eval\Scripts\python -m eval.run_eval          # writes eval/report.html
```

Latest run: faithfulness **0.95**, answer relevancy 0.81, retrieval hit rate
93% (doc) / 86% (doc+section), refusal accuracy **12/12** including 4/4 on
plausible-but-absent trick questions. Full per-question table in
[eval/report.html](eval/report.html).

## Dataset scope & scaling up

The handbook lives in `gitlab-com/content-sites/handbook` under
`content/handbook/` (the old `www-gitlab-com/source/handbook` path is retired).
`load_docs.py` downloads **only the configured section subtrees** via the GitLab
archive API — never the whole repo.

Default scope (set in `.env` / `HANDBOOK_SECTIONS`): `total-rewards`,
`communication`, `people-policies`, `values`. To scale up, append sections (e.g.
`engineering`, `people-group`, `security`) to `HANDBOOK_SECTIONS`, then re-run
steps 4–5.

## Idempotency

`embed_and_store.py` does a **full refresh**: it `TRUNCATE`s both tables and
re-inserts, so re-running never duplicates rows. Chunk ids are stable uuid5s
(derived from document + section + sequence), so this can later be switched to
`ON CONFLICT` upserts for incremental ingestion.

## Chunking parameters

| | size | overlap | split by |
|---|---|---|---|
| parents | header section, sub-split at ~2000 chars | 0 | `#`/`##`/`###`, then recursive |
| children | ~400 chars | ~80 | recursive |

Every chunk carries `document` (source file), `section` (header path, e.g.
`Benefits > PTO > Public holidays`), and a stable id; children keep `parent_id`.
Only children are embedded (1536 dims), indexed with HNSW cosine.
