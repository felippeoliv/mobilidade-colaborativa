#!/bin/bash
# Túnel SSH pro Postgres da VPS: deixa 127.0.0.1:5434 do Mac apontando pro 127.0.0.1:5434 da VPS.
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; source vps.env; set +a
echo "🔌 Túnel pro banco: localhost:5434 → ${VPS_HOST}:5434 (Ctrl+C pra fechar)"
exec ssh -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -i "${VPS_SSH_KEY/#\~/$HOME}" -p "${VPS_PORT:-22}" \
  -L 5434:127.0.0.1:5434 "${VPS_USER}@${VPS_HOST}"
