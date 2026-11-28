#!/usr/bin/env bash
# Publica o commit atual na VPS: empacota prototipo/ (git archive), envia, reconstrói e sobe o container.
#   prototipo/deploy/publicar.sh [root@host]
set -euo pipefail
VPS="${1:-root@187.127.53.75}"
DIR=/docker/monitor-colaborativo
cd "$(git rev-parse --show-toplevel)"
git archive --format=tar HEAD:prototipo | ssh "$VPS" "mkdir -p $DIR/app && rm -rf $DIR/app/* && tar -x -C $DIR/app"
scp -q prototipo/deploy/compose.yml "$VPS:$DIR/compose.yml"
ssh "$VPS" "cd $DIR && test -f .env && docker compose up -d --build 2>&1 | tail -3 && docker compose ps --format '{{.Name}} {{.Status}}'"
