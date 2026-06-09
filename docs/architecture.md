# Architecture

## Overview

```
User / n8n workflow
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
      ├── /log-query ──► SQLite query log
      ├── /eval-queue ──► n8n faithfulness eval workflow
      ├── /judge ──► LLM-as-judge scoring
      └── /dashboard ──► HTML eval viewer

External services:
  Qdrant      → vector search
  LLM         → generation + judging (provider-agnostic via LLM_PROVIDER env var)
  LangSmith   → tracing (optional)
```

## Key Design Decisions

- **Provider-agnostic LLM** — switch between Gemini, Anthropic, OpenAI, Groq via env vars, no code changes
- **Scope resolution before retrieval** — prevents LLM from seeing context it could use to bypass document scoping
- **n8n for orchestration** — eval pipeline and ingestion run as n8n workflows, not in-process
