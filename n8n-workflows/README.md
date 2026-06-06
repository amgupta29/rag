# n8n Workflows

This folder is the Git-sync target for n8n's built-in version control. Any workflow saved in the n8n canvas will be pushed here automatically once Git integration is configured.

## Workflows

| File | Purpose |
|------|---------|
| `ingestion-pipeline.json` | Watches a Google Drive folder, chunks documents, embeds them with OpenAI, and upserts into Qdrant |
| `production-rag.json` | Webhook entrypoint — receives user queries and proxies them to the LangGraph API |

## Importing into n8n

1. Open n8n UI → **Workflows** → **Import from File**
2. Select the `.json` file
3. Configure the credentials listed below before activating

## Required Credentials (configure in n8n Credential Vault)

### `Google Drive OAuth2`
- Type: `Google Drive OAuth2 API`
- Client ID / Secret from [Google Cloud Console](https://console.cloud.google.com/)
- Scopes required: `https://www.googleapis.com/auth/drive.readonly`

### `OpenAI API Key`
- Type: `HTTP Header Auth`
- Header name: `Authorization`
- Value: `Bearer sk-...`

### `Qdrant API Key`
- Type: `HTTP Header Auth`
- Header name: `api-key`
- Value: your Qdrant API key (blank for local dev)

### `LangGraph API Key`
- Type: `HTTP Header Auth`
- Header name: `X-API-Key`
- Value: the key set in your `backend-agent` FastAPI app

## n8n Variables (set in Settings → Variables)

| Variable | Example value | Used in |
|----------|--------------|---------|
| `GDRIVE_FOLDER_ID` | `1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgVE2upms` | ingestion-pipeline |
| `QDRANT_URL` | `http://qdrant:6333` | ingestion-pipeline |
| `QDRANT_COLLECTION` | `rag_documents` | ingestion-pipeline |
| `LANGGRAPH_API_URL` | `http://backend-agent:8000` | production-rag |

## Git Integration Setup

1. n8n UI → **Settings** → **Version Control**
2. Set **Repository URL** to this repo's remote
3. Set **Branch** to `main` (or `develop`)
4. Set **Read/Write** SSH key
5. Enable **Auto-push on save**

After setup, every canvas save commits `n8n-workflows/*.json` directly to this folder.
