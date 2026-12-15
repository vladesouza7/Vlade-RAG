#!/usr/bin/env python3
"""Resolve ${VAR}, ${VAR-default}, ${VAR:-default} e ${VAR:?msg} de um compose.

O podman-compose 1.3 do DietPi não interpola variáveis declaradas dentro de
ancoras YAML (x-app-env / <<: *app-env): passa a string literal para o
container. Este script gera uma copia com os valores já resolvidos, a partir
do .env do projeto.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

PAT = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?:(:?[-?])([^}]*))?\}")


def load_env(path: Path) -> dict[str, str]:
    env: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        env[key] = value
    return env


def resolve(text: str, env: dict[str, str], problems: list[str]) -> str:
    def repl(m: re.Match[str]) -> str:
        name, op, arg = m.group(1), m.group(2), m.group(3) or ""
        has = name in env and env[name] != ""
        if op == ":-":
            out = env[name] if has else arg
        elif op == "-":
            out = env[name] if name in env else arg
        elif op == ":?":
            if not has:
                problems.append(f"{name}: obrigatória e vazia ({arg})")
                return ""
            out = env[name]
        else:
            out = env.get(name, "")
        # {..} e [..] seriam lidos como mapa/lista YAML; aspas mantem string JSON
        if out.startswith(("{", "[")):
            return "'" + out.replace("'", "''") + "'"
        return out

    return PAT.sub(repl, text)


def main() -> int:
    src = Path(sys.argv[1])
    envf = Path(sys.argv[2])
    out = Path(sys.argv[3])
    env = load_env(envf)
    problems: list[str] = []
    text = resolve(src.read_text(encoding="utf-8"), env, problems)
    if problems:
        print("PENDENCIAS:\n  " + "\n  ".join(problems), file=sys.stderr)
        return 2
    out.write_text(text, encoding="utf-8")
    out.chmod(0o600)  # o arquivo carrega segredos resolvidos
    left = PAT.findall(text)
    print(f"ok: {out} ({len(text)} bytes) | placeholders restantes: {len(left)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
