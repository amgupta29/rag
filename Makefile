.PHONY: start stop restart logs dev rebuild status clean

COMPOSE := docker compose -f infra/docker-compose.yml

# Start Qdrant + LangGraph backend
start:
	$(COMPOSE) up -d
	@echo ""
	@echo "  Backend API  →  http://localhost:$$(grep '^BACKEND_PORT' .env | cut -d= -f2)"
	@echo "  Qdrant REST  →  http://localhost:6333"
	@echo ""

stop:
	$(COMPOSE) down

restart: stop start

logs:
	$(COMPOSE) logs -f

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
