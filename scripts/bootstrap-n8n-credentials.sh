#!/usr/bin/env bash
# bootstrap-n8n-credentials.sh — create n8n credentials on a fresh deploy
#
# Run once after n8n is up and you have accepted the license / created the
# owner account. Re-running is safe: existing credentials are left unchanged.
#
# Usage:
#   N8N_URL=http://localhost:5678 \
#   N8N_USER=admin@example.com    \
#   N8N_PASS=yourpassword         \
#   GEMINI_API_KEY=AIza...        \
#   LANGCHAIN_API_KEY=ls__...     \
#   ./scripts/bootstrap-n8n-credentials.sh

set -euo pipefail

N8N_URL="${N8N_URL:-http://localhost:5678}"
N8N_USER="${N8N_USER:?Set N8N_USER (n8n owner email)}"
N8N_PASS="${N8N_PASS:?Set N8N_PASS (n8n owner password)}"
GEMINI_API_KEY="${GEMINI_API_KEY:?Set GEMINI_API_KEY}"
LANGCHAIN_API_KEY="${LANGCHAIN_API_KEY:-}"   # optional — only needed if LangSmith tracing is on

# ── 1. Authenticate ──────────────────────────────────────────────────────────
echo "Authenticating with n8n at $N8N_URL…"
COOKIE_JAR=$(mktemp)
LOGIN_RESP=$(curl -sf -c "$COOKIE_JAR" -X POST "$N8N_URL/rest/login" \
  -H "Content-Type: application/json" \
  -d "{\"email\":\"$N8N_USER\",\"password\":\"$N8N_PASS\"}")
echo "  Logged in as $(echo "$LOGIN_RESP" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('data',{}).get('email','unknown'))")"

# Helper: create credential if name doesn't already exist
create_if_missing() {
  local name="$1" type="$2" data="$3"
  # Check if already exists
  EXISTING=$(curl -sf -b "$COOKIE_JAR" "$N8N_URL/rest/credentials" \
    | python3 -c "import sys,json; creds=json.load(sys.stdin).get('data',[]); print(next((c['id'] for c in creds if c['name']=='$name'),''))")
  if [[ -n "$EXISTING" ]]; then
    echo "  SKIP '$name' — already exists (id=$EXISTING)"
  else
    ID=$(curl -sf -b "$COOKIE_JAR" -X POST "$N8N_URL/rest/credentials" \
      -H "Content-Type: application/json" \
      -d "{\"name\":\"$name\",\"type\":\"$type\",\"data\":$data}" \
      | python3 -c "import sys,json; print(json.load(sys.stdin)['data']['id'])")
    echo "  CREATED '$name' (id=$ID)"
  fi
}

# ── 2. Gemini API key (HTTP Header Auth) ────────────────────────────────────
echo "Setting up 'Gemini API Key'…"
create_if_missing \
  "Gemini API Key" \
  "httpHeaderAuth" \
  "{\"name\":\"key\",\"value\":\"$GEMINI_API_KEY\"}"

# ── 3. LangSmith API key (HTTP Header Auth) — optional ──────────────────────
if [[ -n "$LANGCHAIN_API_KEY" ]]; then
  echo "Setting up 'LangSmith API Key'…"
  create_if_missing \
    "LangSmith API Key" \
    "httpHeaderAuth" \
    "{\"name\":\"x-api-key\",\"value\":\"$LANGCHAIN_API_KEY\"}"
else
  echo "  SKIP 'LangSmith API Key' — LANGCHAIN_API_KEY not set"
fi

rm -f "$COOKIE_JAR"
echo ""
echo "Done. Import/activate workflows in the n8n UI to use these credentials."
