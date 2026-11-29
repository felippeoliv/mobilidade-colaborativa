#!/usr/bin/env bash
# Publica o commit atual do bot na VPS: empacota front-end/ (git archive), envia e sobe o container.
#   front-end/deploy/publicar.sh [root@host]
# O .env da VPS (/docker/valeu/.env) e a pasta data/ (sessão do WhatsApp, cache do Whisper) ficam como estão.
set -euo pipefail
VPS="${1:-root@187.127.53.75}"
DIR=/docker/valeu
cd "$(git rev-parse --show-toplevel)"
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/app"
git archive --format=tar HEAD:front-end | tar -x -C "$TMP/app"
cp front-end/deploy/compose.yml "$TMP/compose.yml"
# uma conexão ssh só (várias seguidas o fail2ban da VPS bloqueia)
tar -C "$TMP" -cf - app compose.yml | ssh "$VPS" "set -e; mkdir -p $DIR/data && cd $DIR && rm -rf app.novo && mkdir app.novo && \
  tar -x -C app.novo && rm -rf app.ant && (test -d app && mv app app.ant || true) && mv app.novo/app app && \
  mv app.novo/compose.yml compose.yml && rm -rf app.novo && test -f .env && \
  (grep -q '^MONITOR_TOKEN=' .env || sed -n 's/^FEEDBACK_TOKEN=/MONITOR_TOKEN=/p' /docker/monitor-colaborativo/.env >> .env) && \
  docker compose up -d --force-recreate app 2>&1 | tail -3 && docker compose ps --format '{{.Name}} {{.Status}}'"
