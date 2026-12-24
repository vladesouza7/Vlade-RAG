"""graph-lite-api: grafo de conhecimento sem numpy.

Responde os endpoints que a tela de grafo do DocMind chama:

    POST /v1/knowledge-bases/{kb}/graph/search
    POST /v1/knowledge-bases/{kb}/graph/reindex
    GET  /health

Dados em SQLite (FTS5 para busca lexical) + networkx para vizinhanca.
Nenhuma dependencia compilada.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
import unicodedata
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import networkx as nx

BASE = Path(__file__).resolve().parent
DB = BASE / "data" / "graph.db"
TEXTOS = BASE / "data" / "texts"
PORTA = int(os.environ.get("PORT", "8091"))


# ------------------------------------------------------------------ banco
def conectar() -> sqlite3.Connection:
    DB.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB, timeout=10)
    c.row_factory = sqlite3.Row
    return c


def criar_schema(c: sqlite3.Connection) -> None:
    c.executescript(
        """
        CREATE TABLE IF NOT EXISTS entities (
            kb TEXT NOT NULL, name TEXT NOT NULL, type TEXT, description TEXT,
            mentions INTEGER DEFAULT 1, PRIMARY KEY (kb, name));
        CREATE TABLE IF NOT EXISTS relations (
            kb TEXT NOT NULL, source TEXT NOT NULL, target TEXT NOT NULL,
            keywords TEXT, description TEXT, weight REAL DEFAULT 1.0,
            PRIMARY KEY (kb, source, target, keywords));
        CREATE VIRTUAL TABLE IF NOT EXISTS entity_fts
            USING fts5(kb UNINDEXED, name, description, tokenize='unicode61 remove_diacritics 2');
        CREATE TABLE IF NOT EXISTS meta (kb TEXT PRIMARY KEY, updated_at TEXT, fonte TEXT);
        """
    )
    c.commit()


# ------------------------------------------------------------- helpers
def sem_acento(t: str) -> str:
    return unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower()


def tokens(q: str) -> list[str]:
    return [t for t in re.findall(r"[\w]+", sem_acento(q)) if len(t) > 1]


def kbs_existentes(c: sqlite3.Connection) -> list[str]:
    return [r["kb"] for r in c.execute("SELECT DISTINCT kb FROM entities")]


def grafo_da_kb(c: sqlite3.Connection, kb: str) -> nx.MultiDiGraph:
    g = nx.MultiDiGraph()
    for r in c.execute("SELECT name, type, description FROM entities WHERE kb = ?", (kb,)):
        g.add_node(r["name"], tipo=r["type"], descricao=r["description"] or "")
    for r in c.execute(
        "SELECT source, target, keywords, description, weight FROM relations WHERE kb = ?", (kb,)
    ):
        if g.has_node(r["source"]) and g.has_node(r["target"]):
            g.add_edge(
                r["source"],
                r["target"],
                keywords=r["keywords"] or "",
                description=r["description"] or "",
                weight=r["weight"] or 1.0,
            )
    return g


def buscar_sementes(c: sqlite3.Connection, kb: str, consulta: str, limite: int) -> list[str]:
    toks = tokens(consulta)
    nomes: list[str] = []
    if toks:
        expr = " OR ".join(f"{t}*" for t in toks)
        try:
            for r in c.execute(
                "SELECT name FROM entity_fts WHERE kb = ? AND entity_fts MATCH ? LIMIT ?",
                (kb, expr, limite),
            ):
                nomes.append(r["name"])
        except sqlite3.OperationalError as exc:
            print(f"fts falhou ({exc}); usando LIKE", flush=True)
    if not nomes:
        alvo = f"%{consulta.strip()}%"
        for r in c.execute(
            "SELECT name FROM entities "
            "WHERE kb = ? AND (name LIKE ? OR description LIKE ?) LIMIT ?",
            (kb, alvo, alvo, limite),
        ):
            nomes.append(r["name"])
    return nomes


def resposta_busca(kb: str, consulta: str, modo: str, top_k: int) -> dict:
    with conectar() as c:
        criar_schema(c)
        if not kbs_existentes(c):
            return {"entities": [], "relations": [], "chunks": [], "trace_id": None}
        if not consulta.strip():
            # sem consulta: devolve o grafo inteiro (visao geral) limitado por top_k
            sementes = [
                r["name"]
                for r in c.execute(
                    "SELECT name FROM entities WHERE kb = ? ORDER BY mentions DESC LIMIT ?",
                    (kb, top_k),
                )
            ]
        else:
            sementes = buscar_sementes(c, kb, consulta, top_k)
        if not sementes:
            return {"entities": [], "relations": [], "chunks": [], "trace_id": None}

        g = grafo_da_kb(c, kb)
        escolhidos: set[str] = {n for n in sementes if g.has_node(n)}
        if modo != "naive":
            for _ in range(2):  # ate dois saltos, para trazer contexto do subgrafo
                fronteira = set(escolhidos)
                for n in fronteira:
                    escolhidos.update(g.successors(n))
                    escolhidos.update(g.predecessors(n))
                if len(escolhidos) >= max(top_k // 2, 12):
                    break
        escolhidos = set(list(escolhidos)[: max(top_k * 3, 60)])

        entidades = [
            {
                "name": n,
                "type": (g.nodes[n].get("tipo") or "conceito"),
                "description": g.nodes[n].get("descricao") or "",
            }
            for n in escolhidos
        ]
        relacoes = []
        vistos = set()
        for u, v, dados in g.edges(data=True):
            if u in escolhidos and v in escolhidos:
                chave = (u, v, dados.get("keywords", ""))
                if chave in vistos:
                    continue
                vistos.add(chave)
                relacoes.append(
                    {
                        "source": u,
                        "target": v,
                        "keywords": dados.get("keywords") or "",
                        "description": dados.get("description") or "",
                        "weight": float(dados.get("weight") or 1.0),
                    }
                )
        return {"entities": entidades, "relations": relacoes, "chunks": [], "trace_id": None}


# ------------------------------------------------------------- reindex
def reindexar(kb: str) -> dict:
    """Reextrai o grafo das textos guardados em data/texts/<kb>/*.md."""
    pasta = TEXTOS / kb
    arquivos = sorted(pasta.glob("*.md")) if pasta.is_dir() else []
    if not arquivos:
        return {"executed": False, "documents": 0, "jobs": [], "job_ids": []}
    import ingest

    total = ingest.reconstruir(kb, arquivos)
    return {"executed": True, "documents": total, "jobs": [], "job_ids": []}


# --------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    server_version = "graph-lite-api/1.0"

    def _json(self, code: int, dados: dict) -> None:
        corpo = json.dumps(dados, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def log_message(self, fmt: str, *args) -> None:  # log enxuto
        sys.stderr.write(f"{self.address_string()} - {fmt % args}\n")

    def do_GET(self) -> None:
        if self.path.startswith("/health"):
            with conectar() as c:
                criar_schema(c)
                kbs = kbs_existentes(c)
            self._json(200, {"status": "ok", "kbs": kbs})
        else:
            self._json(404, {"detail": "not found"})

    def do_POST(self) -> None:
        tam = int(self.headers.get("Content-Length") or 0)
        bruto = self.rfile.read(tam) if tam else b"{}"
        try:
            corpo = json.loads(bruto or b"{}")
        except json.JSONDecodeError:
            corpo = {}

        m = re.match(
            r"^/v1/knowledge-bases/([^/]+)/graph/(search|reindex)$", self.path.split("?")[0]
        )
        if not m:
            self._json(404, {"detail": "not found"})
            return
        kb, acao = m.group(1), m.group(2)

        if acao == "search":
            consulta = str(corpo.get("query") or corpo.get("q") or "")
            modo = str(corpo.get("mode") or "hybrid")
            top_k = int(corpo.get("top_k") or 40)
            self._json(200, resposta_busca(kb, consulta, modo, top_k))
            return

        confirm = self.path.split("confirm=")[-1] in ("true", "1") or bool(corpo.get("confirm"))
        if not confirm:
            self._json(200, {"executed": False, "documents": 0, "jobs": [], "job_ids": []})
            return
        try:
            self._json(200, reindexar(kb))
        except Exception as exc:
            self._json(500, {"detail": f"reindex falhou: {exc}"})


def main() -> int:
    with conectar() as c:
        criar_schema(c)
    servidor = ThreadingHTTPServer(("127.0.0.1", PORTA), Handler)
    print(f"graph-lite-api em http://127.0.0.1:{PORTA} (db={DB})", flush=True)
    servidor.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
