#!/usr/bin/env bash
# Start (or restart) everything the live site needs on the engine machine, detached from any terminal:
#   the app (analysis engine) on :8765, the authenticated gateway on 127.0.0.1:11500, and a Cloudflare quick tunnel;
# then point the Render service at the tunnel's new address (OLLAMA_URL, ENGINE_URL) and redeploy it.
# Needs: ~/.local/share/momo-app/venv (pip install -r requirements.txt), ~/.local/share/momo-gateway/venv,
# ~/.local/bin/cloudflared, ~/.config/momo/ollama_gateway.env (OLLAMA_GATEWAY_KEY), and a logged-in Render CLI.
# Optional: ~/.config/momo/database.env (DATABASE_URL, the firm's Postgres on Neon, mode 600). The engine and the
# Render service then share one client book and run history; without it the engine uses data/firm/firm.db (SQLite).
# See docs/remote_ollama.md. A named Cloudflare tunnel (stable hostname) removes the need to update Render.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
APP="$HOME/.local/share/momo-app"
LOGS="$APP/logs"
SERVICE="${RENDER_SERVICE_ID:-srv-dburd1gm7kps73d96gk0}"
mkdir -p "$LOGS"

pkill -f "uvicorn api.server:app --host 0.0.0.0 --port 8765" || true
pkill -f "scripts/ollama_gateway.py" || true
pkill -x cloudflared || true
sleep 2
# A solver worker forked from the engine inherits its listening socket; one that is blocked ignores SIGTERM and
# would keep :8765 taken. Force-stop whatever still holds the port.
for _ in 1 2 3 4 5; do
  PIDS=$(ss -ltnp 2>/dev/null | awk '/:8765 /' | grep -o 'pid=[0-9]*' | cut -d= -f2 | sort -u || true)
  [ -z "$PIDS" ] && break
  kill -9 $PIDS 2>/dev/null || true
  sleep 1
done

cd "$REPO"
DBENV="$HOME/.config/momo/database.env"
setsid nohup bash -c '[ -f "'"$DBENV"'" ] && { set -a; . "'"$DBENV"'"; set +a; };
  exec "'"$APP"'/venv/bin/python" -m uvicorn api.server:app --host 0.0.0.0 --port 8765' \
  > "$LOGS/app.log" 2>&1 < /dev/null &
setsid nohup bash -c 'set -a; . "$HOME/.config/momo/ollama_gateway.env"; set +a;
  exec "$HOME/.local/share/momo-gateway/venv/bin/python" "'"$REPO"'/scripts/ollama_gateway.py"' \
  > "$LOGS/gateway.log" 2>&1 < /dev/null &
setsid nohup "$HOME/.local/bin/cloudflared" tunnel --no-autoupdate --protocol http2 --url http://127.0.0.1:11500 \
  > "$LOGS/tunnel.log" 2>&1 < /dev/null &

URL=""
for _ in $(seq 1 45); do
  URL=$(grep -oE "https://[a-z0-9-]+\.trycloudflare\.com" "$LOGS/tunnel.log" | head -1 || true)
  [ -n "$URL" ] && break
  sleep 2
done
[ -n "$URL" ] || { echo "tunnel did not start; see $LOGS/tunnel.log"; exit 1; }
echo "$URL" > "$LOGS/tunnel_url.txt"
echo "tunnel: $URL"

set -a; . "$HOME/.config/momo/ollama_gateway.env"; set +a
TOKEN=$(python3 -c "import re,os;print(re.search(r'^\s+key:\s*(\S+)',open(os.path.expanduser('~/.render/cli.yaml')).read(),re.M).group(1))")
KVS=("OLLAMA_URL=$URL" "ENGINE_URL=$URL/engine" "OLLAMA_API_KEY=$OLLAMA_GATEWAY_KEY" "ENGINE_API_KEY=$OLLAMA_GATEWAY_KEY")
if [ -f "$DBENV" ]; then set -a; . "$DBENV"; set +a; KVS+=("DATABASE_URL=$DATABASE_URL"); fi
for kv in "${KVS[@]}"; do
  k=${kv%%=*}; v=${kv#*=}
  body=$(python3 -c "import json,sys;print(json.dumps({'value':sys.argv[1]}))" "$v")
  code=$(curl -s -o /dev/null -w '%{http_code}' -X PUT -H "Authorization: Bearer $TOKEN" \
    -H "Content-Type: application/json" --data "$body" "https://api.render.com/v1/services/$SERVICE/env-vars/$k")
  echo "Render $k: HTTP $code"
done
render deploys create "$SERVICE" --confirm -o text >/dev/null && echo "Render redeploy started (about 1 minute)"
