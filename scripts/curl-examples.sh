#!/usr/bin/env bash
# curl-examples.sh — quick reference for testing the RAG stack
#
# FastAPI is the only interface — query, file ingestion, and web-crawl
# ingestion all run in the backend. n8n is no longer used.

BASE=http://localhost:8000

# ── Query ─────────────────────────────────────────────────────────────────────

# Health check
curl -s "$BASE/health"

# Query across all documents
curl -s -X POST "$BASE/invoke" \
  -H "Content-Type: application/json" \
  -d '{"query": "What is this about?"}' | python3 -m json.tool

# Query scoped to a specific document (by filename or source_id)
curl -s -X POST "$BASE/invoke" \
  -H "Content-Type: application/json" \
  -d '{"query": "Summarise this document", "source_id": "B2-1101.pdf"}' | python3 -m json.tool

# ── Ingestion ─────────────────────────────────────────────────────────────────

# Ingest a PDF (or any UTF-8 text file)
curl -s -X POST "$BASE/ingest/file" \
  -F "file=@/path/to/document.pdf" | python3 -m json.tool

# Ingest raw text
curl -s -X POST "$BASE/ingest/text" \
  -H "Content-Type: application/json" \
  -d '{"text": "Some content to embed", "source_name": "note.txt"}' | python3 -m json.tool

# Ingest a website (BFS crawl within the domain)
curl -s -X POST "$BASE/ingest/web" \
  -H "Content-Type: application/json" \
  -d '{"url": "https://example.com", "max_depth": 2, "max_pages": 50}' | python3 -m json.tool

# List ingested documents
curl -s "$BASE/documents" | python3 -m json.tool

# ── Eval ──────────────────────────────────────────────────────────────────────

# Eval queue (unscored rows)
curl -s "$BASE/eval-queue" | python3 -m json.tool

# Dashboard (open in browser)
echo "Dashboard: $BASE/dashboard"
