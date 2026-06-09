# Fixes & Improvements

Running log of bugs found, root causes, and planned improvements.
Ordered by discovery date, newest first.

---

## 2026-06-09 — RAG Quality: Low Faithfulness Scores

### What was observed
Both scored queries in the eval log returned FAIL:

| Query | Score | Verdict |
|---|---|---|
| "What is the total number of transactions?" | 0.0 | FAIL |
| "What is the closing balance?" | 6.0 | FAIL |

### Root causes

**1. Chunk size is too large for tabular data**
Chunks are configured at 1024 tokens but bank statement chunks come out at
8,000–9,400 characters (~90 transaction rows each). 1024 tokens is designed
for prose paragraphs, not tabular rows. All chunks look identical to the
embedder, so relevance scores cluster within 0.002 of each other — no signal.

**2. Top-k = 5 is too small for whole-document queries**
5 chunks covers roughly 10% of a 5-year bank statement. Aggregation queries
("total transactions", "closing balance") need either all chunks or at least
the last one. Neither is possible when retrieval is random across the document.

**3. No position or date metadata on chunks**
"Closing balance" means the last transaction. Without `page_num` or
`date_end` stored per chunk, there is no way to filter to the end of the
statement. Retrieval is purely semantic, which for bank data means arbitrary.

**4. Prompt does not guard against unsupported aggregation**
The generation prompt doesn't instruct the model to refuse counts, totals,
or sums when only partial context is available. The model stated "173
transactions" with confidence — a fabrication with no support in the 5
retrieved chunks.

### Fixes planned

| Fix | Effort | Re-ingestion needed | Impact |
|---|---|---|---|
| Prompt guard: refuse counts/sums when context is partial | Low | No | Stops hallucination immediately |
| Reduce chunk size to ~256–300 tokens for tabular docs | Medium | Yes | Better retrieval precision |
| Store `date_start`, `date_end`, `page_num` per chunk | Medium | Yes | Enables "last chunk" filtering for closing balance |
| Increase top-k for detected aggregation queries | Low | No | More coverage for count/sum queries |
| Add query-type routing: spot vs. aggregation | Medium | No | Different retrieval strategies per query type |

---

## 2026-06-09 — Infrastructure: Health Check Always Failing

### What was observed
`docker compose ps` showed `langgraph-agent` as **unhealthy** despite the
backend responding correctly. Failing streak of 76 checks.

### Root cause
Health check used `curl -sf http://localhost:8000/health` but the Python
base image does not include `curl`.

### Fix applied
Replaced with `python3 -c 'import urllib.request; urllib.request.urlopen(...)'`.
Container now shows **healthy**. `docker-compose.yml` committed in `f27231e`.

---

## 2026-06-09 — Latency: Analytical Queries Taking 27s

### What was observed
Simple retrieval queries: ~4–5s. Analytical queries (counting, aggregation):
~27s — causing n8n to time out at the 30s limit.

### Root cause
`gemini-2.5-flash` enables extended "thinking" mode automatically for
analytical queries. Thinking adds 10–25s overhead that is unnecessary for
RAG, where the model is extracting from provided context, not reasoning.

### Fix applied
Set `thinking_budget=0` in `llm.py` for the `google_genai` provider.
Re-enable via `THINKING_BUDGET=<n>` env var if ever needed. Analytical
queries now return in ~8s. Committed in `f27231e`.

---

## 2026-06-09 — n8n Faithfulness Evaluator: Active Version Stale

### What was observed
RAG Faithfulness Evaluator workflow errored on every run — "connection
aborted" after exactly 30s.

### Root cause
The **active (published) version** of the workflow still had the old
Gemini REST API URL in the judge node. The draft had been updated to call
`POST /judge` on the backend, but was never re-published. Production
executions always run the active version.

### Fix applied
Published the current draft via `mcp__n8n-mcp__publish_workflow`. Workflow
now correctly calls `/judge` and completes in ~10s. Verified end-to-end:
query → log → score → write-back.

---

## 2026-06-08 — n8n Faithfulness Evaluator: Filter Node Returning 0 Items

### What was observed
Workflow B's `Filter Pending Rows` node returned 0 items even when
unscored rows existed in the database.

### Root cause
The node used `$input.first().json` and then tried `.rows` / `.data` /
`Array.isArray(...)` on the result. When the HTTP Request node returns an
array, n8n splits it into individual items — so `$input.first().json` was
a single row object, not an array. All three property checks returned
`undefined` or `false`, producing an empty list.

### Fix applied
Changed to `$input.all()` so all rows are available for filtering.

---

## 2026-06-08 — source_id Filter Returning 0 Results

### What was observed
Queries with `source_id=HDFC260568826648.pdf` returned no documents.

### Root cause
Qdrant stores `source_id` as a UUID internally, but callers pass the
original filename. The filter matched only on `source_id` (UUID), never
on the human-readable filename.

### Fix applied
Changed to a Qdrant `should` (OR) filter matching either `source_id`
(UUID) or `source_name` (filename). Both forms now work.
