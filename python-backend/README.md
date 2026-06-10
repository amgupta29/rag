# python-backend

LangGraph RAG backend — FastAPI service with a 4-node LangGraph pipeline.

## Structure

```
app/
├── agent/          # LangGraph graph, nodes, state
├── api/            # FastAPI routes (query + eval)
├── core/           # LLM client, vector search tools
└── observability/  # SQLite query log, HTML dashboard
```

## Run locally

```bash
uv venv --python 3.12
uv pip install -r requirements.txt
uvicorn app.main:app --reload
```

## LangGraph Studio

From the project root:

```bash
make dev
```

## Environment variables

Copy `../.env.example` and fill in:

| Variable | Description |
|---|---|
| `LLM_PROVIDER` | `google_genai` \| `anthropic` \| `openai` \| `groq` |
| `LLM_MODEL` | Model name for the chosen provider |
| `GEMINI_API_KEY` | Required if using `google_genai` |
| `QDRANT_URL` | Qdrant instance URL |
| `LANGGRAPH_API_KEY` | Optional API key for the `/invoke` endpoint |

## API

| Method | Path | Description |
|---|---|---|
| `POST` | `/invoke` | Run a query through the RAG pipeline (logs automatically) |
| `POST` | `/ingest/file` | Upload a PDF/text file → chunk, embed, index |
| `POST` | `/ingest/text` | Ingest raw text |
| `POST` | `/ingest/web` | Crawl a domain (BFS) → extract, chunk, embed, index |
| `GET` | `/documents` | List ingested documents |
| `GET` | `/health` | Health check |
| `POST` | `/eval-run` | Trigger a faithfulness-evaluation pass now |
| `GET` | `/eval-queue` | Fetch unevaluated rows |
| `PATCH` | `/eval-result/{id}` | Write faithfulness score |
| `POST` | `/judge` | LLM-as-judge scoring |
| `GET` | `/dashboard` | Eval results viewer |
