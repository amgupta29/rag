# LangGraph RAG — Backend

Retrieval-augmented generation backend with PDF ingestion, live faithfulness evaluation, and a built-in query log dashboard.

- **LangGraph / FastAPI** (`python-backend`) is the primary interface — query, PDF/text ingestion, retrieval, and answer generation all run here
- **Qdrant** stores 768-dimensional vector embeddings
- **Gemini** provides embeddings (`gemini-embedding-001`) and LLM responses (`gemini-2.5-flash`)
- **SQLite** persists every live query and its faithfulness score inside the backend container
- **Langfuse** receives per-query traces (graph nodes, latency, token cost)
- **n8n** (in `n8n-platform`) is now used only for web-crawl ingestion

> **Quick links once running:**
> | UI | URL |
> |----|-----|
> | Query log dashboard | http://localhost:8000/dashboard |
> | FastAPI docs (Swagger) | http://localhost:8000/docs |
> | Qdrant vector browser | http://localhost:6333/dashboard |
> | n8n canvas | http://localhost:5678 |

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

Web-crawl ingestion still runs through n8n (POST /webhook/web-crawl).

─── hourly, in-process (APScheduler) ─────────────────────────────────────────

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
- `n8n-platform` already running (provides n8n + postgres)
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

### 3. Start n8n-platform

In the `n8n-platform` directory:

```bash
docker compose up -d
```

On startup, `n8n-setup` automatically imports the RAG workflows into n8n.

### 4. Ingest a document

```bash
curl -X POST http://localhost:8000/ingest/file \
  -F "file=@/path/to/your/document.pdf"
```

Returns the generated `source_id`, the `source_name` (filename), and the chunk count.

### 5. Query the RAG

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

### 6. Faithfulness evaluation

The evaluator runs automatically inside the backend on an hourly schedule (`EVAL_INTERVAL_MINUTES`, set `EVAL_ENABLED=false` to disable). It scores every logged query for hallucination and writes the result to SQLite. To score pending rows immediately:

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

## Faithfulness Evaluation

Every live query is scored for hallucination risk automatically, without affecting response latency.

**How it works:**

1. Every `/invoke` logs `{query, answer, chunks, run_id}` to SQLite as a background task after responding — no latency impact.

2. The in-process evaluator (`app/core/evaluator.py`) runs hourly via APScheduler. It fetches unscored rows, sends each `(query, context chunks, answer)` triplet to Gemini Flash for faithfulness scoring (0–10), and writes the result back. Rows with no answer or no retrieved context are marked `SKIP`. Trigger a pass on demand with `POST /eval-run`.

**Faithfulness prompt (LLM-as-judge):** see `build_faithfulness_prompt` in `app/core/evaluator.py`. The judge returns `{"score": 0-10, "verdict": "PASS"|"FAIL", "issues": [...]}`.

**Fully pluggable** — set `EVAL_ENABLED=false` to turn it off; it has zero effect on the query path.

---

## Backend API

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| `POST` | `/invoke` | API key | Run a RAG query (logs automatically) |
| `POST` | `/ingest/file` | API key | Upload a PDF/text file → chunk, embed, index |
| `POST` | `/ingest/text` | API key | Ingest raw text → chunk, embed, index |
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
docker exec -it langgraph-agent sqlite3 /app/data/query_log.db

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
| `CHUNK_SIZE` | `1024` | Words per chunk (ingestion) |
| `CHUNK_OVERLAP` | `128` | Overlap between chunks |
| `EMBED_CONCURRENCY` | `5` | Parallel Gemini embed calls during ingestion |
| `EVAL_ENABLED` | `true` | Run the in-process faithfulness evaluator |
| `EVAL_INTERVAL_MINUTES` | `60` | Evaluator schedule interval |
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

## n8n Workflows

Query, PDF ingestion, and faithfulness evaluation are now native FastAPI features. The **only** remaining n8n workflow is web-crawl ingestion:

| Workflow | Trigger | What it does |
|----------|---------|--------------|
| Web Crawl Ingestion | `POST /webhook/web-crawl` | Crawl site → chunk → embed → Qdrant |

---

## Production Deployment (DigitalOcean)

The RAG stack and n8n-platform are kept as separate Compose stacks connected by a shared Docker network (`n8n-shared`). This lets n8n reach `agent` and `qdrant` by service name, which works on both Linux (DO) and macOS (Docker Desktop).

### First-time setup

```bash
# 1. Clone repo on the droplet and copy secrets
git clone <repo> /opt/langrapgh-rag && cd /opt/langrapgh-rag
scp .env.keys user@droplet:/opt/langrapgh-rag/.env.keys

# 2. Deploy RAG stack (creates n8n-shared network)
./deploy.sh

# 3. Deploy n8n-platform (joins n8n-shared)
./deploy.sh --n8n-dir /opt/n8n-platform_v1

# 4. Bootstrap n8n credentials (run once after n8n owner account is created)
N8N_URL=http://<droplet-ip>:5678 \
N8N_USER=admin@example.com \
N8N_PASS=yourpassword \
GEMINI_API_KEY=$(grep GEMINI_API_KEY .env.keys | cut -d= -f2) \
./scripts/bootstrap-n8n-credentials.sh
```

### Subsequent deploys

```bash
./deploy.sh                          # RAG stack only (git pull + rebuild)
./deploy.sh --n8n-dir /opt/n8n-platform_v1   # both stacks
```

### Network architecture

```
n8n-shared (Docker network, name: n8n-shared)
  ├── rag-n8n (n8n-platform)      ← queries agent:8000, qdrant:6333
  ├── agent (python-backend/)     ← FastAPI + LangGraph
  └── qdrant                      ← vector store
```

Both stacks define `n8n-shared: name: n8n-shared`. Docker creates the network once — whichever stack starts first owns it, the second joins it.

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

**n8n workflows not imported / missing**

Ensure n8n-platform's `n8n-setup` ran successfully:
```bash
# from n8n-platform directory
docker compose logs n8n-setup
```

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
