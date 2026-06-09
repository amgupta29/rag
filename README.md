# LangGraph RAG — Backend

Retrieval-augmented generation backend for the n8n local automation platform, with live faithfulness evaluation and a built-in query log dashboard.

- **n8n** (running in `n8n-platform`) handles document ingestion and the user-facing query webhook
- **LangGraph / FastAPI** (`backend-agent`) handles retrieval and answer generation
- **Qdrant** stores 768-dimensional vector embeddings
- **Gemini** provides embeddings (`gemini-embedding-001`) and LLM responses (`gemini-2.5-flash`)
- **SQLite** persists every live query and its faithfulness score inside the backend container
- **LangSmith** receives per-query faithfulness feedback linked by `run_id`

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
n8n-platform (your local n8n instance)
│
├── POST /webhook/ingest-pdf          ← ingestion-pipeline-upload workflow
│       extract PDF → chunk → embed (Gemini) → upsert to Qdrant
│
└── POST /webhook/rag/query           ← RAG Query Proxy workflow (A)
        │
        ├── generate run_id (UUID)
        ├── POST http://backend-agent:8000/invoke
        │       (LangGraph: resolve_scope → retrieve → generate)
        │         resolve_scope:       scope retrieval to source_id if provided
        │         retrieve_documents:  embed query → Qdrant similarity search
        │         generate_answer:     Gemini Flash → grounded answer
        │            │
        │            └── Qdrant (http://qdrant:6333)
        │
        ├── Respond to user  ← response sent here, no latency impact below
        │
        └── [sidecar] POST /log-query  → SQLite query_log table
                      stores query + answer + chunks + run_id

─── up to 1 hour later ───────────────────────────────────────────────────────

n8n Schedule Trigger                  ← RAG Faithfulness Evaluator workflow (B)
        │
        ├── GET /eval-queue           → rows where eval_verdict = ''
        ├── Loop each row:
        │     Gemini Flash judge → 0–10 faithfulness score
        │     PATCH /eval-result/{id} → write score back to SQLite
        │     POST LangSmith /runs/{run_id}/feedback → pin score to trace
        └── done
```

---

## Prerequisites

- [Docker](https://docs.docker.com/get-docker/) + Docker Compose v2
- `n8n-platform` already running (provides n8n + postgres)
- A [Gemini API key](https://aistudio.google.com/apikey)
- (Optional) A [LangSmith API key](https://smith.langchain.com/) for trace-linked faithfulness scores

---

## Quick Start

### 1. Configure secrets

```bash
cp .env.keys.example .env.keys
```

Edit `.env.keys`:

```bash
GEMINI_API_KEY=<your-key>
LANGCHAIN_API_KEY=<your-langsmith-key>   # optional — enables LangSmith feedback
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
curl -X POST http://localhost:5678/webhook/ingest-pdf \
  -F "file=@/path/to/your/document.pdf"
```

### 5. Query the RAG

```bash
curl -X POST http://localhost:5678/webhook/rag/query \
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

### 6. Activate the faithfulness evaluator

In n8n (`http://localhost:5678`), open **RAG Faithfulness Evaluator** and click **Activate**. It will run on its hourly schedule and score all logged queries. Make sure the `Gemini Query Auth` and `LangSmith API Key` credentials are configured first (see [n8n Workflows](#n8n-workflows)).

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
| Run ID | Click to copy → paste into LangSmith to find the linked trace |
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

1. **Workflow A (RAG Query Proxy)** generates a `run_id` UUID before calling the backend. After responding to the user, a sidecar node logs `{query, answer, chunks, run_id}` to the backend's `/log-query` endpoint.

2. **Workflow B (RAG Faithfulness Evaluator)** runs on an hourly schedule. It fetches unscored rows from `/eval-queue`, sends each `(query, context chunks, answer)` triplet to Gemini Flash for faithfulness scoring (0–10), writes the result back via `/eval-result/{id}`, and posts the score to LangSmith as feedback on the exact trace.

**Faithfulness prompt (LLM-as-judge):**

```
Score faithfulness 0–10. Does the answer contain ONLY claims supported by the context?
- 10: Every claim is directly in the context
- 7–9: Mostly faithful, minor paraphrasing
- 4–6: Some claims vague or unsupported
- 0–3: Clear fabrications not in context

Reply ONLY with JSON: {"score": <number>, "issues": ["..."], "verdict": "PASS" or "FAIL"}
```

**LangSmith result:** every trace shows a Feedback panel with the faithfulness score. Filter runs by `faithfulness < 0.7` to find all hallucinated responses.

**The eval workflow is fully pluggable** — disabling or deleting Workflow B has zero effect on the query path. The `run_id` is always generated by Workflow A regardless.

---

## Backend API

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| `POST` | `/invoke` | API key | Run a RAG query |
| `GET` | `/documents` | API key | List indexed documents |
| `GET` | `/health` | none | Health check |
| `POST` | `/log-query` | none | Log a query (called by n8n sidecar) |
| `GET` | `/eval-queue` | none | Fetch unscored rows (called by eval workflow) |
| `PATCH` | `/eval-result/{id}` | none | Write faithfulness score back |
| `GET` | `/eval-results` | none | All rows with scores (JSON) |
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
| `LANGCHAIN_TRACING_V2` | `false` | Enable LangSmith tracing |
| `LANGCHAIN_PROJECT` | `langgraph-rag` | LangSmith project name |
| `LANGCHAIN_ENDPOINT` | `https://eu.api.smith.langchain.com` | LangSmith regional API — change to `https://api.smith.langchain.com` if using the US instance |

### `.env.keys` (gitignored — never commit)

| Variable | Description |
|----------|-------------|
| `GEMINI_API_KEY` | Gemini API key from Google AI Studio |
| `QDRANT_API_KEY` | Qdrant auth key (blank = no auth) |
| `LANGGRAPH_API_KEY` | Backend API key (blank = no auth) |
| `LANGCHAIN_API_KEY` | LangSmith key — required for faithfulness feedback posting |

---

## n8n Workflows

| Workflow | ID | Trigger | What it does |
|----------|----|---------|--------------|
| RAG Query Proxy | `5NlyQXXUJJvhq0hd` | `POST /webhook/rag/query` | Validate → generate `run_id` → call backend → respond → log sidecar |
| RAG Faithfulness Evaluator | `iCa697vGYTzeiX8f` | Schedule (hourly) | Fetch pending rows → Gemini judge → write score → LangSmith feedback |
| Ingestion Pipeline | — | `POST /webhook/ingest-pdf` | PDF → chunk → embed → Qdrant |

**n8n credentials required for Workflow B (Faithfulness Evaluator):**

| Credential name | Type | Field | Value |
|-----------------|------|-------|-------|
| `Gemini Query Auth` | Query Auth | param name: `key` | `GEMINI_API_KEY` |
| `LangSmith API Key` | Header Auth | header: `x-api-key` | `LANGCHAIN_API_KEY` |

---

## Production Deployment (DigitalOcean)

The RAG stack and n8n-platform are kept as separate Compose stacks connected by a shared Docker network (`n8n-shared`). This lets n8n reach `backend-agent` and `qdrant` by service name, which works on both Linux (DO) and macOS (Docker Desktop).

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
  ├── rag-n8n (n8n-platform)      ← queries backend-agent:8000, qdrant:6333
  ├── backend-agent (this repo)   ← FastAPI + LangGraph
  └── qdrant (this repo)          ← vector store
```

Both stacks define `n8n-shared: name: n8n-shared`. Docker creates the network once — whichever stack starts first owns it, the second joins it.

---

## Make Commands

```bash
make start    # Start Qdrant + backend-agent
make stop     # Stop services (volumes preserved)
make restart  # Stop then start
make logs     # Follow all logs
make rebuild  # Rebuild and restart backend-agent only
make status   # Show running containers
make clean    # ⚠️  Destroy all data (Qdrant vectors + SQLite query log)
```

---

## Troubleshooting

**Backend can't connect to Qdrant**

Qdrant must be running before backend-agent starts. Check:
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

`GEMINI_API_KEY` is missing or not loaded. Check `.env.keys` has the key and `backend-agent` has `env_file: [.env, .env.keys]` in `docker-compose.yml`.

**Dashboard shows no rows**

The sidecar logging in Workflow A may have failed silently. Check:
```bash
curl http://localhost:8000/eval-queue
# Also look at n8n execution history for the RAG Query Proxy workflow
```

**Faithfulness scores not appearing after an hour**

Confirm Workflow B is activated (published) in n8n. Check that `Gemini Query Auth` and `LangSmith API Key` credentials are configured. Check n8n execution logs for Workflow B.
