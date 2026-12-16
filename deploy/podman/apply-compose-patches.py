#!/usr/bin/env python3
"""Ajustes no docker-compose.yml para rodar com podman-compose 1.3.

Idempotente: pode rodar quantas vezes quiser. Aplica apenas o que ainda falta e
avisa quando o upstream corrigir o problema.

1. ``VLADE_DEFAULT_KB_CONFIG: ${VLADE_DEFAULT_KB_CONFIG:-{}}`` — o default com
   chaves deixa uma chave ``}`` sobrando no valor injetado, e a aplicacao quebra
   em ``SettingsError``/``JSONDecodeError``. Trocamos por ``${VAR}`` simples
   (o compose resolvido sempre define a variavel).
2. ``depends_on: rustfs`` com ``required: false`` no servico ``api`` — o
   podman-compose 1.3 estoura ``KeyError: 'rustfs'`` quando o servico pertence a
   outro profile. Removemos o bloco (quem usa o profile ``s3`` sobe o rustfs
   explicitamente).
3. Repassa ``VLADE_PROVIDERS__COMPATIBLE__COARENA__BASE_URL`` e
   ``...__API_KEY`` para o ``x-app-env``. O upstream só lista o Groq como
   exemplo de provedor compatível; sem essas duas linhas o provider ``coarena``
   configurado no ``.env`` não chega ao container.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

KB_ANTES = "VLADE_DEFAULT_KB_CONFIG: ${VLADE_DEFAULT_KB_CONFIG:-{}}"
KB_DEPOIS = "VLADE_DEFAULT_KB_CONFIG: ${VLADE_DEFAULT_KB_CONFIG}"
# Bloco depends_on: rustfs (pode vir com comentario no final da linha)
RUSTFS_RE = re.compile(
    r"      rustfs:\n        condition: service_healthy\n        required: false[^\n]*\n"
)
OPENROUTER_LINHA = "  VLADE_PROVIDERS__OPENROUTER__API_KEY: ${OPENROUTER_API_KEY:-}\n"
COARENA_BLOCO = (
    "  VLADE_PROVIDERS__COMPATIBLE__COARENA__BASE_URL: ${VLADE_PROVIDERS__COMPATIBLE__COARENA__BASE_URL:-}\n"
    "  VLADE_PROVIDERS__COMPATIBLE__COARENA__API_KEY: ${VLADE_PROVIDERS__COMPATIBLE__COARENA__API_KEY:-}\n"
)


def main() -> int:
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "docker-compose.yml")
    texto = path.read_text(encoding="utf-8")
    mudancas: list[str] = []

    if KB_ANTES in texto:
        texto = texto.replace(KB_ANTES, KB_DEPOIS)
        mudancas.append("KB config: ${VAR:-{}} -> ${VAR}")
    elif KB_DEPOIS not in texto:
        print("aviso: linha do VLADE_DEFAULT_KB_CONFIG nao reconhecida", file=sys.stderr)

    texto, n = RUSTFS_RE.subn("", texto)
    if n:
        mudancas.append(f"depends_on rustfs removido ({n}x)")

    if "COMPATIBLE__COARENA__API_KEY" not in texto:
        if OPENROUTER_LINHA in texto:
            texto = texto.replace(OPENROUTER_LINHA, OPENROUTER_LINHA + COARENA_BLOCO, 1)
            mudancas.append("provedor coarena adicionado ao x-app-env")
        else:
            print("aviso: linha do OPENROUTER__API_KEY nao reconhecida", file=sys.stderr)

    if mudancas:
        path.write_text(texto, encoding="utf-8")
        for m in mudancas:
            print("aplicado:", m)
    else:
        print("nada a fazer: compose ja compativel com podman-compose 1.3")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
