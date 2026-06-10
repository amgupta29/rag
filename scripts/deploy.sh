#!/usr/bin/env bash
# deploy.sh — production deploy for rag_v0.2 (single stack, no n8n)
#
# Usage:
#   ./deploy.sh
#
# First-time setup on the droplet:
#   1. git clone <rag-repo> /opt/rag_v0.2
#   2. scp .env.keys user@droplet:/opt/rag_v0.2/.env.keys
#   3. ./deploy.sh

set -euo pipefail

RAG_DIR="$(cd "$(dirname "$0")/.." && pwd)"

echo "=== RAG stack ==="

echo "  Pulling latest code…"
git -C "$RAG_DIR" pull --ff-only

echo "  Building and starting containers…"
docker compose -f "$RAG_DIR/infra/docker-compose.yml" up -d --build

echo "  Waiting for backend health check…"
timeout 60 bash -c \
  'until docker inspect --format="{{.State.Health.Status}}" rag-agent 2>/dev/null | grep -q healthy; do sleep 3; done' \
  && echo "  python-backend is healthy" \
  || echo "  WARNING: python-backend did not become healthy within 60s — check logs"

echo ""
echo "=== Done ==="
echo "  Backend:   http://$(hostname -I | awk '{print $1}'):8000"
echo "  Dashboard: http://$(hostname -I | awk '{print $1}'):8000/dashboard"
