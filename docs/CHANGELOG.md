# Changelog

Running log of functional issues, root causes, and planned improvements.
Ordered by discovery date, newest first.

## Releases

One line per tag. Versions are tags in this repo, not folder copies.

- **v0.2** — 2026-06-28 — pure LangGraph (n8n removed), Langfuse tracing, isolated `rag-net` stack, crawl survey mode, four-metric evaluator, dashboard with embedded docs.
- **v0.1** — 2026-06-09 — n8n + LangGraph RAG system (from the archived `langrapgh-rag_v0.1` repo).

---

## 2026-06-11 — Evaluation beyond faithfulness

### What changed
The evaluator now scores four LLM-judge metrics per query instead of one:
faithfulness, relevance, context (retrieval quality), and attribution.
Attribution is the product-spec-critical check faithfulness misses — it
verifies each spec is tied to the correct product, using the chunk's product
label. `evaluate_row()` runs all four in parallel; overall verdict passes only
if every metric does. Scores stored in a new `eval_metrics` JSON column (added
by ALTER migration) and shown as F/R/C/A chips on the dashboard.

Added a golden regression suite (`tests/test_golden.py` +
`tests/golden/product_specs.jsonl`): curated questions with expected and
**forbidden** substrings, run against the live backend. `expect_not_contains`
deterministically catches cross-product contamination. Skipped until populated.

### Note
Built eval-first, before the product-spec chunking change, so the chunker's
impact on attribution can be measured rather than asserted. A relevance-judge
miscalibration was observed (scored a clearly-relevant answer 5/10) — the
golden suite is the deterministic counterweight to LLM-judge noise.

---

## 2026-06-10 — Evaluator now runs once a day (fixed-hour cron)

### What changed
Added `EVAL_DAILY_HOUR` (default `3`). When set, the in-process evaluator
runs as a daily APScheduler cron job at that UTC hour instead of the
`EVAL_INTERVAL_MINUTES` interval. A fixed wall-clock time is steadier than an
interval, which drifts whenever the container restarts. Leave `EVAL_DAILY_HOUR`
blank to fall back to the interval. Dashboard badge and startup log show the
resolved schedule via `schedule_desc()`. `POST /eval-run` still triggers a pass
on demand.

---

## 2026-06-10 — Isolated the Compose stack; fixed broken qdrant-init

### What changed
The stack now uses a distinct Compose project (`rag_v0.2`), network (`rag-net`),
and container names (`rag-agent`, `rag-qdrant`, `rag-qdrant-init`). Previously it
shared the default `infra` project name and `qdrant`/`langgraph-agent` container
names with the v0.1 repo, so `make start` errored with a container-name conflict.

### Bug found
`qdrant-init` never actually created the collection — the folded `command: >`
was being passed as separate argv tokens, so `curl` ran with no URL. It went
unnoticed because the old shared volume already had the collection. On the fresh
isolated volume it surfaced (`Collection rag_documents doesn't exist`, ingest →
500). Rewrote it as a clean `sh -c` script and made it idempotent on an existing
collection (accept HTTP 409 alongside 200/400).

### Note
v0.2 now has its own Qdrant volume — it starts empty; re-ingest documents via
`/ingest/file` etc. v0.1's data is untouched in its own volume.

---

## 2026-06-10 — Web-crawl ingestion moved to the backend; n8n fully removed

### What changed
`POST /ingest/web` (`app/core/crawl.py`) does a BFS crawl within a domain,
extracts main text with `trafilatura`, and reuses the shared chunk→embed→upsert
path. Built fresh rather than ported from the n8n workflow — `trafilatura`
handles boilerplate and HTML-entity decoding (the latter was a recurring bug in
the n8n crawler, see the 2026-06-09 entry).

With this, n8n is no longer part of the RAG system. Deleted `n8n-workflows/`,
`scripts/bootstrap-n8n-credentials.sh`, and the `import-workflows`/`reimport`
Make targets; `deploy.sh` no longer co-deploys n8n-platform. New deps:
`trafilatura`, `selectolax`.

### Known follow-ups
- ~~The compose network/container names collide with the v0.1 stack.~~ Resolved
  the same day — see the stack-isolation entry above.

---

## 2026-06-10 — Faithfulness evaluator moved from n8n into the backend

### What changed
The hourly RAG Faithfulness Evaluator is now native: `app/core/evaluator.py`
runs an APScheduler interval job (`EVAL_INTERVAL_MINUTES`, default 60) that
scores unevaluated query_log rows and writes verdicts back. Rows with no answer
or no retrieved context are marked `SKIP`. Added `POST /eval-run` for on-demand
passes. The `/judge` endpoint now shares the evaluator's judge logic.

The old n8n evaluator's "Post LangSmith Feedback" step is dropped — tracing is
on Langfuse now and the step depended on a proxy-generated `run_id` that no
longer exists. New dep: `apscheduler`. n8n now runs only web-crawl ingestion.

---

## 2026-06-10 — Query + PDF ingestion moved from n8n to the backend

### What changed
The n8n RAG Query Proxy and PDF Ingestion Pipeline workflows were removed.
Both are now native FastAPI endpoints:
- `POST /invoke` — folds in the proxy's input validation, `session_id`
  defaulting, and query logging (logging now runs as a background task).
- `POST /ingest/file` and `/ingest/text` — PDF/text → chunk → embed → Qdrant,
  ported from `ingestion-pipeline-upload` into `app/core/ingest.py`.

n8n now handles only web-crawl ingestion and the hourly faithfulness evaluator.
New deps: `pypdf`, `python-multipart`. Observability switched to Langfuse.

