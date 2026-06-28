# Roadmap

## Phase 1 — Foundation `Jun 6`
- n8n ingestion pipeline: PDF → chunk → embed (Gemini) → Qdrant
- LangGraph backend: 4-node graph (rewrite → retrieve → grade → generate → hallucination check)
- n8n query proxy webhook
- Chose Gemini (single key for embeddings + generation), n8n as API gateway, Qdrant over pgvector

## Phase 2 — Performance & Observability `Jun 7`
- Cut latency 5× (~18s → ~3–5s) by removing 3 of 4 LLM calls; constraints moved into the generate prompt
- Persistent async HTTP + Qdrant clients (no TCP handshake per request)
- Added `resolve_scope` node: asks which document when multiple exist and no `source_id` given
- LangSmith tracing enabled (EU endpoint)

## Phase 3 — Faithfulness Evaluation `Jun 8`
- `run_id` UUID generated per query in n8n, passed to backend as LangSmith trace ID
- SQLite query log (`/app/data/query_log.db`) persisted via Docker volume
- Sidecar logging in Workflow A — logs query + answer + chunks after responding (non-blocking)
- Hourly Workflow B: fetches unscored rows → Gemini LLM-as-judge (0–10) → writes score back → posts to LangSmith
- `/dashboard` at `http://localhost:8000/dashboard` — live query log with scores, filter, auto-refresh
- Fixed `source_id` filter to match by filename or UUID (Qdrant stores UUID; callers pass filenames)
- Ingestion pipeline designed to be extensible beyond PDF — architecture supports plugging in additional document types (Word, Excel, plain text, web pages) without changes to the retrieval or eval layers

## Phase 4 — LLM Abstraction `Jun 8`
- Extracted `llm.py` as a single source of truth — swap provider with two env vars, no code changes
- `LLM_PROVIDER` + `LLM_MODEL` in `.env` replace the hardcoded `ChatGoogleGenerativeAI`; supports Gemini, Claude, GPT-4o, Groq out of the box
- Added `POST /judge` endpoint — faithfulness judge now runs through the backend `_llm` instead of calling Gemini REST directly from n8n
- All LLM calls (generation + judging) now fully visible in LangSmith traces
- Embedding model kept separate — changing it is a deploy-time decision requiring full re-ingestion

## Phase 5 — Production Deployment `Jun 9`
- Replaced `host.docker.internal` with container service names (`backend-agent:8000`, `qdrant:6333`) in all three n8n workflows — works on Linux (DigitalOcean) and macOS identically
- Added `n8n-shared` Docker network to RAG stack; DO n8n-platform joins the same network — separate stacks, shared reachability
- `deploy.sh`: creates network if missing, git-pulls, rebuilds RAG stack, optionally starts n8n-platform in one command
- `scripts/bootstrap-n8n-credentials.sh`: idempotent credential creation via n8n REST API on first boot
- `infra/do-platform/n8n-platform_v1/.env.example`: canonical secrets reference for the DO n8n stack

## Phase 6 — Project Structure & Dev Tooling `Jun 9`
- Restructured to OSS layout: `python-backend/`, `n8n-workflows/`, `infra/`, `docs/`, `scripts/`, `sample-docs/`
- `scripts/setup.sh`: one-command bootstrap from fresh clone (uv venv + deps + env scaffolding)
- `make dev`: LangGraph Studio with both env files sourced — single command from project root
- Removed `resolve_scope` clarification gate — `source_id` now optional; falls back to cross-document search
- Fixed LangSmith tracing (was overridden to `false` in docker-compose environment block)
- Fixed `langgraph-cli[inmem]` missing from requirements and `thinking_budget` param mismatch
- Updated all stale `backend-agent` references across Makefile, CI, docs, scripts, and n8n workflow JSON

