"""Extracao de entidades/relacoes e carga no SQLite do graph-lite-api.

Uso:
    python ingest.py importar <kb> <graph.json>        # importa JSON ja extraido
    python ingest.py reconstruir <kb> <arquivo.md> ... # extrai do zero via LLM

Chave: lida de /srv/vlade-rag/.env (OPENROUTER_API_KEY) ou do ambiente.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

from app import DB, criar_schema

MODELO = os.environ.get("GRAPH_MODEL", "openai/gpt-4o-mini")
URL = "https://openrouter.ai/api/v1/chat/completions"

SISTEMA = (
    "Voce extrai conhecimento estruturado de textos em portugues. "
    "Devolva SOMENTE JSON valido, sem comentarios."
)

PROMPT = """Leia o trecho e extraia o que for util para um grafo de conhecimento.

Regras:
- Entidades: pessoas, lugares, objetos, instituicoes, conceitos relevantes.
- Use o nome como aparece no texto, sem artigos.
- Tipos curtos: pessoa, lugar, objeto, instituicao, conceito.
- Relacoes: fatos ligando duas entidades, no formato sujeito -> relacao curta -> objeto.
- Ignore pronomes, palavras genericas e relacoes triviais.
- Maximo de 12 entidades e 12 relacoes.

Responda exatamente:
{"entities":[{"name":"...","type":"...","description":"uma frase"}],
 "relations":[{"source":"...","relation":"...","target":"...","evidence":"trecho curto"}]}