---

## 2026-06-09 — Ingestion: HTML Named Entities Not Decoded in Crawled Text

### What was observed
Crawled pages containing HTML named entity references (e.g. `&Ouml;`, `&eacute;`,
`&scaron;`) were stored verbatim rather than as their decoded characters. Text
like `&Ouml;ppettider` appeared in chunks instead of `Öppettider`, degrading
embedding quality and retrieval for non-ASCII content.

### Root cause
The `Crawl & Extract Pages` Code node stripped HTML tags but left named entity
references intact. Numeric entities (`&#246;`, `&#x00F6;`) were already decoded,
but the named entity lookup table was missing entirely.

### Fix applied
Added a `decodeEntities()` function that:
- Decodes all numeric entities (`&#NNN;` and `&#xHHH;`) via `String.fromCodePoint` — covers all Unicode
- Decodes the complete HTML 4.01 named entity set (252 entries) via a lookup table using `String.fromCharCode` for ASCII-safe code storage

Coverage after fix: full Latin-1 Supplement (192–255), Latin Extended (`&OElig;`,
`&Scaron;`, `&Yuml;`, `&fnof;`), complete Greek block, all arrows, full
mathematical operators block, typographic punctuation, and miscellaneous symbols.
Any named entity not in the table passes through unchanged (safe fallback).

### Verified
Crawled the W3Schools HTML entities page post-deploy. Pipeline completed cleanly
(crawl → chunk → embed → upsert). Spot-checked stored chunk text:
`&copy;` → ©, `&amp;` → &, `&euro;` → €, `&trade;` → ™ all decoded correctly.
No raw `&name;` leakage from actual page markup.

---

## 2026-06-09 — RAG Quality: Low Faithfulness Scores on Structured Documents

### What was observed
Both scored queries against the HDFC bank statement returned FAIL:

| Query | Score | Verdict |
|---|---|---|
| "What is the total number of transactions?" | 0.0 | FAIL — answer fabricated a count |
| "What is the closing balance?" | 6.0 | FAIL — wrong transaction cited as latest |

### Root causes

**1. Vector search is the wrong tool for analytical queries on structured data**
Bank statements are tabular. Queries like "total transactions" or "closing
balance" are aggregation queries — they need a count or a positional lookup
(last row), not semantic similarity. The vector store has no concept of order,
totals, or position in a document.

**2. Chunk size is too large for tabular data**
Chunks are 8,000–9,400 characters (~90 transaction rows each). For bank
statements, 1024-token chunks collapse many rows into one unit, making every
chunk look identical to the embedder. Relevance scores cluster within 0.002 —
no meaningful signal to rank on.

**3. No position or date metadata on chunks**
"Closing balance" means the last transaction. Without `page_num` or
`date_end` stored per chunk, there is no way to target the end of the
statement. Retrieval is blind to document order.

**4. Top-k = 5 covers only ~10% of a 5-year statement**
5 chunks is appropriate for prose documents where any chunk might contain the
answer. For whole-document analytical queries it is far too small.

### Generic fix: query routing + structured extraction

The underlying problem is using one retrieval strategy for all query types.
The right fix is to match retrieval to query intent:

- **Analytical / aggregation queries** (count, sum, average, first, last,
  closing, opening): extract structured fields at ingestion time and store
  them in a queryable table (SQLite or Postgres). Route these queries to
  SQL. The LLM translates the question to SQL rather than synthesising from
  chunks.

- **Semantic / conceptual queries** ("what is this document about", "explain
  this transaction"): use vector search as today.

This requires:
1. A query intent classifier at the start of the graph (low effort, one LLM call)
2. A structured extraction step in the ingestion pipeline (medium effort, document-type aware)
3. A SQL query node in the LangGraph graph (medium effort)

| Improvement | Effort | Re-ingestion needed | Impact |
|---|---|---|---|
| Query intent classifier (semantic vs. analytical) | Low | No | Routes correctly, no false answers |
| Structured extraction for bank statements (SQLite) | Medium | Yes | Exact answers for aggregation queries |
| Chunk size reduction to ~256–300 tokens for tabular docs | Medium | Yes | Better semantic retrieval on remaining queries |
| Store `date_start`, `date_end`, `page_num` per chunk | Medium | Yes | Enables positional filtering ("last chunk") |

---

## 2026-06-09 — Latency: Analytical Queries 5–6× Slower Than Retrieval Queries

### What was observed
Simple retrieval queries resolved in ~4–5s. Analytical queries (counting,
aggregation) took ~27s — the same order of magnitude as before the Phase 2
latency optimisation.

### Root cause
`gemini-2.5-flash` activates extended "thinking" automatically for queries
it classifies as analytical. For RAG this is unnecessary: the model is
extracting from provided context, not reasoning from scratch. Thinking
re-introduces 20+ seconds of overhead.

### Fix applied
Disabled thinking by default (`thinking_budget=0`). Analytical queries now
return in ~8s. Re-enable via `THINKING_BUDGET` env var if needed.

---

## 2026-06-08 — Retrieval: source_id Filter Returns 0 Results When Using Filenames

### What was observed
Queries scoped to a specific document (`source_id=HDFC260568826648.pdf`)
returned no documents even though the file was ingested.

### Root cause
Qdrant stores `source_id` as a UUID assigned at ingestion time. Callers
(including n8n and the curl examples) pass the original filename. The vector
filter matched only on the UUID field, never finding a match.

### Fix applied
Changed to an OR filter matching either `source_id` (UUID) or `source_name`
(filename). Both forms now work correctly.