## Phase 7 — v0.2: De-n8n + Langfuse `Jun 10`
- New repo `rag_v0.2` (clean history) as the v0.2 baseline
- Swapped LangSmith → **Langfuse** for tracing (per-request callback handler)
- Pinned the lang* stack (`langchain<0.4`, `langgraph<0.3`, `langfuse<3`) — loose `>=` pins were drifting to incompatible 1.x majors
- **Query proxy → backend:** `/invoke` now owns input validation, `session_id` defaulting, and background query logging
- **PDF/text ingestion → backend:** `/ingest/file` + `/ingest/text` (`app/core/ingest.py`), replacing the n8n upload workflow
- **Faithfulness evaluator → backend:** in-process APScheduler hourly job + `POST /eval-run` (`app/core/evaluator.py`), dropping the n8n workflow and its LangSmith feedback step
- **Web-crawl ingestion → backend:** `POST /ingest/web` (`app/core/crawl.py`) — built fresh with `trafilatura` (not ported), BFS within-domain, reuses the shared ingest path
- **n8n fully removed** — deleted `n8n-workflows/`, `bootstrap-n8n-credentials.sh`, and the `import-workflows` Make targets. The RAG system is now a single Compose stack (`agent` + `qdrant`)

---

## What's Next

| Idea | Why |
|------|-----|
| ~~**v0.2: Remove n8n**~~ | ✅ Done in Phase 7 — query, all ingestion (PDF/text/web), and the evaluator run in-process; n8n is gone. |
| **RAG quality: query routing + structured extraction** | Analytical queries (counts, totals, closing balance) fail with vector search alone. Fix: classify query intent, route aggregation queries to SQL against structured data extracted at ingestion, semantic queries to vector search as today |
| **Local LLM support (Ollama)** | Run fully offline on Apple Silicon — `qwen2.5:14b` for generation + judging, `mxbai-embed-large` for embeddings. No data leaves the machine. Requires small `llm.py` update + full re-ingestion for new embedding dimensions |
| ~~**LangGraph Studio**~~ | ✅ Done in Phase 6 |
| **Answer streaming** | Improve perceived latency on long responses |
| **Multi-turn memory** | `session_id` is tracked but not used in retrieval yet |
| **Per-metric alerting** | Slack/email when any metric's pass-rate (or avg) drops below threshold after an eval pass — extends "handle the failures" beyond surfacing them |
| **Inline eval gating** (legal-stakes) | For flagged high-stakes queries, run `evaluate_row` synchronously in `/invoke` and refuse/flag answers that fail attribution or faithfulness, instead of catching it next day. Costs 4 judge calls per gated query — only worth it once retrieval quality is good |
| **Self-healing on poor FACR** (capstone) | When eval metrics come back poor, *automatically remediate* instead of just flagging — closing detect → diagnose → fix. Route each failing metric to its remedy: **context** low → re-retrieve with reranking / hybrid-keyword / higher `top_k` (the SCADA-vs-DCS case, where the right page ranked #4); **faithfulness** low → re-generate with stricter grounding or refuse; **relevance** low → query-rewrite + re-retrieve; **attribution** low → product-scoped re-retrieve. Run as a **bounded** loop (max N retries): re-run the matched step → re-eval → keep the better answer, else escalate (flag / refuse). Two modes — inline per-query correction (CRAG-style, higher latency) and offline systemic tuning from the daily eval. Must be bounded (LLM judges are noisy — don't thrash), golden-set-anchored (deterministic ground truth over judge noise), and observable (log what it healed and why). Capstone of the eval + failure-handling work; depends on the per-metric remedies (reranking, hybrid retrieval, product scoping) existing first. |
| **Re-ingestion deduplication** | Re-uploading a PDF currently creates duplicate chunks |
| ~~**Broader eval coverage**~~ | ✅ Evaluator now scores faithfulness + relevance + context + attribution per query, plus a golden regression suite (`tests/test_golden.py`). Next: completeness scoring + populate the golden set from the real catalog |
| **Product-spec chunking** (next) | Per-product segmentation + `{product_id, product_name, section}` metadata + product-filtered retrieval, so specs are attributable. Eval framework is now in place to measure the before/after. Needs the target site to tune the segmenter |
| **Re-chunking for retrieval accuracy** | The current fixed 1024-word chunker doesn't respect semantic boundaries — retrieved chunks frequently contain the right passage plus unrelated noise from the same page, dragging down the context metric (C) and introducing hallucination surface. Two levers: **(1) smaller chunks with overlap** (~256–512 tokens, 10–20% overlap) so each chunk is tighter and vector similarity scores are less diluted; **(2) semantic chunking** — split where embedding similarity drops sharply rather than at word count, so chunk boundaries fall at topic transitions. Semantic chunking is slower at ingest but produces cleaner retrieval. Any strategy change requires full re-ingestion (use `GET /data/checkpoint` → re-ingest → compare metrics; `POST /data/purge-after` to roll back if worse). **Pre-requisite:** populate the golden set first so the before/after is measurable rather than eyeballed. The context metric (C) is the leading indicator — on Emerson (one topic per page) it's already ~8.8; the real test is a dense catalog where pages mix multiple products. |
| **Populate the golden set** (blocked on target site) | Once the product-spec site is ingested, fill `tests/golden/product_specs.jsonl` with real questions + `expect_contains`/`expect_not_contains` per product. This turns `tests/test_golden.py` from a skipped scaffold into the deterministic quality gate (esp. cross-product contamination via `expect_not_contains`). |
| **Ambiguity — query-time eval metric** | 5th eval metric: was the query ambiguous (multiple products match) and did the answer clarify/hedge or silently guess? FCRA misses this — all four can PASS while the system answered the wrong product. Slots into `_METRICS` + `evaluate_row`. |
| **Ambiguity — content scan (per-corpus)** | Detect ambiguous *content* at ingestion, not just at query time. (A) identifier-collision scan over `product_id`/`product_name` (normalize + edit-distance, deterministic); (B) embedding-proximity scan (per-product centroids, nearest-neighbor in Qdrant) for near-duplicate content; (C) segmenter confidence. Wire as an auto-on-crawl background step + `/ambiguity-report` endpoint + dashboard panel + on-demand re-run button. A/C need the chunker's `product_id`; B can run on chunks now. |
| **Ambiguity — re-enable clarification** | The graph's dormant `resolve_scope → request_clarification` path is switched off (`needs_clarification` always False). Re-enable so ambiguous queries ask "TS-200, TS-200A, or TS-200B?" instead of guessing. The query-time metric measures it; this fixes it. |
| ~~**Crawl progress / live logs in the UI**~~ | ✅ Done — in-memory log ring buffer (`log_buffer.py`) + `GET /logs?after=seq`, a collapsible terminal "Live logs" panel that polls while open, and per-page crawl progress lines (`crawl emerson.com: 2/10 pages …`). |
| **JS-rendered (SPA) crawling** | The crawler fetches static HTML (`httpx`), so JavaScript-rendered sites yield no text and no links — e.g. `discreteautomation.emerson.com` returned 132 KB of `<script>` tags, 0 anchors, `no_text: 1`. Preferred fix: add a **Playwright** fetch path in `crawl.py` behind an `engine: "playwright" \| "httpx"` field on `POST /ingest/web` (httpx stays the default — Playwright is opt-in because it adds ~400 MB to the image and is 3–5× slower). Playwright renders the page, waits for network idle, then hands the DOM to the existing `trafilatura` + BFS pipeline unchanged. Alternative for well-behaved sites: parse `sitemap.xml` to get canonical URLs before crawling, which sidesteps JS rendering for the link-discovery problem even if the pages themselves are static. `www.emerson.com` is server-rendered and already crawls fine; this unblocks SPA-heavy product catalogs. |
| **Dashboard flow strip auto-derives from the graph** | The `/dashboard` flow strip (`_flow_strip()` in `dashboard.py`) is hand-drawn, so it drifts if a graph node is added/removed. Derive the query lane from `graph.get_graph()` so it stays in sync automatically |
