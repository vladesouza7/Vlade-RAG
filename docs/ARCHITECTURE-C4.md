---
hide:
  - toc
---

# Vlade-RAG — Arquitetura no modelo C4

> Versão 1.0 — 2026-12-18
> Fonte: [`VLADE-RAG.md`](../VLADE-RAG.md). Detalhes: [`ARCHITECTURE.md`](ARCHITECTURE.md). Requisitos: [`PROJECT_SPEC.md`](PROJECT_SPEC.md).

Este documento mostra a arquitetura do Vlade-RAG no [modelo C4](https://c4model.com/). O modelo C4 tem quatro níveis de zoom:

| Nível | Pergunta | Seção |
|---|---|---|
| 1. Contexto | Quem usa o sistema e com quais sistemas ele fala? | [Seção 1](#1-contexto-do-sistema) |
| 2. Contêineres | Quais processos e quais bancos formam o sistema? | [Seção 2](#2-conteineres) |
| 3. Componentes | Quais partes formam o núcleo `vlade_rag`? | [Seção 3](#3-componentes-do-nucleo) |
| 4. Código | Quais classes e quais contratos o código tem? | [`ARCHITECTURE.md`](ARCHITECTURE.md), seções 4 a 6 |

A [seção 4](#4-fluxo-enviar-um-documento) mostra um fluxo dinâmico: o envio de um documento.

Os diagramas usam fluxogramas e um diagrama de sequência do [Mermaid](https://mermaid.js.org/), com a notação do modelo C4: cada elemento mostra o nome, o tipo entre colchetes e a responsabilidade. A sintaxe C4 própria do Mermaid ainda é experimental e sobrepõe os textos, por isso este documento não usa essa sintaxe. O site de documentação e o GitHub desenham os diagramas. Cada diagrama tem uma tabela com o mesmo conteúdo, para leitura sem o desenho.

| Cor | Elemento |
|---|---|
| Azul-escuro | Pessoa |
| Azul | O sistema Vlade-RAG |
| Azul-médio | Contêiner |
| Azul-claro | Componente |
| Cinza | Sistema externo |
| Borda tracejada | Limite do sistema ou do contêiner |

Um "contêiner" no modelo C4 é uma unidade que roda ou que guarda dados, por exemplo um processo ou um banco. Ele não é obrigatoriamente um contêiner Docker.

---

## 1. Contexto do sistema

O Vlade-RAG recebe documentos, indexa o conteúdo e responde perguntas com citações. As pessoas e os sistemas abaixo usam o Vlade-RAG ou recebem chamadas dele.

```mermaid
%%{init: {"themeCSS": ".person .nodeLabel, .system .nodeLabel, .container .nodeLabel, .external .nodeLabel { color: #ffffff !important; } .component .nodeLabel { color: #000000 !important; }"}}%%
flowchart LR
  usuario("<b>Usuário final</b><br/><small>[Pessoa]</small><br/>Faz perguntas e lê<br/>respostas com citações")
  admin("<b>Administrador de tenant</b><br/><small>[Pessoa]</small><br/>Cria pastas, envia<br/>documentos e gerencia chaves")
  dev("<b>Desenvolvedor integrador</b><br/><small>[Pessoa]</small><br/>Usa o Vlade-RAG numa<br/>aplicação própria")
  agente("<b>Agente de IA</b><br/><small>[Pessoa]</small><br/>Cliente MCP, por exemplo<br/>Claude Code")
  operador("<b>Operador</b><br/><small>[Pessoa]</small><br/>Implanta, monitora<br/>e mantém o sistema")

  app["<b>Aplicação cliente</b><br/><small>[Sistema externo]</small><br/>Aplicação do integrador"]
  kestra["<b>Kestra</b><br/><small>[Sistema externo]</small><br/>Lote, sincronização,<br/>reindexação e avaliação"]

  vrag["<b>Vlade-RAG</b><br/><small>[Sistema]</small><br/>RAG modular e multi-tenant: ingestão,<br/>busca híbrida, respostas com citações,<br/>wiki e grafo de conhecimento"]

  provedores["<b>Provedores de modelos</b><br/><small>[Sistema externo]</small><br/>OpenRouter, OpenAI, Gemini,<br/>Ollama e APIs compatíveis"]
  fontes["<b>Fontes de documentos</b><br/><small>[Sistema externo]</small><br/>Web, Google Drive<br/>e bancos SQL"]
  obs["<b>Observabilidade</b><br/><small>[Sistema externo]</small><br/>Arize Phoenix<br/>e pilha LGTM"]

  usuario -->|"Pergunta pelo DocMind<br/>[HTTPS]"| vrag
  usuario -.->|Usa| app
  admin -->|"Gerencia bases e documentos<br/>[DocMind, API, CLI]"| vrag
  dev -.->|Desenvolve| app
  app -->|"Chama<br/>[API REST]"| vrag
  agente -->|"Consulta e escreve<br/>[MCP]"| vrag
  operador -->|"Administra<br/>[CLI]"| vrag
  operador -.->|Monitora| obs
  kestra -->|"Dispara processos<br/>[API REST]"| vrag
  vrag -->|"Embeddings, geração, reranking<br/>e extração do grafo [HTTPS]"| provedores
  vrag -->|"Lê documentos<br/>[HTTPS, SQL]"| fontes
  vrag -->|"Traces, métricas e logs<br/>[OTLP]"| obs

  class usuario,admin,dev,agente,operador person
  class vrag system
  class app,kestra,provedores,fontes,obs external
  classDef person fill:#08427b,stroke:#052e56,color:#ffffff
  classDef system fill:#1168bd,stroke:#0b4884,color:#ffffff
  classDef container fill:#438dd5,stroke:#2e6295,color:#ffffff
  classDef component fill:#85bbf0,stroke:#5d82a8,color:#000000
  classDef external fill:#999999,stroke:#6b6b6b,color:#ffffff
```

| De | Para | Relação | Meio |
|---|---|---|---|
| Usuário final | Vlade-RAG | Faz perguntas e lê respostas | DocMind (HTTPS) |
| Usuário final | Aplicação cliente | Usa a aplicação do integrador | — |
| Administrador de tenant | Vlade-RAG | Cria pastas, envia documentos, gerencia chaves | DocMind, API REST, CLI |
| Aplicação cliente | Vlade-RAG | Chama os casos de uso | API REST |
| Agente de IA | Vlade-RAG | Consulta as bases e, com permissão, escreve | MCP |
| Operador | Vlade-RAG | Administra tenants, chaves, migrações e manutenção | CLI |
| Kestra | Vlade-RAG | Dispara ingestão em lote, sincronização, reindexação e avaliação | API REST |
| Vlade-RAG | Provedores de modelos | Pede embeddings, respostas, reranking e extração do grafo | HTTPS |
| Vlade-RAG | Fontes de documentos | Lê documentos para a ingestão | HTTPS, SQL |
| Vlade-RAG | Observabilidade | Envia traces, métricas e logs | OTLP |

O Kestra, os provedores e a pilha de observabilidade ficam fora do Vlade-RAG. O núcleo funciona sem o Kestra e sem a pilha de observabilidade (`VLADE-RAG.md`, seção 3).

---

## 2. Contêineres

O Vlade-RAG tem cinco processos e quatro lugares de dados. A API, o worker, o servidor MCP e a CLI usam o mesmo pacote Python (`vlade_rag`). O DocMind é um cliente da API REST e não importa o pacote.

```mermaid
%%{init: {"themeCSS": ".person .nodeLabel, .system .nodeLabel, .container .nodeLabel, .external .nodeLabel { color: #ffffff !important; } .component .nodeLabel { color: #000000 !important; }"}}%%
flowchart LR
  subgraph quem[" "]
    direction TB
    admin("<b>Administrador ou usuário</b><br/><small>[Pessoa]</small><br/>Usa o navegador")
    app["<b>Aplicação cliente</b><br/><small>[Sistema externo]</small><br/>Integração própria"]
    kestra["<b>Kestra</b><br/><small>[Sistema externo]</small><br/>Processos agendados"]
    agente("<b>Agente de IA</b><br/><small>[Pessoa]</small><br/>Cliente MCP")
    operador("<b>Operador</b><br/><small>[Pessoa]</small><br/>Usa o terminal")
  end

  subgraph vrag["Vlade-RAG [Sistema]"]
    docmind["<b>DocMind</b><br/><small>[Contêiner]</small><br/>FastAPI, Jinja2, htmx<br/>Interface web"]
    api["<b>API REST</b><br/><small>[Contêiner]</small><br/>Python, FastAPI<br/>Chama os casos de uso"]
    mcp["<b>Servidor MCP</b><br/><small>[Contêiner]</small><br/>Python, SDK mcp<br/>Ferramentas para agentes"]
    cli["<b>CLI vlade-rag</b><br/><small>[Contêiner]</small><br/>Python<br/>Tenants, chaves e migrações"]
    worker["<b>Worker</b><br/><small>[Contêiner]</small><br/>Python<br/>Fila: ingestão, grafo<br/>e reindexação"]
    pg[("<b>PostgreSQL 17</b><br/><small>[Banco]</small><br/>pgvector, RLS<br/>Dados, vetores, jobs<br/>e base vlade_graph")]
    valkey[("<b>Valkey</b><br/><small>[Banco]</small><br/>Cache e limite<br/>de requisições")]
    objetos[("<b>Armazenamento<br/>de objetos</b><br/><small>[Banco]</small><br/>Arquivos ou RustFS (S3)<br/>Originais e texto")]
    wiki[("<b>Páginas da wiki</b><br/><small>[Banco]</small><br/>Arquivos Markdown OKF<br/>da LLM-Wiki")]
  end

  provedores["<b>Provedores de modelos</b><br/><small>[Sistema externo]</small><br/>LLM, embeddings<br/>e reranking"]

  admin -->|"HTTPS"| docmind
  app -->|"HTTP, JSON"| api
  kestra -->|"HTTP, JSON"| api
  agente -->|"stdio ou HTTP"| mcp
  operador -->|Comandos| cli
  docmind -->|"Chave da sessão<br/>HTTP, JSON, SSE"| api
  api -->|SQL| pg
  api -->|RESP| valkey
  api --> objetos
  api --> wiki
  worker -->|"Jobs e chunks, SQL"| pg
  worker --> objetos
  mcp -->|SQL| pg
  cli -->|SQL| pg
  api -->|HTTPS| provedores
  worker -->|HTTPS| provedores
  mcp -->|HTTPS| provedores

  class admin,agente,operador person
  class docmind,api,mcp,cli,worker,pg,valkey,objetos,wiki container
  class app,kestra,provedores external
  style quem fill:none,stroke:none
  style vrag fill:none,stroke:#0b4884,stroke-width:2px,stroke-dasharray:6 4
  classDef person fill:#08427b,stroke:#052e56,color:#ffffff
  classDef container fill:#438dd5,stroke:#2e6295,color:#ffffff
  classDef external fill:#999999,stroke:#6b6b6b,color:#ffffff
```

| Contêiner | Tecnologia | Responsabilidade | Perfil do Compose |
|---|---|---|---|
| DocMind | Python, FastAPI, Jinja2, htmx, Alpine.js, Tailwind CSS | Interface web. Guarda a chave do usuário num cookie cifrado e chama a API REST (ADR-0038) | `docmind` |
| API REST | Python, FastAPI | Autentica a chave, aplica o limite de requisições e chama os casos de uso. No perfil `dev`, roda também o worker no mesmo processo | `dev` |
| Servidor MCP | Python, SDK `mcp` | Expõe as ferramentas `vlade_*`, os resources `vlade://` e os prompts. Chama só os casos de uso | `staging`, `prod` |
| CLI `vlade-rag` | Python | Cria tenants e chaves, roda as migrações e a manutenção. Fala com o banco pelos casos de uso | Comando no contêiner da API |
| Worker | Python (`vlade-rag worker`) | Pega jobs da tabela `ingestion_jobs` com `FOR UPDATE SKIP LOCKED`: ingestão, grafo e reindexação | `staging`, `prod` |
| PostgreSQL 17 | pgvector, Row-Level Security | Guarda os dados de todos os tenants. A base `vlade_graph` guarda o grafo do LightRAG | `dev` |
| Valkey | Compatível com Redis | Cache dos vetores das perguntas e dos resultados de busca, cache semântico opcional e limite de requisições (`ARCHITECTURE.md`, seção 11.6) | `dev` |
| Armazenamento de objetos | Sistema de arquivos ou RustFS (S3) | Arquivo original e texto extraído de cada versão de documento | `dev` (arquivos), `s3` (RustFS) |
| Páginas da wiki | Arquivos Markdown com frontmatter OKF | Páginas da LLM-Wiki de cada base (ADR-0033) | `dev` |

Notas:

- O contêiner `migrate` do Compose roda `vlade-rag db upgrade` e termina. A API só inicia depois dele.
- O adapter Qdrant (perfil `qdrant`) troca o pgvector como índice vetorial. O pgvector é o padrão.
- Cada consulta ao PostgreSQL roda com o `tenant_id` da chave. A Row-Level Security bloqueia o acesso a dados de outro tenant (`ARCHITECTURE.md`, seção 7.4).

---

## 3. Componentes do núcleo

O pacote `vlade_rag` segue a Clean Architecture. A dependência aponta sempre para dentro: interfaces → orquestração → casos de uso → domínio. O diagrama mostra os componentes no processo da API. O worker, o servidor MCP e a CLI usam os mesmos casos de uso e os mesmos adapters.

```mermaid
%%{init: {"themeCSS": ".person .nodeLabel, .system .nodeLabel, .container .nodeLabel, .external .nodeLabel { color: #ffffff !important; } .component .nodeLabel { color: #000000 !important; }"}}%%
flowchart TB
  docmind["<b>DocMind</b><br/><small>[Contêiner]</small><br/>Cliente web"]

  subgraph api["API REST [Contêiner]"]
    rotas["<b>Rotas /v1</b><br/><small>[Componente: vlade_rag.api]</small><br/>Autenticação, limite,<br/>schemas e erros"]
    orq["<b>Orquestração da consulta</b><br/><small>[Componente: vlade_rag.orchestration]</small><br/>Pipeline linear (padrão)<br/>ou grafo LangGraph"]
    casos["<b>Casos de uso</b><br/><small>[Componente: vlade_rag.core.application]</small><br/>SubmitIngestion, Query, Search,<br/>DeleteDocument, DeleteKnowledgeBase, Reindex"]
    registro["<b>Ponto de composição</b><br/><small>[Componente: vlade_rag.core.registry]</small><br/>Cria os adapters pela<br/>configuração e pelos plugins"]
    dominio["<b>Domínio e ports</b><br/><small>[Componente: vlade_rag.core]</small><br/>Entidades, erros e<br/>contratos (Protocol)"]
    ingestao["<b>Ingestão</b><br/><small>[Componente: ingestion, embeddings]</small><br/>Parsers, normalização,<br/>chunks e embeddings"]
    recuperacao["<b>Recuperação</b><br/><small>[Componente: retrieval, reranking]</small><br/>Retrievers vetorial, lexical<br/>e de grafo, RRF e reranking"]
    geracao["<b>Geração</b><br/><small>[Componente: vlade_rag.generation]</small><br/>Contexto, prompt,<br/>citações e validação"]
    conhecimento["<b>Adapters de conhecimento</b><br/><small>[Componente: vlade_rag.knowledge]</small><br/>PostgreSQL, pgvector, Valkey,<br/>LightRAG e wiki"]
    rust["<b>Motor Rust</b><br/><small>[Componente: vlade_rag_core, PyO3]</small><br/>Normalização, chunks,<br/>hash e fusão RRF"]
  end

  pg[("<b>PostgreSQL</b><br/><small>[Contêiner]</small><br/>Dados e vetores")]
  valkey[("<b>Valkey</b><br/><small>[Contêiner]</small><br/>Cache e limite")]
  provedores["<b>Provedores de modelos</b><br/><small>[Sistema externo]</small><br/>LLM, embeddings e reranking"]

  docmind -->|"Chama [HTTP, JSON, SSE]"| rotas
  rotas -->|Pergunta| orq
  rotas -->|Outras operações| casos
  orq -->|Chama| casos
  registro -->|Injeta os adapters| casos
  casos -->|Usa os ports| dominio
  casos -->|Pelos ports| ingestao
  casos -->|Pelos ports| recuperacao
  casos -->|Pelos ports| geracao
  casos -->|Pelos ports| conhecimento
  ingestao -->|Normalização e chunks| rust
  recuperacao -->|Fusão RRF| rust
  conhecimento -->|SQL| pg
  conhecimento -->|RESP| valkey
  ingestao -->|"Embeddings [HTTPS]"| provedores
  recuperacao -->|"Reranking [HTTPS]"| provedores
  geracao -->|"Geração [HTTPS]"| provedores

  class rotas,orq,casos,registro,dominio,ingestao,recuperacao,geracao,conhecimento,rust component
  class docmind,pg,valkey container
  class provedores external
  style api fill:none,stroke:#2e6295,stroke-width:2px,stroke-dasharray:6 4
  classDef person fill:#08427b,stroke:#052e56,color:#ffffff
  classDef system fill:#1168bd,stroke:#0b4884,color:#ffffff
  classDef container fill:#438dd5,stroke:#2e6295,color:#ffffff
  classDef component fill:#85bbf0,stroke:#5d82a8,color:#000000
  classDef external fill:#999999,stroke:#6b6b6b,color:#ffffff
```

| Componente | Módulo | Responsabilidade |
|---|---|---|
| Rotas `/v1` | `vlade_rag.api` | Autenticam a chave, aplicam o limite de requisições, validam os schemas e traduzem os erros de domínio para HTTP |
| Orquestração da consulta | `vlade_rag.orchestration` | Conduz uma pergunta. O pipeline linear é o padrão. A configuração liga o grafo LangGraph. Os dois usam os mesmos casos de uso |
| Casos de uso | `vlade_rag.core.application` | Uma classe por operação. Recebem os adapters prontos. Não criam adapters |
| Domínio e ports | `vlade_rag.core.domain`, `vlade_rag.core.ports` | Entidades, objetos de valor, erros de domínio e contratos. Não importam outra camada |
| Ponto de composição | `vlade_rag.core.registry` | Cria cada adapter a partir do nome na configuração. Um plugin externo registra um adapter pelo grupo de entry points `vlade_rag.plugins` |
| Ingestão | `vlade_rag.ingestion`, `vlade_rag.embeddings` | Extrai o texto, normaliza, divide em chunks e gera os embeddings |
| Recuperação | `vlade_rag.retrieval`, `vlade_rag.reranking` | Roda os retrievers, faz a fusão RRF e o reranking |
| Geração | `vlade_rag.generation` | Monta o contexto, chama o LLM, gera a resposta com citações e valida a resposta |
| Adapters de conhecimento | `vlade_rag.knowledge` | Implementam os ports de dados: PostgreSQL, pgvector, Valkey, LightRAG e a wiki |
| Motor Rust | `vlade_rag_core` (PyO3) | Funções de CPU: normalização, chunks, hash e fusão RRF. Recebe dados do Python e devolve dados ao Python. Tem uma implementação de reserva em Python |

As regras de dependência estão no `VLADE-RAG.md`, seção 5. Os ports estão no `ARCHITECTURE.md`, seção 5. Os casos de uso estão no `ARCHITECTURE.md`, seção 6.

---

## 4. Fluxo: enviar um documento

Este diagrama dinâmico mostra o envio de um documento pelo DocMind até a publicação dos chunks. O modelo C4 aceita um diagrama de sequência como diagrama dinâmico. No perfil `dev`, o worker roda no processo da API.

```mermaid
sequenceDiagram
  autonumber
  actor admin as Administrador de tenant
  participant docmind as DocMind
  participant api as API REST
  participant objetos as Armazenamento de objetos
  participant pg as PostgreSQL
  participant worker as Worker
  participant provedores as Provedores de modelos

  admin->>docmind: Envia o arquivo na tela Documentos
  docmind->>api: POST /v1/knowledge-bases/{kb}/documents
  api->>objetos: Grava o original
  api->>pg: Cria o documento, a versão e o job (pending)
  api-->>docmind: 202 com o id do job
  worker->>pg: Pega o job (FOR UPDATE SKIP LOCKED)
  worker->>objetos: Lê o original e grava o texto extraído
  worker->>provedores: Gera os embeddings em lotes
  worker->>pg: Grava chunks e vetores e publica a versão
  loop A cada 2 segundos
    docmind->>api: GET /v1/jobs/{id}
    api-->>docmind: Situação do job
  end
  docmind-->>admin: Mostra "Pronto" ou o motivo da falha
```

| Passo | De | Para | Ação |
|---|---|---|---|
| 1 | Administrador | DocMind | Envia o arquivo na tela Documentos |
| 2 | DocMind | API REST | `POST /v1/knowledge-bases/{kb}/documents` com a chave da sessão |
| 3 | API REST | Armazenamento de objetos | O caso de uso `SubmitIngestion` valida o arquivo e grava o original. Um arquivo igual à versão publicada termina aqui |
| 4 | API REST | PostgreSQL | Cria o documento, a versão e o job de ingestão com `status = pending` |
| 5 | API REST | DocMind | Responde 202 com o id do job |
| 6 | Worker | PostgreSQL | Pega o job com `FOR UPDATE SKIP LOCKED` |
| 7 | Worker | Armazenamento de objetos | Extrai e normaliza o texto, divide em chunks e grava o `text.md` |
| 8 | Worker | Provedores de modelos | Gera os embeddings em lotes. Uma falha do provedor gera uma nova tentativa com backoff |
| 9 | Worker | PostgreSQL | Grava os chunks e os vetores, confere as contagens e publica a versão numa transação única |
| 10 a 12 | DocMind | API REST | Consulta o job a cada 2 segundos. No fim, mostra "Pronto" ou o motivo da falha ao administrador |

Se a base tem o grafo ligado, o worker cria depois o job `graph_index`. Esse job manda os chunks ao modelo de extração e grava as entidades e as relações na base `vlade_graph` (`ARCHITECTURE.md`, seção 11.7). As etapas da ingestão estão no `ARCHITECTURE.md`, seção 10.2.

---

## 5. Como manter os diagramas

- Atualize este documento quando um contêiner, um componente ou uma relação muda. Atualize o diagrama e a tabela juntos.
- Mantenha os nomes iguais aos do `ARCHITECTURE.md` e do `deploy/compose/docker-compose.yml`.
- Para ver um diagrama antes do commit, rode `uv run mkdocs serve` e abra a página, ou cole o bloco no [Mermaid Live Editor](https://mermaid.live/).
