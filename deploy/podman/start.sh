#!/bin/sh
# Sobe a stack do Vlade-RAG em ordem, esperando o que depende de rede.
# Motivo: o servico one-shot "migrate" do podman-compose pode iniciar antes de o
# DNS do aardvark publicar "postgres", falhando com "Name or service not known".
set -eu

DIR=${VRAG_DIR:-/srv/vlade-rag}
COMPOSE="podman-compose -p vlade-rag -f $DIR/deploy/compose/docker-compose.resolved.yml --profile dev"

echo "[vrag] gerando compose resolvido"
python3 "$DIR/resolve_compose.py" "$DIR/deploy/compose/docker-compose.yml" "$DIR/.env" \
  "$DIR/deploy/compose/docker-compose.resolved.yml"

echo "[vrag] subindo banco e cache"
$COMPOSE up -d --force-recreate postgres valkey

echo "[vrag] aguardando o Postgres aceitar conexoes"
i=0
while [ "$i" -lt 40 ]; do
  if podman healthcheck run vlade-rag_postgres_1 >/dev/null 2>&1; then break; fi
  i=$((i + 1)); sleep 2
done

echo "[vrag] migracoes (com tentativas)"
i=0
while [ "$i" -lt 5 ]; do
  $COMPOSE up -d --force-recreate migrate >/dev/null 2>&1 || true
  sleep 6
  code=$(podman inspect vlade-rag_migrate_1 --format '{{.State.ExitCode}}' 2>/dev/null || echo 1)
  if [ "$code" = "0" ]; then echo "[vrag] migracoes ok"; break; fi
  echo "[vrag] migracao tentativa $((i + 1)) falhou (exit $code)"
  i=$((i + 1))
done

echo "[vrag] subindo a API"
$COMPOSE up -d --force-recreate api

i=0
while [ "$i" -lt 30 ]; do
  if curl -sf -m 3 http://127.0.0.1:8000/health/ready >/dev/null 2>&1; then
    echo "[vrag] API pronta"; exit 0
  fi
  i=$((i + 1)); sleep 2
done
echo "[vrag] API nao respondeu em 60s" >&2
exit 1
