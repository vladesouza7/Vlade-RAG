# Vlade-RAG

Framework open source de Retrieval-Augmented Generation (RAG), modular e extensível, com licença MIT.

O Vlade-RAG não é um chatbot. O Vlade-RAG entrega um núcleo reutilizável para ingestão, indexação, recuperação, geração e avaliação. Uma aplicação usa esse núcleo e troca provedores por configuração: LLM, embeddings, reranker, banco vetorial, estratégia de chunking e fontes de documentos.

> **Situação:** as fases 0 e 4 estão concluídas, e as fases 1, 2, 3, 5 e 6 estão em andamento (ainda sem release `1.0.0`). O framework ingere documentos, busca com recuperação híbrida (vetorial, lexical, fuzzy, bm25 e grafo), reranking, wiki OKF e grafo de conhecimento opcionais, e responde com citações. O acesso é pela biblioteca Python, pela API REST, pelo servidor MCP, pela CLI e pela interface web DocMind. Veja o [roadmap](docs/ROADMAP.md).

## Para quem

- Assistentes de atendimento e de vendas.
- Consulta a documentos de empresas.
- Assistentes jurídicos e administrativos.
- Bases de conhecimento corporativas.
- Agentes de IA que precisam de documentos internos, por MCP.
- Sistemas multi-tenant, com uma base isolada por empresa.

## Arquitetura em resumo

```text
Interfaces       API REST · Servidor MCP · CLI · Worker · DocMind (interface web)
Orquestração     Pipeline linear (padrão) · LangGraph · Kestra (operação)
Aplicação        Casos de uso
Domínio          Entidades e ports
Adapters         PostgreSQL/pgvector · Qdrant · LightRAG · Ollama · OpenAI · Gemini · OpenRouter · S3 · Valkey
Motor Rust       Normalização, chunking, tokens, hash, fusão RRF
```

