.PHONY: start stop restart logs import-workflows reimport rebuild status clean

# The n8n container name in n8n-platform (set by container_name: rag-n8n)
N8N_CONTAINER ?= rag-n8n

# Start Qdrant + LangGraph backend
# n8n is managed separately in n8n-platform
start:
	docker compose up -d
	@echo ""
	@echo "  Backend API  →  http://localhost:$$(grep '^BACKEND_PORT' .env | cut -d= -f2)"
	@echo "  Qdrant REST  →  http://localhost:6333"
	@echo ""
	@echo "To import RAG workflows into n8n: make import-workflows"

stop:
	docker compose down

restart: stop start

logs:
	docker compose logs -f

# ── Workflow management ───────────────────────────────────────────────────
# Copies workflow JSONs into the running n8n container and imports them.
# No credentials needed — the container already has DB access.
# Prerequisite: n8n-platform must be running (docker compose up -d in n8n-platform/).
import-workflows:
	@echo "Checking n8n container is running..."
	@docker inspect $(N8N_CONTAINER) >/dev/null 2>&1 || \
	  (echo "ERROR: container '$(N8N_CONTAINER)' not found. Start n8n-platform first." && exit 1)
	@echo "Copying workflows into $(N8N_CONTAINER)..."
	docker cp ./n8n-workflows/. $(N8N_CONTAINER):/tmp/rag-workflows/
	@echo "Importing..."
	docker exec $(N8N_CONTAINER) n8n import:workflow --separate --input=/tmp/rag-workflows/
	@echo "Done. Refresh the n8n UI to see the imported workflows."

reimport: import-workflows

# ── Backend ───────────────────────────────────────────────────────────────
rebuild:
	docker compose build backend-agent
	docker compose up -d --no-deps backend-agent

# ── Status ────────────────────────────────────────────────────────────────
status:
	docker compose ps

# ── Teardown (destructive) ────────────────────────────────────────────────
clean:
	@echo "⚠️  WARNING: destroys all vector data."
	@printf "Type 'yes' to continue: " && read ans && [ "$$ans" = "yes" ]
	docker compose down -v --remove-orphans
