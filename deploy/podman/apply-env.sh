#!/bin/sh
# Regenera o compose resolvido a partir do .env e recria as stacks.
# Uso: sh deploy/podman/apply-env.sh   (VRAG_DIR sobrescreve o caminho)
set -eu

DIR=${VRAG_DIR:-/srv/vlade-rag}

python3 "$DIR/deploy/podman/resolve_compose.py" \
  "$DIR/deploy/compose/docker-compose.yml" \
  "$DIR/.env" \
  "$DIR/deploy/compose/docker-compose.resolved.yml"

echo "[apply-env] reiniciando vrag"
systemctl --user restart vrag.service
sleep 45
if systemctl --user list-unit-files docmind.service >/dev/null 2>&1; then
  systemctl --user restart docmind.service || true
fi

systemctl --user is-active vrag.service docmind.service || true
curl -s -m 8 http://127.0.0.1:8000/health/ready || true
echo
