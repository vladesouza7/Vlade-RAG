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
"""
from __future__ import annotations

import sys
from pathlib import Path

KB_ANTES = "VLADE_DEFAULT_KB_CONFIG: ${VLADE_DEFAULT_KB_CONFIG:-{}}"
KB_DEPOIS = "VLADE_DEFAULT_KB_CONFIG: ${VLADE_DEFAULT_KB_CONFIG}"
RUSTFS_BLOCO = (
    "      rustfs:\n"
    "        condition: service_healthy\n"
    "        required: false\n"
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

    if RUSTFS_BLOCO in texto:
        texto = texto.replace(RUSTFS_BLOCO, "")
        mudancas.append("depends_on rustfs removido")

    if mudancas:
        path.write_text(texto, encoding="utf-8")
        for m in mudancas:
            print("aplicado:", m)
    else:
        print("nada a fazer: compose ja compativel com podman-compose 1.3")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
