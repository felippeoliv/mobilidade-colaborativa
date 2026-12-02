#!/bin/bash
# Sobe a WAHA no Docker, cria a sessão do WhatsApp com o webhook do MOBI e abre o QR pra parear o chip.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -f .env ]; then
  cp .env.exemplo .env
  sed -i '' "s/^WAHA_API_KEY=.*/WAHA_API_KEY=$(openssl rand -hex 16)/" .env
  sed -i '' "s/^WEBHOOK_SECRET=.*/WEBHOOK_SECRET=$(openssl rand -hex 16)/" .env
  printf 'WAHA_DASHBOARD_USERNAME=admin\nWAHA_DASHBOARD_PASSWORD=%s\n' "$(openssl rand -hex 12)" >> .env
  echo "Criei o .env com chaves novas. Coloque o número do bot em WA_NUMBER."
fi
set -a; source .env; set +a

# Apple Silicon usa a imagem :arm (doc oficial da WAHA)
IMAGE=devlikeapro/waha; [ "$(uname -m)" = "arm64" ] && IMAGE=devlikeapro/waha:arm

if ! docker ps -a --format '{{.Names}}' | grep -qx waha; then
  docker run -d --name waha --restart unless-stopped -p 3001:3000 \
    -e WAHA_API_KEY="$WAHA_API_KEY" \
    -e WAHA_DASHBOARD_USERNAME="${WAHA_DASHBOARD_USERNAME:-admin}" \
    -e WAHA_DASHBOARD_PASSWORD="${WAHA_DASHBOARD_PASSWORD:-}" \
    -e WHATSAPP_DEFAULT_ENGINE=WEBJS \
    -e WAHA_PRINT_QR=false \
    -v waha-sessions:/app/.sessions \
    "$IMAGE"
else
  docker start waha >/dev/null
fi

API="$WAHA_URL/api"; H=(-H "X-Api-Key: $WAHA_API_KEY" -H "Content-Type: application/json")
echo -n "Esperando a WAHA subir"
until curl -sf "${H[@]}" "$API/sessions" >/dev/null; do echo -n .; sleep 2; done; echo

CONFIG=$(cat <<JSON
{"name":"$WAHA_SESSION","start":true,"config":{"webhooks":[{"url":"http://host.docker.internal:${PORT:-3000}/webhook","events":["message","poll.vote"],"customHeaders":[{"name":"X-Mobi-Secret","value":"$WEBHOOK_SECRET"}]}]}}
JSON
)
if curl -sf "${H[@]}" "$API/sessions/$WAHA_SESSION" >/dev/null; then
  curl -sf -X PUT "${H[@]}" "$API/sessions/$WAHA_SESSION" -d "$CONFIG" >/dev/null
  curl -s -X POST "${H[@]}" "$API/sessions/$WAHA_SESSION/start" >/dev/null || true
else
  curl -sf -X POST "${H[@]}" "$API/sessions" -d "$CONFIG" >/dev/null
fi

echo -n "Esperando a sessão"
for i in $(seq 1 60); do
  STATUS=$(curl -s "${H[@]}" "$API/sessions/$WAHA_SESSION" | sed -n 's/.*"status":"\([A-Z_]*\)".*/\1/p')
  [ "$STATUS" = "WORKING" ] && { echo; echo "✅ WhatsApp já conectado."; exit 0; }
  [ "$STATUS" = "SCAN_QR_CODE" ] && break
  echo -n .; sleep 2
done; echo
curl -sf "${H[@]}" "$API/$WAHA_SESSION/auth/qr?format=image" -H "Accept: image/png" -o /tmp/mobi-waha-qr.png
open /tmp/mobi-waha-qr.png
echo "📱 No celular do chip: WhatsApp → Configurações → Aparelhos conectados → Conectar aparelho → escaneie o QR."
echo "   (o QR expira rápido; se falhar, rode este script de novo)"
echo "   Painel da WAHA: $WAHA_URL/dashboard  (usuário/senha no .env)"
