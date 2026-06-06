# LangGraph RAG — Backend

The retrieval-augmented generation backend for the n8n local automation platform.

- **n8n** (running in `n8n-platform`) handles document ingestion and the user-facing query webhook
- **LangGraph / FastAPI** (`backend-agent`) handles the retrieval reasoning loop — query rewrite → retrieve → grade → generate → hallucination check
- **Qdrant** stores 768-dimensional vector embeddings
- **Gemini** provides embeddings (`gemini-embedding-001`) and LLM responses (`gemini-2.5-flash`)

---

## Architecture

```
n8n-platform (your local n8n instance)
│
├── POST /webhook/ingest-pdf   ← ingestion-pipeline-upload workflow
│       extract PDF → chunk → embed (Gemini) → upsert to Qdrant
│
└── POST /webhook/rag/query    ← production-rag workflow
        validate → call backend-agent
                        │
                        ▼
              http://host.docker.internal:8000/invoke
              (LangGraph: rewrite → retrieve → grade → generate)
                        │
                        ▼
              http://host.docker.internal:6333   ← Qdrant
```

This repo provides **only** the backend services (Qdrant + LangGraph FastAPI).
The n8n workflows live in `n8n-platform/n8n-workflows/` and run on the shared n8n instance.

---

## Prerequisites

- [Docker](https://docs.docker.com/get-docker/) + Docker Compose v2
- `n8n-platform` already running (provides n8n + postgres)
- A [Gemini API key](https://aistudio.google.com/apikey)

---

## Quick Start

### 1. Configure secrets

```bash
cp .env.keys.example .env.keys
```

Edit `.env.keys`:

```bash
GEMINI_API_KEY=<your-key>
```

### 2. Start the backend services

```bash
make start
```

This starts:

| Service | URL | Notes |
|---------|-----|-------|
| LangGraph backend | http://localhost:8000 | FastAPI + LangGraph agent |
| Qdrant REST | http://localhost:6333 | Vector DB |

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

---

## Environment Variables

### `.env` (tracked — safe to commit)

| Variable | Default | Description |
|----------|---------|-------------|
| `BACKEND_PORT` | `8000` | Host port for LangGraph backend |
| `GEMINI_MODEL` | `gemini-2.5-flash` | LLM for RAG generation |
| `EMBEDDING_MODEL` | `models/gemini-embedding-001` | Embedding model |
| `EMBEDDING_DIMENSIONS` | `768` | Must match Qdrant collection |
| `QDRANT_COLLECTION_NAME` | `rag_documents` | Qdrant collection |
| `CHUNK_SIZE` | `512` | Words per chunk (ingestion) |
| `CHUNK_OVERLAP` | `64` | Overlap between chunks |
| `LANGCHAIN_TRACING_V2` | `false` | Enable LangSmith tracing |

### `.env.keys` (gitignored — never commit)

| Variable | Description |
|----------|-------------|
| `GEMINI_API_KEY` | Gemini API key from Google AI Studio |
| `QDRANT_API_KEY` | Qdrant auth key (blank = no auth) |
| `LANGGRAPH_API_KEY` | Backend API key (blank = no auth) |
| `LANGCHAIN_API_KEY` | LangSmith key (only if tracing enabled) |

---

## Make Commands

```bash
make start    # Start Qdrant + backend-agent
make stop     # Stop services (volumes preserved)
make restart  # Stop then start
make logs     # Follow all logs
make rebuild  # Rebuild and restart backend-agent only
make status   # Show running containers
make clean    # ⚠️  Destroy all data (Qdrant vectors)
```

---

## n8n Workflows

The workflow JSON files live in **`n8n-platform/n8n-workflows/`** and are auto-imported into n8n on startup.

| Workflow | Webhook | What it does |
|----------|---------|--------------|
| `ingestion-pipeline-upload.json` | `POST /webhook/ingest-pdf` | PDF → chunk → embed → Qdrant |
| `production-rag.json` | `POST /webhook/rag/query` | Validate → call LangGraph backend |

To update a workflow: edit the JSON in `n8n-platform/n8n-workflows/`, then restart `n8n-setup`:

```bash
# from n8n-platform directory
docker compose rm -sf n8n-setup && docker compose up -d n8n-setup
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
