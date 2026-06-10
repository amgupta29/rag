# Architecture

## Overview

```
User / client
      │
      ▼
 FastAPI (python-backend/)
      │
      ├── /invoke ──► LangGraph RAG pipeline
      │                   │
      │              resolve_scope
      │                   │
      │         ┌─────────┴──────────┐
      │    needs clarification?      │
      │         │                   no
      │  request_clarification    retrieve (Qdrant)
      │         │                   │
      │        END              generate (LLM)
      │                             │
      │                            END
      │
      ├── /ingest/file, /ingest/text ──► chunk → embed → Qdrant
      ├── /ingest/web ──► BFS crawl → extract → chunk → embed → Qdrant
      ├── /invoke logs to ──► SQLite query log (background task)
      ├── faithfulness evaluator ──► scheduled APScheduler job (LLM-as-judge, daily by default)
      └── /dashboard ──► HTML eval viewer

External services:
  Qdrant      → vector search
  LLM         → generation + judging (provider-agnostic via LLM_PROVIDER env var)
  Langfuse    → tracing (optional)
```

## Key Design Decisions

- **Provider-agnostic LLM** — switch between Gemini, Anthropic, OpenAI, Groq via env vars, no code changes
- **Scope resolution before retrieval** — prevents LLM from seeing context it could use to bypass document scoping
- **Backend owns the entire pipeline** — query, PDF/text/web ingestion, and faithfulness eval all run in-process; n8n has been fully removed