O núcleo funciona como biblioteca Python, sem servidor. Os detalhes estão em [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Começar a desenvolver

Requisitos:

- [uv](https://docs.astral.sh/uv/) 0.8 ou mais recente.
- Docker com Compose 2.20 ou mais recente.
- Rust estável. Opcional: só para compilar o motor nativo fora do Docker.

Instale o ambiente Python e rode os testes:

```bash
uv sync --package vlade-rag --extra api --extra cli --extra postgres --extra ollama --extra openai
uv run pytest
```

Para rodar também os testes com PostgreSQL, informe um banco de teste com um usuário superusuário:

```bash
export VLADE_TEST_DATABASE_URL=postgresql://usuario:senha@127.0.0.1:5432/postgres
uv run pytest
```

## Usar com Docker Compose

O caminho recomendado usa provedores remotos de modelos (OpenRouter, OpenCode, OpenAI ou outra API compatível com a OpenAI). Assim a máquina local roda só a API, o PostgreSQL e o Valkey, com menos de 3 GB de memória.

1. Copie `.env.example` para `.env`. Preencha `POSTGRES_PASSWORD`, `VLADE_APP_DB_PASSWORD` e `VLADE_API_KEY_PEPPER`.
2. Preencha a chave do provedor, por exemplo `OPENROUTER_API_KEY`. Em `VLADE_DEFAULT_KB_CONFIG`, troque `provedor/modelo` por um modelo de geração do provedor.
3. Suba a pilha:

   ```bash
   docker compose --profile dev up -d --build
   ```

4. Crie um tenant e uma chave de API:

   ```bash
   docker compose exec api vlade-rag tenant create minha-empresa
   docker compose exec api vlade-rag key create --tenant minha-empresa --roles admin
   ```

5. Crie uma base, envie um documento e faça uma pergunta pela API:

   ```bash
   export KEY=vrag_...
   curl -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
     -d '{"slug": "docs", "name": "Documentos"}' http://127.0.0.1:8000/v1/knowledge-bases
   curl -H "Authorization: Bearer $KEY" -F "file=@manual.md" \
     http://127.0.0.1:8000/v1/knowledge-bases/docs/documents
   curl -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
     -d '{"question": "Qual é o prazo de entrega?"}' \
     http://127.0.0.1:8000/v1/knowledge-bases/docs/query
   ```

A base usa a configuração de `VLADE_DEFAULT_KB_CONFIG`. Para mudar só uma parte numa base, envie o campo `config` com os campos que mudam, por exemplo `{"generation": {"model": "outro/modelo"}}`. Os arquivos em [`deploy/examples/`](deploy/examples/) têm exemplos completos.

A imagem padrão lê texto, Markdown, HTML, PDF e DOCX. Para PDF e DOCX, ela usa os parsers leves do extra `lite-parsers`, sem modelos de layout (ADR-0034). Um PDF sem camada de texto recebe `invalid_argument`. Para OCR e para preservar tabelas e colunas, instale o extra `docling`.

A documentação interativa da API fica em `http://127.0.0.1:8000/docs` fora do ambiente `prod`. Se a porta 8000 já estiver em uso, mude `VLADE_API_HOST_PORT` no `.env`.

### Interface web (DocMind)

O DocMind é a interface web da API: pastas, documentos, perguntas, busca de trechos, wiki e grafo. Defina `DOCMIND_SECRET_KEY` no `.env` e suba o perfil `docmind`:

```bash
docker compose --profile dev --profile docmind up -d --build
```

O DocMind responde em `http://127.0.0.1:8088`. Veja o [README do DocMind](frontend/README.md).

### Modelos locais com Ollama (opcional)

O Ollama roda os modelos na própria máquina e precisa de muita memória e CPU. Para usar, suba o perfil `ollama`, defina `OLLAMA_BASE_URL=http://ollama:11434` e baixe os modelos:

```bash
docker compose --profile dev --profile ollama up -d
docker compose exec ollama ollama pull bge-m3
```

### Observabilidade (perfil `prod`)

O perfil `prod` sobe Alloy, Prometheus, Loki, Tempo e Grafana, além dos exporters de infraestrutura. A aplicação envia traces e métricas ao Alloy por OTLP quando `VLADE_OTEL__ENABLED=true`.

1. Defina `GRAFANA_ADMIN_PASSWORD` no `.env`.
2. Ligue a telemetria com `VLADE_OTEL__ENABLED=true` e `VLADE_OTEL__ENDPOINT=http://alloy:4318`.
3. Suba a pilha:

   ```bash
   docker compose --profile prod up -d
   ```

O Grafana fica em `http://127.0.0.1:3000`. A configuração, a retenção e as portas estão em [`deploy/observability/README.md`](deploy/observability/README.md). No perfil `staging`, só o Alloy sobe entre os serviços de observabilidade e envia aos backends externos.

### Índice vetorial alternativo (Qdrant)

O pgvector é o índice padrão. O Qdrant entra como alternativa no extra `qdrant`, sem mudar o padrão (ADR-0004):

```bash
uv sync --extra qdrant
docker compose --profile qdrant up -d
VLADE_VECTOR_INDEX__BACKEND=qdrant vlade-rag api serve
```

A suíte de contrato cobre os dois índices, e `tests/integration/test_qdrant_equivalence.py` compara o Recall@10 deles no mesmo espaço. O relatório está em `evals/reports/fase5-qdrant/README.md`.

### Conectores de origem

Os conectores de sites, Google Drive e bancos SQL implementam `DocumentSource` (ADR-0029). Eles ficam desligados por padrão. Configure `VLADE_SOURCES__WEB__SEEDS`, `VLADE_SOURCES__GOOGLE_DRIVE__ACCESS_TOKEN` ou `VLADE_SOURCES__SQL__URL` com `VLADE_SOURCES__SQL__QUERY` para ligar cada um. Depois, informe em `VLADE_SOURCES__<CONECTOR>__TENANTS` os ids dos tenants que podem sincronizar o conector, ou `*` para todos (ADR-0040). O caso de uso `SyncSource` envia os itens de um conector para a ingestão, sem duplicar documentos. O conector SQL precisa do extra `sql`.

### OIDC/OAuth 2.1

Chaves de API são a credencial padrão. O serviço também aceita tokens OIDC na API e no MCP quando `VLADE_AUTH__OIDC__ENABLED=true` (ADR-0031). O emissor publica um JWKS, e os claims `tenant` e `roles` definem o tenant e os papéis. O extra `oidc` traz o verificador. O transporte stdio do MCP continua usando `VLADE_API_KEY`.

### Grafo de conhecimento (LightRAG)

O grafo ajuda em perguntas que comparam autores, conceitos ou eventos espalhados por muitos documentos (ADR-0032). Ele é opcional:

1. No `.env`, defina `VLADE_GRAPH_DB_PASSWORD` antes do primeiro `up`, e `VLADE_GRAPH__DATABASE_URL` com a mesma senha.
2. Na base, ligue o grafo e escolha o modelo de extração:

   ```json
   {"graph": {"enabled": true, "provider": "openrouter", "model": "provedor/modelo"},
    "retrieval": {"retrievers": ["dense", "lexical", "graph"]}}
   ```

3. Explore o grafo com `POST /v1/knowledge-bases/{kb}/graph/search` ou com a ferramenta MCP `vlade_search_graph`.

A extração chama o LLM em cada trecho, então o custo é alto. O projeto LightRAG recomenda um modelo grande, sem modo "thinking". Para ligar o grafo numa base que já tem documentos, chame `POST /v1/knowledge-bases/{kb}/graph/reindex?confirm=true`. A resposta tem os ids dos jobs (`job_ids`). Acompanhe cada job com `GET /v1/jobs/{id}`.

### Wiki com OKF v0.2

A wiki guarda o trabalho de síntese em páginas Markdown. Cada nova fonte pode atualizar as páginas existentes, as referências cruzadas e o registro de contradições (ADR-0033). O formato é o OKF v0.2: `type`, `sources`, `generated`, `verified`, `status` e `stale_after` no frontmatter, com `index.md` e `log.md` reservados.

A wiki é opcional. Para usar:

1. Instale o extra `okf`, que traz o PyYAML para ler o frontmatter.
2. Defina `VLADE_WIKI__ENABLED=true` e, se quiser, `VLADE_WIKI__ROOT`. As páginas ficam em `<root>/<tenant>/<base>`.
3. Leia e grave páginas com `GET` e `POST /v1/knowledge-bases/{kb}/wiki/pages`. A ferramenta MCP `vlade_wiki_read` faz a mesma leitura.
4. Crie uma página a partir dos documentos da base com `POST /v1/knowledge-bases/{kb}/wiki/synthesize` ou com a ferramenta MCP `vlade_wiki_synthesize`. A página sai com citações ligadas aos chunks de origem.
5. Use `POST /v1/knowledge-bases/{kb}/wiki/lint` para achar links quebrados, páginas órfãs e páginas vencidas.

O analisador de Markdown guarda o frontmatter OKF nos metadados do documento. O campo `verified` do OKF permite registrar revisão humana, mas o servidor não exige essa revisão antes de publicar.

## Estrutura do repositório

| Pasta | Conteúdo |
|---|---|
| `packages/python/` | Pacote `vlade-rag` |
| `packages/rust/vlade_rag_core/` | Motor nativo `vlade-rag-core` |
| `frontend/` | Interface web DocMind (FastAPI, htmx, Alpine.js, Tailwind CSS) |
| `tests/` | Testes de unidade, contrato, integração e ponta a ponta |
| `deploy/` | Compose, Dockerfiles, PostgreSQL |
| `docs/` | Especificação, arquitetura, MCP, roadmap, ADRs e guias de operação |
| `evals/` | Datasets de avaliação |

## Documentação

| Documento | Conteúdo |
|---|---|
| [`VLADE-RAG.md`](VLADE-RAG.md) | Especificação mestre |
| [`docs/PROJECT_SPEC.md`](docs/PROJECT_SPEC.md) | Requisitos |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | Arquitetura |
| [`docs/ARCHITECTURE-C4.md`](docs/ARCHITECTURE-C4.md) | Arquitetura no modelo C4 |
| [`docs/GUIA-INICIANTE.md`](docs/GUIA-INICIANTE.md) | Guia para iniciantes, com um exemplo de uso |
| [`docs/MCP_SPEC.md`](docs/MCP_SPEC.md) | Contrato do servidor MCP |
| [`docs/ROADMAP.md`](docs/ROADMAP.md) | Fases e situação |
| [`docs/adr/`](docs/adr/README.md) | Decisões de arquitetura |
| [`docs/operacao/`](docs/operacao/README.md) | Guias de implantação e operação |
| [`docs/index.md`](docs/index.md) | Página inicial do site de documentação |

O site usa MkDocs com o tema Material. Para compilar e conferir os links localmente:

```bash
uv sync --extra docs
uv run mkdocs build --strict
```

A CI compila o site no job `Docs site (MkDocs)` e guarda o conteúdo de `site/` como artefato. Para publicar no GitHub Pages, use `uv run mkdocs gh-deploy` com o remote configurado.

## Contribuir

Leia o [`CONTRIBUTING.md`](CONTRIBUTING.md) e o [código de conduta](CODE_OF_CONDUCT.md). Para relatar uma vulnerabilidade, siga o [`SECURITY.md`](SECURITY.md).

## Licença

MIT. Veja o arquivo [`LICENSE`](LICENSE). As dependências do núcleo seguem a política de licenças do [ADR-0001](docs/adr/0001-licenca-mit.md).
