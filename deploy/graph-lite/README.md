# deploy/graph-lite — grafo de conhecimento sem numpy

Serviço leve que responde os endpoints de grafo do DocMind
(`/v1/knowledge-bases/{kb}/graph/search` e `/graph/reindex`) sem LightRAG,
usando **SQLite + FTS5** (busca lexical) e **networkx** (navegação) — tudo
Python puro, sem dependências compiladas com SSE4/AVX.

Motivação: em hosts cujo CPU não executa `numpy` (ex.: Pentium E5300, só
SSE/SSE2/SSSE3), o LightRAG morre com `Illegal instruction` (exit 132) ao
importar numpy. Este serviço cobre a mesma tela do DocMind com outro motor.

## Arquitetura

```
DocMind (api) ──► Caddy :8090 (host)
                     ├─ /v1/knowledge-bases/*/graph/*  ──► graph-lite-api :8091
                     └─ todo o resto                  ──► RAG API :8000
```

O DocMind aponta `VRAG_API_URL` para o proxy; a imagem do RAG não é alterada.
O DocMind desenha com o próprio `GraphView.tsx`.

## Instalação (Debian 13 + Podman rootless)

```sh
sudo apt-get install -y caddy
mkdir -p ~/graph-lite-api/data/texts
cp -r api/* ~/graph-lite-api/
cd ~/graph-lite-api && uv venv .venv && uv pip install networkx
```

Units e proxy:

```sh
mkdir -p ~/.config/systemd/user
cp units/graph-lite-api.service ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now graph-lite-api

sudo cp caddy/Caddyfile /etc/caddy/Caddyfile
sudo systemctl enable --now caddy
```

No DocMind (`compose.override.yaml`):

```yaml
services:
  api:
    environment:
      VRAG_API_URL: http://host.docker.internal:8090
```

## Alimentar o grafo

O RAG guarda o texto extraído de cada documento (`text.md`):

```sh
podman exec vlade-rag_api_1 find /data/objects -path '*/docs/*/text.md'
podman exec vlade-rag_api_1 cat <caminho>/text.md > ~/graph-lite-api/data/texts/<kb>/doc.md
```

Depois, extrair via LLM (OpenRouter; chave lida de `/srv/vlade-rag/.env`):

```sh
cd ~/graph-lite-api
.venv/bin/python ingest.py reconstruir <kb> data/texts/<kb>/*.md
# ou importar um graph.json já extraído:
.venv/bin/python ingest.py importar <kb> data/<kb>.json
```

## Ligar o grafo na pasta (obrigatório)

A tela do DocMind só habilita a busca quando `kb.config.graph.enabled = true`:

```sql
UPDATE knowledge_bases
SET config = config || '{"graph": {"enabled": true, "provider": "openrouter",
     "model": "openai/gpt-4o-mini", "mode": "hybrid", "top_k": 40}}'::jsonb
WHERE slug = '<kb>';
```

Use `sql/enable-graph.sql` como modelo.

## Endpoints

| Rota | Comportamento |
|---|---|
| `POST /v1/knowledge-bases/{kb}/graph/search` | FTS5 sobre entidades + vizinhança de até 2 saltos via networkx; sem consulta devolve a visão geral |
| `POST /v1/knowledge-bases/{kb}/graph/reindex?confirm=true` | reextrai dos textos em `data/texts/<kb>/` |
| `GET /health` | status + pastas indexadas |

## Limites

- Busca **lexical**, não semântica: sinônimos não são encontrados.
- Extração custa tokens do OpenRouter (uma chamada por trecho de ~3,5 mil chars).
- O grafo é gerado por pasta (`ingest.py`) e pode ser regerado pelo botão de
  remontagem do DocMind.

## Rollback

Apontar `VRAG_API_URL` de volta para `http://vlade-rag_api_1:8000` e reiniciar
o DocMind. Caddy e graph-lite-api podem ficar parados sem afetar o resto.