TRECHO:
---
{texto}
---"""


def chave() -> str:
    if os.environ.get("OPENROUTER_API_KEY"):
        return os.environ["OPENROUTER_API_KEY"]
    env = Path("/srv/vlade-rag/.env")
    for linha in env.read_text(encoding="utf-8").splitlines():
        if linha.startswith("OPENROUTER_API_KEY="):
            return linha.split("=", 1)[1].strip()
    raise SystemExit("OPENROUTER_API_KEY nao encontrada")


def chunks(texto: str, tamanho: int = 3500, sobreposicao: int = 300) -> list[str]:
    texto = re.sub(r"\n{3,}", "\n\n", texto).strip()
    saida, i = [], 0
    while i < len(texto):
        saida.append(texto[i : i + tamanho])
        i += tamanho - sobreposicao
    return saida


def chamar(trecho: str, key: str) -> dict:
    corpo = {
        "model": MODELO,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SISTEMA},
            {"role": "user", "content": PROMPT.replace("{texto}", trecho)},
        ],
    }
    req = urllib.request.Request(
        URL,
        data=json.dumps(corpo).encode(),
        method="POST",
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://localhost/graph-lite",
            "X-Title": "graph-lite-api",
        },
    )
    for tentativa in range(3):
        try:
            # URL is the fixed https:// OpenRouter endpoint above.
            with urllib.request.urlopen(req, timeout=180) as r:  # noqa: S310
                dados = json.loads(r.read().decode())
            return json.loads(dados["choices"][0]["message"]["content"])
        except (urllib.error.HTTPError, KeyError, json.JSONDecodeError) as exc:
            print(f"  tentativa {tentativa + 1} falhou: {type(exc).__name__}", flush=True)
            time.sleep(3 * (tentativa + 1))
    return {"entities": [], "relations": []}


def gravar(kb: str, entidades: list[dict], relacoes: list[dict], fonte: str, limpar: bool) -> None:
    with sqlite3.connect(DB, timeout=15) as c:
        criar_schema(c)
        if limpar:
            c.execute("DELETE FROM entities WHERE kb = ?", (kb,))
            c.execute("DELETE FROM relations WHERE kb = ?", (kb,))
            c.execute("DELETE FROM entity_fts WHERE kb = ?", (kb,))
        for e in entidades:
            c.execute(
                "INSERT INTO entities(kb, name, type, description, mentions) VALUES (?,?,?,?,?) "
                "ON CONFLICT(kb, name) DO UPDATE SET type=excluded.type, "
                "description=excluded.description, mentions=entities.mentions+1",
                (
                    kb,
                    e["name"],
                    e.get("type", "conceito"),
                    e.get("description", ""),
                    e.get("mentions", 1),
                ),
            )
        c.execute("DELETE FROM entity_fts WHERE kb = ?", (kb,))
        c.execute(
            "INSERT INTO entity_fts(kb, name, description) "
            "SELECT kb, name, description FROM entities WHERE kb = ?",
            (kb,),
        )
        for r in relacoes:
            c.execute(
                "INSERT INTO relations(kb, source, target, keywords, description, weight) "
                "VALUES (?,?,?,?,?,?) ON CONFLICT(kb, source, target, keywords) DO NOTHING",
                (
                    kb,
                    r["source"],
                    r["target"],
                    r.get("relation") or r.get("keywords") or "",
                    r.get("evidence") or r.get("description") or "",
                    r.get("weight", 1.0),
                ),
            )
        c.execute(
            "INSERT INTO meta(kb, updated_at, fonte) VALUES (?,?,?) "
            "ON CONFLICT(kb) DO UPDATE SET updated_at=excluded.updated_at, fonte=excluded.fonte",
            (kb, datetime.now(UTC).isoformat(timespec="seconds"), fonte),
        )
        c.commit()


def importar(kb: str, arquivo: str) -> int:
    dados = json.loads(Path(arquivo).read_text(encoding="utf-8"))
    gravar(
        kb, dados.get("entities", []), dados.get("relations", []), Path(arquivo).name, limpar=True
    )
    print(
        f"{kb}: importado {len(dados.get('entities', []))} entidades, "
        f"{len(dados.get('relations', []))} relacoes de {arquivo}"
    )
    return len(dados.get("entities", []))


def reconstruir(kb: str, arquivos: list[Path]) -> int:
    key = chave()
    entidades: dict[str, dict] = {}
    relacoes: list[dict] = []
    for arq in arquivos:
        texto = Path(arq).read_text(encoding="utf-8")
        print(f"{kb}: {Path(arq).name} ({len(texto)} chars)", flush=True)
        for i, pedaco in enumerate(chunks(texto), 1):
            res = chamar(pedaco, key)
            for e in res.get("entities", []) or []:
                nome = str(e.get("name", "")).strip()
                if not nome or len(nome) > 80:
                    continue
                atual = entidades.get(nome.lower())
                if atual is None:
                    entidades[nome.lower()] = {
                        "name": nome,
                        "type": str(e.get("type", "conceito")).lower(),
                        "description": str(e.get("description", "")),
                        "mentions": 1,
                    }
                else:
                    atual["mentions"] += 1
                    if len(str(e.get("description", ""))) > len(atual["description"]):
                        atual["description"] = str(e["description"])
            for r in res.get("relations", []) or []:
                s = str(r.get("source", "")).strip()
                t = str(r.get("target", "")).strip()
                for ponta in (s, t):  # relacao pode citar entidade que o modelo nao listou
                    if ponta and len(ponta) <= 80 and ponta.lower() not in entidades:
                        entidades[ponta.lower()] = {
                            "name": ponta,
                            "type": "conceito",
                            "description": "",
                            "mentions": 1,
                        }
                if s.lower() in entidades and t.lower() in entidades and s.lower() != t.lower():
                    relacoes.append(
                        {
                            "source": entidades[s.lower()]["name"],
                            "target": entidades[t.lower()]["name"],
                            "relation": str(r.get("relation", "")),
                            "evidence": str(r.get("evidence", "")),
                        }
                    )
            print(f"  trecho {i}: +{len(res.get('entities', []) or [])} entidades", flush=True)
    gravar(kb, list(entidades.values()), relacoes, ",".join(a.name for a in arquivos), limpar=True)
    print(f"{kb}: {len(entidades)} entidades, {len(relacoes)} relacoes gravadas")
    return len(arquivos)


if __name__ == "__main__":
    acao = sys.argv[1] if len(sys.argv) > 1 else ""
    if acao == "importar" and len(sys.argv) == 4:
        importar(sys.argv[2], sys.argv[3])
    elif acao == "reconstruir" and len(sys.argv) >= 4:
        reconstruir(sys.argv[2], [Path(p) for p in sys.argv[3:]])
    else:
        raise SystemExit(__doc__)
