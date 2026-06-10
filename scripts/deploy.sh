#!/usr/bin/env bash
# deploy.sh — production deploy for langrapgh-rag + n8n-platform
#
# Usage:
#   ./deploy.sh                          # RAG stack only
#   ./deploy.sh --n8n-dir /opt/n8n       # RAG + n8n-platform
#   N8N_DIR=/opt/n8n ./deploy.sh         # same via env var
#
# First-time setup on the droplet:
#   1. git clone <rag-repo>      /opt/langrapgh-rag
#      git clone <n8n-platform>  /opt/n8n-platform
#   2. scp .env.keys user@droplet:/opt/langrapgh-rag/.env.keys
#      scp .env.keys user@droplet:/opt/n8n-platform/.env.keys
#      scp .env      user@droplet:/opt/n8n-platform/.env    (set DROPLET_IP)
#   3. ./deploy.sh --n8n-dir /opt/n8n-platform   (starts both stacks)
#   4. (Optional) bootstrap n8n credentials: ./scripts/bootstrap-n8n-credentials.sh

set -euo pipefail

RAG_DIR="$(cd "$(dirname "$0")" && pwd)"
N8N_DIR="${N8N_DIR:-}"

while [[ $# -gt 0 ]]; do
  case $1 in
    --n8n-dir) N8N_DIR="$2"; shift 2 ;;
    *) echo "Unknown flag: $1" >&2; exit 1 ;;
  esac
done

echo "=== RAG stack ==="

# Ensure n8n-shared exists before bringing up the RAG stack.
# docker compose will also create it, but pre-creating avoids a race
# if n8n-platform is started in parallel.
if ! docker network inspect n8n-shared >/dev/null 2>&1; then
  echo "  Creating n8n-shared network…"
  docker network create n8n-shared
fi

echo "  Pulling latest code…"
git -C "$RAG_DIR" pull --ff-only

echo "  Building and starting containers…"
docker compose -f "$RAG_DIR/infra/docker-compose.yml" up -d --build

echo "  Waiting for backend health check…"
timeout 60 bash -c \
  'until docker inspect --format="{{.State.Health.Status}}" langgraph-agent 2>/dev/null | grep -q healthy; do sleep 3; done' \
  && echo "  python-backend is healthy" \
  || echo "  WARNING: python-backend did not become healthy within 60s — check logs"

# ── n8n-platform (optional) ──────────────────────────────────────────────────
if [[ -n "$N8N_DIR" ]]; then
  echo ""
  echo "=== n8n-platform ==="
  if [[ ! -f "$N8N_DIR/docker-compose.yml" ]]; then
    echo "  ERROR: $N8N_DIR/docker-compose.yml not found" >&2
    exit 1
  fi
  echo "  Starting n8n-platform (prod)…"
  make -C "$N8N_DIR" prod
  echo "  n8n available at http://$(hostname -I | awk '{print $1}'):5678"
else
  echo ""
  echo "  Tip: pass --n8n-dir /path/to/n8n-platform to deploy n8n alongside RAG"
fi

echo ""
echo "=== Done ==="
echo "  Backend:   http://$(hostname -I | awk '{print $1}'):8000"
echo "  Dashboard: http://$(hostname -I | awk '{print $1}'):8000/dashboard"
