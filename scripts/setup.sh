#!/usr/bin/env bash
# setup.sh — one-shot dev environment bootstrap
# Run from the project root: ./scripts/setup.sh

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BACKEND="$ROOT/python-backend"

echo "==> Checking prerequisites..."
command -v uv >/dev/null 2>&1 || { echo "ERROR: uv not found. Install it: https://docs.astral.sh/uv/getting-started/installation/"; exit 1; }
command -v docker >/dev/null 2>&1 || { echo "ERROR: docker not found. Install Docker Desktop."; exit 1; }

echo "==> Scaffolding env files..."
if [ ! -f "$ROOT/.env.keys" ]; then
    cp "$ROOT/.env.keys.example" "$ROOT/.env.keys"
    echo "    Created .env.keys — fill in your API keys before running the stack."
else
    echo "    .env.keys already exists, skipping."
fi

echo "==> Setting up python-backend venv..."
cd "$BACKEND"
uv venv --python 3.12
uv pip install -r requirements.txt

echo ""
echo "Done. Next steps:"
echo ""
echo "  1. Add your API keys to .env.keys"
echo "  2. make start              # start Qdrant + backend"
echo "  3. make import-workflows   # load n8n workflows (n8n-platform must be running)"
echo ""
echo "Local dev (LangGraph Studio):"
echo "  cd python-backend && .venv/bin/python -m langgraph_cli dev"
