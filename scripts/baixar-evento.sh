#!/usr/bin/env bash
# Baixa ou atualiza, em evento/ (fora do git), os dados públicos da organização do Builders Day Rio
# (github.com/jucmaluco/builders-day-rio, pasta mobilidade/): GTFS, exemplos do replay e chegadas_observadas.py.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
if [ -d evento/.git ]; then
  git -C evento pull -q --ff-only
else
  git clone -q --depth 1 --filter=blob:none --sparse https://github.com/jucmaluco/builders-day-rio.git evento
  git -C evento sparse-checkout set mobilidade
fi
echo "evento/: $(git -C evento log -1 --format='%h de %cs')"
