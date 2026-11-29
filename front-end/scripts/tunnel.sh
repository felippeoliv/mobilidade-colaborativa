#!/bin/bash
# Abre um túnel HTTPS público pro servidor e grava o endereço no .env (PUBLIC_URL).
set -euo pipefail
cd "$(dirname "$0")/.."
PORT=$(sed -n 's/^PORT=//p' .env); PORT=${PORT:-3000}
LOG=/tmp/mobi-tunnel.log
cloudflared tunnel --no-autoupdate --protocol http2 --url "http://localhost:$PORT" >"$LOG" 2>&1 &
echo -n "Abrindo túnel"
for i in $(seq 1 30); do
  URL=$(grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' "$LOG" | head -1 || true)
  [ -n "$URL" ] && break; echo -n .; sleep 1
done; echo
[ -z "$URL" ] && { echo "Túnel não subiu, veja $LOG"; exit 1; }
sed -i '' "s#^PUBLIC_URL=.*#PUBLIC_URL=$URL#" .env
echo "🌐 $URL  (gravado no .env; reinicie o servidor: npm run live)"
wait
