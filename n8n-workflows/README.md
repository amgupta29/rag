# n8n Workflows

Most of the RAG system now runs natively in the FastAPI backend — query
(`POST /invoke`), PDF/text ingestion (`POST /ingest/file`, `/ingest/text`), and
the hourly faithfulness evaluator (`app/core/evaluator.py`). The **only** workflow
still in n8n is web-crawl ingestion.

---

## Workflows

| File | Trigger | Purpose |
|------|---------|---------|
| `web-crawl-ingestion.json` | `POST /webhook/web-crawl` | Crawl a site → chunk → embed (Gemini) → upsert to Qdrant |

Porting this into the backend is tracked as follow-up work; until then it runs in
the `n8n-platform` instance on the shared `n8n-shared` Docker network so it can
reach `qdrant:6333` and read `GEMINI_API_KEY`.

---

## Required Credentials

Configure in **n8n → Settings → Credentials** before activating:

| Credential name | Type | Configuration | Value |
|-----------------|------|---------------|-------|
| `Gemini Query Auth` | Query Auth | Param name: `key` | Your `GEMINI_API_KEY` from `.env.keys` |

---

## Importing into n8n

1. Open n8n UI → **Workflows** → **Import from File**
2. Select `web-crawl-ingestion.json`
3. Configure the credential above before activating

To re-import after changes:

```bash
# from the n8n-platform directory — re-runs the auto-import setup container
docker compose rm -sf n8n-setup && docker compose up -d n8n-setup
```
