# LangGraph RAG — Backend

Retrieval-augmented generation backend with PDF ingestion, live faithfulness evaluation, and a built-in query log dashboard.

**The problem it targets:** product-specification Q&A over a crawled website. The hard failure there is not hallucination but *mis-attribution*: an answer that is grounded in the retrieved text but assigns a spec to the wrong product, because one chunk mixed two products. A plain faithfulness check passes those answers.

**What is in it:**

- **Eval first.** Every live query is scored by an LLM judge on four metrics in parallel: faithfulness, relevance, context (retrieval quality) and attribution (is each spec tied to the right product). A query passes only if all four reach `EVAL_PASS_THRESHOLD`. Scores show as chips on the dashboard.
- **Deterministic counterweight to judge noise.** A golden regression suite (`python-backend/tests/test_golden.py`) checks `expect_contains` and `expect_not_contains` per question, so cross-product contamination fails a test instead of depending on a judge score.
- **Hybrid retrieval.** Dense Qdrant search fused with IDF keyword re-ranking through reciprocal rank fusion (`HYBRID_SEARCH`).
- **Provider-agnostic generation.** The LLM is selected by config (`google_genai`, `anthropic`, `openai`, `groq`) through `init_chat_model`; the judge reuses the same path.
- **Ingestion with limits.** PDF/text upload and a BFS same-domain web crawler with hard depth/page ceilings, a survey mode to size a section before ingesting it, and retrying embeddings so one transient error does not abort a crawl.
- **Tracing.** Langfuse traces per query (graph nodes, latency, token cost).

- **LangGraph / FastAPI** (`python-backend`) is the primary interface — query, PDF/text ingestion, retrieval, and answer generation all run here
- **Qdrant** stores 768-dimensional vector embeddings
- **Gemini** provides embeddings (`gemini-embedding-001`) and LLM responses (`gemini-2.5-flash`)
- **SQLite** persists every live query and its faithfulness score inside the backend container
- **Langfuse** receives per-query traces (graph nodes, latency, token cost)

> **Quick links once running:**
> | UI | URL |
> |----|-----|
> | Query log dashboard | http://localhost:8000/dashboard |
> | FastAPI docs (Swagger) | http://localhost:8000/docs |
> | Qdrant vector browser | http://localhost:6333/dashboard |

---

## Architecture

```
FastAPI backend (agent:8000) — primary interface
│
├── POST /ingest/file                 ← PDF/text upload
│       extract → chunk → embed (Gemini) → upsert to Qdrant
│
└── POST /invoke                       ← query
        │
        ├── validate query, default session_id, attach Langfuse trace
        ├── LangGraph: resolve_scope → retrieve → generate
        │         resolve_scope:       scope retrieval to source_id if provided
        │         retrieve_documents:  embed query → Qdrant similarity search
        │         generate_answer:     Gemini Flash → grounded answer
        │            │
        │            └── Qdrant (http://qdrant:6333)
        │
        └── [background] insert_query  → SQLite query_log table
                      stores query + answer + chunks + run_id

POST /ingest/web crawls a domain (BFS) → extract → chunk → embed → Qdrant.

─── daily, in-process (APScheduler) ──────────────────────────────────────────

Faithfulness evaluator (app/core/evaluator.py)
        │
        ├── fetch unscored rows (eval_verdict = '')
        ├── for each row:
        │     Gemini Flash judge → 0–10 faithfulness score
        │     write score back to SQLite
        │     (rows with no answer / no context → SKIP)
        └── done    # also triggerable on demand via POST /eval-run
```

---

## Prerequisites

