#!/usr/bin/env bash
# Publica o commit atual na VPS: empacota prototipo/ (git archive), envia, reconstrói e sobe o container.
#   prototipo/deploy/publicar.sh [root@host]
set -euo pipefail
VPS="${1:-root@187.127.53.75}"
DIR=/docker/monitor-colaborativo
cd "$(git rev-parse --show-toplevel)"
ORG="${MC_DADOS_ORG:-$HOME/Projects/Personal/builders-day-rio/mobilidade}"
# uma conexão ssh só: código, compose e os arquivos da organização que o coletor usa (GTFS e chegadas) num tar
# (várias conexões seguidas o fail2ban da VPS bloqueia)
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/app" "$TMP/org/referencias" "$TMP/org/scripts"
git archive --format=tar HEAD:prototipo | tar -x -C "$TMP/app"
cp prototipo/deploy/compose.yml "$TMP/compose.yml"
cp "$ORG/referencias/gtfs_schedule.zip" "$TMP/org/referencias/"
cp "$ORG/scripts/chegadas_observadas.py" "$TMP/org/scripts/"
tar -C "$TMP" -cf - app compose.yml org | ssh "$VPS" "set -e; mkdir -p $DIR/lake && cd $DIR && rm -rf app.novo && mkdir app.novo && \
  tar -x -C app.novo && rm -rf app org.ant && mv app.novo/app app && mv app.novo/compose.yml compose.yml && \
  (test -d org && mv org org.ant || true) && mv app.novo/org org && rm -rf app.novo org.ant && \
  test -f .env && docker compose up -d --build 2>&1 | tail -3 && docker compose ps --format '{{.Name}} {{.Status}}'"
