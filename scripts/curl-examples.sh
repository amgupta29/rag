#!/usr/bin/env bash
# curl-examples.sh — quick reference for testing the RAG stack

# ── n8n (primary interface) ───────────────────────────────────────────────────

# Query (goes through n8n RAG Query Proxy workflow)
curl -s -X POST http://localhost:5678/webhook/rag/query \
  -H "Content-Type: application/json" \
  -d '{"query": "What is B2-1101.pdf about?"}' | python3 -m json.tool

# Query scoped to a specific document
curl -s -X POST http://localhost:5678/webhook/rag/query \
  -H "Content-Type: application/json" \
  -d '{"query": "Summarise this document", "source_id": "B2-1101.pdf"}' | python3 -m json.tool

# Ingest a PDF
curl -s -X POST http://localhost:5678/webhook/ingest-pdf \
  -F "file=@/path/to/document.pdf"

# ── FastAPI backend (direct, bypasses n8n) ────────────────────────────────────

# Health check
curl -s http://localhost:8000/health

# Query with source_id (required when multiple docs are ingested)
curl -s -X POST http://localhost:8000/invoke \
  -H "Content-Type: application/json" \
  -d '{"query": "What is this about?", "source_id": "B2-1101.pdf"}' | python3 -m json.tool

# List ingested documents
curl -s http://localhost:8000/documents | python3 -m json.tool

# Eval queue (unscored rows)
curl -s http://localhost:8000/eval-queue | python3 -m json.tool