- [Docker](https://docs.docker.com/get-docker/) + Docker Compose v2
- A [Gemini API key](https://aistudio.google.com/apikey)
- (Optional) A [Langfuse account](https://cloud.langfuse.com/) for query tracing

---

## Quick Start

### 1. Configure secrets

```bash
cp .env.keys.example .env.keys
```

Edit `.env.keys`:

```bash
GEMINI_API_KEY=<your-key>
LANGFUSE_PUBLIC_KEY=<pk-...>   # optional — enables Langfuse tracing
LANGFUSE_SECRET_KEY=<sk-...>
```

### 2. Start the backend services

```bash
make start
```

| Service | URL | Notes |
|---------|-----|-------|
| LangGraph backend | http://localhost:8000 | FastAPI + LangGraph agent |
| Qdrant REST | http://localhost:6333 | Vector DB |
| Query log dashboard | http://localhost:8000/dashboard | Live query + eval viewer |

On first start, `qdrant-init` creates the `rag_documents` collection (768-dim, Cosine). Idempotent on restart.

### 3. Ingest a document

```bash
# a PDF or text file…
curl -X POST http://localhost:8000/ingest/file \
  -F "file=@/path/to/your/document.pdf"

# …or crawl a website (BFS within the domain)
curl -X POST http://localhost:8000/ingest/web \
  -H "Content-Type: application/json" \
  -d '{"url": "https://example.com", "max_depth": 2, "max_pages": 50}'
```

Returns the generated `source_id`, the `source_name`, and the chunk count.

### 4. Query the RAG

```bash
curl -X POST http://localhost:8000/invoke \
  -H "Content-Type: application/json" \
  -d '{"query": "What is this document about?"}'
```

Optional fields in the request body:

| Field | Description |
|-------|-------------|
| `query` | The user's question (required) |
| `session_id` | Conversation ID — threads multiple turns together |
| `source_id` | Scope retrieval to a single ingested document |

Every query is automatically logged to the database. Open the dashboard to see it:

```
http://localhost:8000/dashboard
```

### 5. Faithfulness evaluation

The evaluator runs automatically inside the backend once a day at `EVAL_DAILY_HOUR` (03:00 UTC by default; set `EVAL_ENABLED=false` to disable, or blank out `EVAL_DAILY_HOUR` to fall back to `EVAL_INTERVAL_MINUTES`). It scores every logged query for hallucination and writes the result to SQLite. To score pending rows immediately:

```bash
curl -X POST http://localhost:8000/eval-run
```

---

## Dashboard

### Query log — http://localhost:8000/dashboard

Live view of every query, its generated answer, and its faithfulness evaluation.

| Column | Description |
|--------|-------------|
| Query | The user's question (truncated) |
| Answer | The generated answer (truncated) |
| Score | Faithfulness score 0–10 with visual bar (green ≥7, yellow ≥4, red <4) |
| Verdict | PASS / FAIL / SKIP / Pending |
| Issues | Gemini's list of unsupported claims (empty if PASS) |
| Run ID | Click to copy → use to find the linked trace in Langfuse |
| Queried | When the query was made |
| Evaluated | When the faithfulness score was written |

Filter buttons at the top let you view All / PASS / FAIL / Pending / SKIP rows. The page auto-refreshes every 60 seconds.

### FastAPI Swagger UI — http://localhost:8000/docs

Auto-generated interactive API docs. Useful for testing `/invoke`, browsing the eval queue, or manually patching an eval result without curl.

### Qdrant vector browser — http://localhost:6333/dashboard

Built-in Qdrant UI. Browse the `rag_documents` collection, inspect individual vector payloads, and verify documents were ingested correctly.

---

## Evaluation

Two complementary layers — automatic LLM-judge scoring on live traffic, and a deterministic golden regression suite.

**Live metrics (`app/core/evaluator.py`).** Every `/invoke` logs `{query, answer, chunks}` to SQLite as a background task. Once a day (fixed-hour cron, or `POST /eval-run` on demand) the evaluator scores each unscored row on four LLM-judge metrics, in parallel:

| Metric | Question it answers |
|--------|---------------------|
| `faithfulness` | Is the answer grounded in the retrieved context? |
| `relevance` | Does the answer actually address the question? |
| `context` | Were the retrieved chunks on-target (retrieval quality)? |
| `attribution` | Is each spec tied to the **correct product**? (faithfulness misses this) |

Each metric passes at/above `EVAL_PASS_THRESHOLD`; the overall verdict is `PASS` only if all pass. Per-metric scores show as `F`/`R`/`C`/`A` chips on the dashboard. Set `EVAL_ENABLED=false` to disable — zero effect on the query path.

**Golden regression suite (`tests/test_golden.py`).** A curated set of `(question → expected/forbidden substrings)` in `tests/golden/product_specs.jsonl`, run against the live backend. `expect_not_contains` deterministically catches cross-product contamination. Skipped until you populate it after ingesting your catalog.

---

## Backend API

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| `POST` | `/invoke` | API key | Run a RAG query (logs automatically) |
| `POST` | `/ingest/file` | API key | Upload a PDF/text file → chunk, embed, index |
| `POST` | `/ingest/text` | API key | Ingest raw text → chunk, embed, index |
| `POST` | `/ingest/web` | API key | Crawl a domain (BFS) → extract, chunk, embed, index |
| `GET` | `/documents` | API key | List indexed documents |
| `GET` | `/health` | none | Health check |
| `POST` | `/eval-run` | none | Trigger a faithfulness-evaluation pass now |
| `GET` | `/eval-queue` | none | Fetch unscored rows |
| `PATCH` | `/eval-result/{id}` | none | Write faithfulness score back |
| `GET` | `/eval-results` | none | All rows with scores (JSON) |
| `POST` | `/log-query` | none | Manually log a query row |
| `GET` | `/dashboard` | none | Human-readable query log viewer |

---

## Database

Query logs are stored in a SQLite database persisted via Docker volume at `/app/data/query_log.db`.

```bash
# Access the live database from your host machine
docker exec -it rag-agent sqlite3 /app/data/query_log.db

# Useful queries
SELECT query, eval_score, eval_verdict FROM query_log ORDER BY queried_at DESC LIMIT 10;
SELECT eval_verdict, COUNT(*), AVG(eval_score) FROM query_log GROUP BY eval_verdict;
SELECT * FROM query_log WHERE eval_verdict = 'FAIL';
```

The volume `backend_data` survives `docker compose down` — data is only lost with `make clean`.

---

## Environment Variables

### `.env` (tracked — safe to commit)

| Variable | Default | Description |
|----------|---------|-------------|
| `BACKEND_PORT` | `8000` | Host port for LangGraph backend |
| `GEMINI_MODEL` | `gemini-2.5-flash` | LLM for RAG generation and faithfulness judging |
| `EMBEDDING_MODEL` | `models/gemini-embedding-001` | Embedding model |
| `EMBEDDING_DIMENSIONS` | `768` | Must match Qdrant collection |
| `QDRANT_COLLECTION_NAME` | `rag_documents` | Qdrant collection |
| `HYBRID_SEARCH` | `true` | Blend semantic + IDF keyword ranking (RRF); `false` → pure dense |
| `HYBRID_CANDIDATES` | `20` | Candidate pool re-ranked by the keyword leg |
| `CHUNK_SIZE` | `1024` | Words per chunk (ingestion) |
| `CHUNK_OVERLAP` | `128` | Overlap between chunks |
| `EMBED_CONCURRENCY` | `5` | Parallel Gemini embed calls during ingestion |
| `WEB_CRAWL_MAX_DEPTH` / `WEB_CRAWL_MAX_PAGES` | `2` / `100` | Crawl defaults when a request omits them |
| `WEB_CRAWL_DEPTH_CEILING` / `WEB_CRAWL_PAGES_CEILING` | `5` / `500` | Hard caps — requests above these are clamped down |
| `EVAL_ENABLED` | `true` | Run the in-process faithfulness evaluator |
| `EVAL_DAILY_HOUR` | `3` | Hour (UTC) for the daily eval run; blank → use the interval below |
| `EVAL_INTERVAL_MINUTES` | `60` | Eval interval when `EVAL_DAILY_HOUR` is blank |
| `EVAL_PASS_THRESHOLD` | `7` | Per-metric score (0–10) at/above which a metric passes |
| `EVAL_BATCH` | `50` | Max rows scored per pass |
| `LANGFUSE_HOST` | `https://cloud.langfuse.com` | Langfuse API host (keys live in `.env.keys`) |

### `.env.keys` (gitignored — never commit)

| Variable | Description |
|----------|-------------|
| `GEMINI_API_KEY` | Gemini API key from Google AI Studio |
| `QDRANT_API_KEY` | Qdrant auth key (blank = no auth) |
| `LANGGRAPH_API_KEY` | Backend API key (blank = no auth) |
| `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` | Langfuse tracing keys (blank = tracing off) |

---

## Production Deployment (DigitalOcean)

The whole RAG system is now one Compose stack (`infra/docker-compose.yml`) — no external services to co-deploy.

### First-time setup

```bash
# 1. Clone repo on the droplet and copy secrets
git clone <repo> /opt/rag_v0.2 && cd /opt/rag_v0.2
scp .env.keys user@droplet:/opt/rag_v0.2/.env.keys

# 2. Deploy
./deploy.sh
```

### Subsequent deploys

```bash
./deploy.sh    # git pull + rebuild + restart
```

### Stack

Compose project `rag_v0.2` on the `rag-net` network — fully isolated from any
other stack (no shared names, so it never collides with a v0.1 deployment):

```
rag_v0.2  (network: rag-net)
  ├── rag-agent   (python-backend/)  ← FastAPI + LangGraph, ingestion, eval scheduler
  └── rag-qdrant                     ← vector store
```

---

## Make Commands

```bash
make start    # Start Qdrant + python-backend
make stop     # Stop services (volumes preserved)
make restart  # Stop then start
make logs     # Follow all logs
make rebuild  # Rebuild and restart python-backend only
make status   # Show running containers
make clean    # ⚠️  Destroy all data (Qdrant vectors + SQLite query log)
```

---

## Troubleshooting

**Backend can't connect to Qdrant**

Qdrant must be running before python-backend starts. Check:
```bash
docker compose ps
curl http://localhost:6333/healthz
```

**Web crawl returns `pages: 0`**

The seed URL may have returned non-HTML, redirected off-domain, or `trafilatura` found no main content. Check the backend logs for `crawl fetch failed`, and confirm the URL serves HTML at `max_depth: 0`.

**`Wrong input: Vector dimension error: expected dim: 768, got 3072`**

The Qdrant collection was created with wrong dimensions. Recreate it:
```bash
curl -X DELETE http://localhost:6333/collections/rag_documents
docker compose restart qdrant-init
```

**`google.auth.exceptions.DefaultCredentialsError`**

`GEMINI_API_KEY` is missing or not loaded. Check `.env.keys` has the key and the `agent` service has `env_file: [.env, .env.keys]` in `docker-compose.yml`.

**Dashboard shows no rows**

Queries are logged as a background task after `/invoke` responds. Confirm rows exist:
```bash
curl http://localhost:8000/eval-queue
```

**Faithfulness scores not appearing after an hour**

Check the backend logs for `faithfulness evaluator scheduled` at startup and `faithfulness eval pass` after each run (`make logs`). Confirm `EVAL_ENABLED=true`. Force a pass with `curl -X POST http://localhost:8000/eval-run`.
