.PHONY: start stop restart logs import-workflows reimport dev rebuild status clean

COMPOSE := docker compose -f infra/docker-compose.yml

# The n8n container name in n8n-platform (set by container_name: rag-n8n)
N8N_CONTAINER ?= rag-n8n

# Start Qdrant + LangGraph backend
# n8n is managed separately in n8n-platform
start:
	$(COMPOSE) up -d
	@echo ""
	@echo "  Backend API  →  http://localhost:$$(grep '^BACKEND_PORT' .env | cut -d= -f2)"
	@echo "  Qdrant REST  →  http://localhost:6333"
	@echo ""
	@echo "To import RAG workflows into n8n: make import-workflows"

stop:
	$(COMPOSE) down

restart: stop start

logs:
	$(COMPOSE) logs -f

# ── Workflow management ───────────────────────────────────────────────────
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

# ── Local dev ────────────────────────────────────────────────────────────
dev:
	cd python-backend && set -a && source ../.env && source ../.env.keys && set +a && .venv/bin/python -m langgraph_cli dev

# ── Backend ───────────────────────────────────────────────────────────────
rebuild:
	$(COMPOSE) build agent
	$(COMPOSE) up -d --no-deps agent

# ── Status ────────────────────────────────────────────────────────────────
status:
	$(COMPOSE) ps

# ── Teardown (destructive) ────────────────────────────────────────────────
clean:
	@echo "WARNING: destroys all vector data."
	@printf "Type 'yes' to continue: " && read ans && [ "$$ans" = "yes" ]
	$(COMPOSE) down -v --remove-orphans
