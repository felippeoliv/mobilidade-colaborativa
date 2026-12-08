#!/usr/bin/env bash
# Publica o commit atual (HEAD) na VPS, em /docker/mobilidade-colaborativa.
#   ./publicar.sh [console|valeu|tudo] [root@host]      (padrão: tudo)
#   console: reconstrói a imagem e recria console e coletor
#   valeu:   recria o valeu (e o whisper, se a imagem mudou)
# Na VPS ficam como estão: .env e dados/. O banco só é recriado se a definição dele mudar no compose.yml.
# A versão anterior fica em anterior/ (volta: copiar de anterior/ e rodar o docker compose up de novo).
# Chave SSH ou opções extras: MC_SSH="-i ~/.ssh/minha_chave" ./publicar.sh
#
#   ./publicar.sh hml [root@host]    homologação: publica o HEAD em /docker/mobilidade-hml (compose.hml.yml), só console
#                                    e coletor, banco e imagem próprios; a produção não é tocada. Precisa do .env de lá.
set -euo pipefail
ALVO="${1:-tudo}"
VPS="${2:-${MC_VPS:-root@187.127.53.75}}"
DIR=/docker/mobilidade-colaborativa
if [ "$ALVO" = hml ]; then
  DIR=/docker/mobilidade-hml
  cd "$(git rev-parse --show-toplevel)"
  if [ -n "$(git status --porcelain -- console banco compose.hml.yml)" ]; then
    echo "Há mudanças sem commit em console/, banco/ ou compose.hml.yml. A HML publica o HEAD: faça o commit antes."; exit 1
  fi
  TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
  mkdir -p "$TMP/novo"
  git archive --format=tar HEAD console banco compose.hml.yml | tar -x -C "$TMP/novo"
  mv "$TMP/novo/compose.hml.yml" "$TMP/novo/compose.yml"
  echo "$(git rev-parse --short HEAD) $(git log -1 --format=%cI) $(git log -1 --format=%s) [$(git rev-parse --abbrev-ref HEAD)]" > "$TMP/novo/VERSAO"
  # os dados da organização (GTFS e o script de chegadas) vêm da produção, só leitura
  tar -C "$TMP" -cf - novo | ssh -4 ${MC_SSH:-} "$VPS" "set -e; cd $DIR; test -f .env || { echo 'falta $DIR/.env'; exit 1; }
    rm -rf novo anterior; tar -x; mkdir anterior
    for x in console banco compose.yml VERSAO; do if [ -e \$x ]; then mv \$x anterior/; fi; mv novo/\$x .; done
    rm -rf novo; mkdir -p dados/lake
    [ -d evento ] || cp -r /docker/mobilidade-colaborativa/evento .
    docker compose up -d --build 2>&1 | tail -4
    echo; echo \"publicado na HML: \$(cat VERSAO)\"; docker compose ps --format '{{.Name}}  {{.Status}}'"
  exit 0
fi
case "$ALVO" in
  console) SUBIR="docker compose up -d --build console coletor" ;;
  valeu)   SUBIR="docker compose up -d --build whisper && docker compose up -d --force-recreate --no-deps valeu" ;;
  tudo)    SUBIR="docker compose up -d --build && docker compose up -d --force-recreate --no-deps valeu" ;;
  *) echo "uso: $0 [console|valeu|tudo] [root@host]"; exit 1 ;;
esac
cd "$(git rev-parse --show-toplevel)"
if [ -n "$(git status --porcelain -- console valeu banco compose.yml)" ]; then
  echo "Há mudanças sem commit em console/, valeu/, banco/ ou compose.yml. O deploy publica o HEAD: faça o commit antes."; exit 1
fi
[ -f evento/mobilidade/referencias/gtfs_schedule.zip ] || scripts/baixar-evento.sh

export COPYFILE_DISABLE=1                     # sem os arquivos ._* do macOS no pacote
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/novo/evento/mobilidade/referencias" "$TMP/novo/evento/mobilidade/scripts"
git archive --format=tar HEAD console valeu banco compose.yml | tar -x -C "$TMP/novo"
cp evento/mobilidade/referencias/gtfs_schedule.zip "$TMP/novo/evento/mobilidade/referencias/"
cp evento/mobilidade/scripts/chegadas_observadas.py "$TMP/novo/evento/mobilidade/scripts/"
echo "$(git rev-parse --short HEAD) $(git log -1 --format=%cI) $(git log -1 --format=%s)" > "$TMP/novo/VERSAO"

# uma conexão ssh só: várias seguidas o fail2ban da VPS bloqueia
tar -C "$TMP" -cf - novo | ssh -4 ${MC_SSH:-} "$VPS" "set -e; cd $DIR; test -f .env || { echo 'falta $DIR/.env'; exit 1; }
  rm -rf novo anterior; tar -x; mkdir anterior
  for x in console valeu banco evento compose.yml VERSAO; do if [ -e \$x ]; then mv \$x anterior/; fi; mv novo/\$x .; done
  rm -rf novo anterior/valeu/node_modules
  mkdir -p dados/lake dados/valeu
  $SUBIR 2>&1 | tail -4
  echo; echo \"publicado: \$(cat VERSAO)\"; docker compose ps --format '{{.Name}}  {{.Status}}'"
