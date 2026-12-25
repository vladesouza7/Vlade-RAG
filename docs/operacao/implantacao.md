# Guia de implantação

Este guia descreve como implantar o Vlade-RAG com Docker Compose ou com Podman. Ele cobre a instalação inicial, a verificação, a operação diária e a atualização.

## Pré-requisitos

- Docker Engine 24 ou mais recente, com o plugin Compose. Como alternativa, Podman rootless (veja a seção "Podman rootless").
- Docker com 8 GB de memória livre para o perfil `prod`. O perfil `dev` precisa de 3 GB.
- Acesso ao repositório e um arquivo `.env` na raiz.
- Uma chave de cada provedor de LLM e embeddings que a instalação usa. O modo local com Ollama não precisa de chave.
- Portas livres no host. O Compose publica as portas em `127.0.0.1`.

O arquivo do Compose fica em `deploy/compose/docker-compose.yml`. O arquivo `compose.yaml`, na raiz, inclui esse arquivo. Execute os comandos abaixo na raiz do repositório.

### Podman rootless

O Compose do projeto também roda sobre o Podman rootless. Siga estes passos:

1. Ative o socket do Podman do seu usuário: `systemctl --user enable --now podman.socket`.
2. Aponte o cliente do Compose para o socket: `export DOCKER_HOST=unix://$XDG_RUNTIME_DIR/podman/podman.sock`.
3. Gere as imagens no formato Docker, para o `HEALTHCHECK` do `Dockerfile` valer. Exemplo: `podman build --format docker -f deploy/docker/Dockerfile -t vlade-rag:dev .`.
4. Suba o perfil `dev` com `docker compose --profile dev up -d`, que usa o socket do Podman.

Os serviços `alloy` e `cadvisor` leem o socket e os diretórios do Docker. Use o perfil `dev` no Podman. O Compose valida os três perfis (`dev`, `staging` e `prod`) sobre o socket do Podman. O projeto só subiu o perfil `dev` no Podman.

## Variáveis de ambiente

Copie o modelo e preencha os valores:

```bash
cp .env.example .env
```

| Variável | Uso |
|---|---|
| `POSTGRES_PASSWORD` | Senha do dono do PostgreSQL |
| `VLADE_APP_DB_PASSWORD` | Senha do papel da aplicação |
| `VLADE_API_KEY_PEPPER` | Segredo usado no hash das chaves de API |
| `VLADE_AUTH__OIDC__*` | Ligam e ajustam OIDC/OAuth 2.1 na API e no MCP (ADR-0031) |
| `S3_ACCESS_KEY_ID` e `S3_SECRET_ACCESS_KEY` | Credenciais do RustFS ou do S3 |
| `VLADE_OTEL__ENABLED` | Liga traces e métricas. Use `true` em `prod` |
| `VLADE_OTEL__ENDPOINT` | Use `http://alloy:4318` no Compose |
| `GRAFANA_ADMIN_PASSWORD` | Senha do administrador do Grafana |
| `VLADE_PROVIDERS__*`, `OPENROUTER_API_KEY`, `OPENCODE_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `OLLAMA_BASE_URL` | Chaves e URLs dos provedores. O Compose traduz os nomes curtos para `VLADE_PROVIDERS__*` |
| `VLADE_DEFAULT_KB_CONFIG` | Configuração padrão das bases novas, em JSON |
| `VLADE_VECTOR_INDEX__BACKEND` e `VLADE_VECTOR_INDEX__QDRANT__*` | Trocam o pgvector pelo Qdrant (ADR-0004). Suba o perfil `qdrant` |
| `VLADE_OBJECT_STORAGE__BACKEND` e `S3_*` | Escolhem o armazenamento de objetos: `filesystem` (volume `objects`) ou `s3` (ADR-0006) |
| `VLADE_CACHE__URL` | URL do Valkey. O Compose usa `redis://valkey:6379/0`. Vazio mantém o cache no processo |
| `POSTGRES_DOCKERFILE` e `POSTGRES_IMAGE` | Trocam a imagem do PostgreSQL pela imagem com `pg_search` (retriever bm25, ADR-0022) |
| `DOCMIND_SECRET_KEY`, `DOCMIND_COOKIE_SECURE`, `VLADE_DOCMIND_BIND`, `VLADE_DOCMIND_HOST_PORT`, `DOCMIND_GRAPH_*` | Configuram o DocMind, a interface web (ADR-0038). Defina `DOCMIND_SECRET_KEY` com 16 caracteres ou mais |
| `VLADE_SOURCES__ALLOWED_DOMAINS` | Domínios permitidos para `https://` e para o conector de sites (ADR-0028) |
| `VLADE_SOURCES__WEB__SEEDS`, `VLADE_SOURCES__GOOGLE_DRIVE__ACCESS_TOKEN`, `VLADE_SOURCES__SQL__URL` | Ligam os conectores de origem (ADR-0029) |
| `VLADE_SOURCES__WEB__TENANTS`, `VLADE_SOURCES__GOOGLE_DRIVE__TENANTS`, `VLADE_SOURCES__SQL__TENANTS` | Dizem quais tenants podem sincronizar cada conector: ids (UUID) de tenant, ou `*` para todos. Sem a lista, nenhum tenant sincroniza o conector (ADR-0040) |
| `VLADE_CACHE__SEMANTIC__*` | Ligam e ajustam o cache semântico de consultas (ADR-0030) |
| `VLADE_GRAPH_DB_PASSWORD` e `VLADE_GRAPH__DATABASE_URL` | Criam e ligam a base do grafo de conhecimento (ADR-0032). Defina a senha antes do primeiro `up` |
| `VLADE_WIKI__ENABLED` e `VLADE_WIKI__MAX_SOURCES` | Ligam e ajustam a LLM-Wiki na API e no MCP (ADR-0033). No Compose, as páginas ficam no volume `wikidata` |

Gere senhas e pepper com um gerador aleatório. Nunca use os valores do `.env.example` em `prod`. O Compose usa `admin` como senha do Grafana quando `GRAFANA_ADMIN_PASSWORD` está vazia. Troque essa senha antes de subir o perfil `prod`.

## Perfis

| Perfil | Serviços | Uso |
|---|---|---|
| `dev` | API com worker, PostgreSQL e Valkey (e o serviço `migrate`, que roda uma vez) | Desenvolvimento |
| `staging` | API, worker, MCP, RustFS e o Alloy para backends externos | Homologação |
| `prod` | API, worker, MCP, RustFS, pilha LGTM e exporters | Produção |
| `s3` | RustFS | Opcional. Some ao `dev` para usar o armazenamento S3 local |
| `qdrant` | Qdrant | Opcional. Índice vetorial alternativo |
| `docmind` | DocMind, a interface web (porta 8088) | Opcional. Some ao `dev`, `staging` ou `prod` |
| `phoenix` | Arize Phoenix (porta 6006) | Opcional. Traces de IA (ADR-0026) |
| `ollama` | Ollama | Opcional. Modelos locais |

Os perfis opcionais se somam a um perfil de ambiente. Exemplo: `docker compose --profile dev --profile docmind up -d`.

O perfil `prod` sobe o Alloy, o Prometheus, o Loki, o Tempo, o Grafana e os exporters de infraestrutura. O perfil `staging` sobe só o Alloy entre os serviços de observabilidade.

## Instalação inicial

1. Confira a sintaxe do Compose:

   ```bash
   docker compose -f deploy/compose/docker-compose.yml --profile prod config --quiet
   ```

2. Suba os serviços:

   ```bash
   docker compose -f deploy/compose/docker-compose.yml --profile prod up -d
   ```

   O serviço `migrate` aplica as migrações antes da API. O worker e o MCP esperam a migração terminar.

3. Acompanhe o início:

   ```bash
   docker compose -f deploy/compose/docker-compose.yml --profile prod ps
   docker compose -f deploy/compose/docker-compose.yml logs -f api worker
   ```

4. Confira a saúde dos serviços:

   ```bash
   curl -fsS http://127.0.0.1:8000/health/live
   curl -fsS http://127.0.0.1:8000/health/ready
   curl -fsS http://127.0.0.1:9090/-/ready
   curl -fsS http://127.0.0.1:3100/ready
   curl -fsS http://127.0.0.1:3200/ready
   curl -fsS http://127.0.0.1:3000/api/health
   ```

   O endpoint `/health/ready` confere PostgreSQL, armazenamento de objetos e cache. Ele falha se um desses serviços estiver indisponível.

## Configuração inicial

Crie um tenant, uma chave de API e uma base de conhecimento. Use a CLI dentro de um container da aplicação:

```bash
docker compose -f deploy/compose/docker-compose.yml exec api \
  vlade-rag tenant create acme --name "ACME"

docker compose -f deploy/compose/docker-compose.yml exec api \
  vlade-rag key create --tenant acme --roles admin --name bootstrap

docker compose -f deploy/compose/docker-compose.yml exec api \
  vlade-rag kb create juridic --config /data/objects/kb.json
```

A CLI mostra a chave uma vez. Guarde-a em um cofre de segredos. O token pertence ao tenant que a chave identifica.

Para configurar uma base, use um arquivo JSON com embeddings, recuperação e geração. Os exemplos estão em `deploy/examples/`. A arquitetura descreve cada campo na seção 9.2.

## Observabilidade

O Grafana fica em `http://127.0.0.1:3000`. Use o usuário `admin` e a senha do `.env`. A pasta `Vlade-RAG` contém cinco dashboards:

| Dashboard | Conteúdo |
|---|---|
| RAG Performance | Latência, vazão e qualidade das respostas |
| LLM Observability | Tokens, custo estimado e erros |
| Retrieval Analytics | Resultados por retriever e latência das etapas |
| Infrastructure | CPU, memória, disco e bancos |
| Workflow Monitoring | Fila, jobs, etapas e alertas |

O Prometheus carrega oito alertas. Cada alerta tem um teste de falha provocada em `tests/promtool/alerts.test.yml`. A documentação da pilha está em `deploy/observability/README.md`.

As portas escutam em `127.0.0.1`. Para acessar o Grafana de outra máquina, use um proxy reverso com TLS e autenticação. Não publique as portas do Prometheus, do Loki e do Tempo.

## Operação diária

Os comandos de manutenção ficam no módulo `ops`:

```bash
docker compose -f deploy/compose/docker-compose.yml exec api vlade-rag ops health
docker compose -f deploy/compose/docker-compose.yml exec api vlade-rag ops recover-jobs
docker compose -f deploy/compose/docker-compose.yml exec api vlade-rag ops cleanup
```

O comando `health` mostra as verificações de prontidão. O comando `recover-jobs` devolve para o worker os jobs com lease vencido. O comando `cleanup` apaga espaços órfãos e versões antigas. Execute os dois últimos em um job agendado.

O Kestra roda os flows de ingestão, reindexação, avaliação e backup. Os arquivos estão em `deploy/kestra/flows/`. Os gatilhos diários começam desligados. Ligues-os depois de conferir as credenciais do Kestra.

## Atualização

1. Leia o `CHANGELOG.md` e as migrações do release.
2. Faça backup do PostgreSQL e do armazenamento de objetos.
3. Baixe a versão nova e pare a aplicação:

   ```bash
   git pull origin homolog
   docker compose -f deploy/compose/docker-compose.yml --profile prod build api worker mcp migrate
   docker compose -f deploy/compose/docker-compose.yml --profile prod up -d
   ```

4. Confira `/health/ready` e os dashboards.
5. Se o release mudou embeddings ou chunking, faça uma reindexação. Use `POST /v1/knowledge-bases/{kb}/reindex` com `confirm`. A busca continua durante a reindexação.

O Compose mantém os volumes `pgdata`, `objects`, `graphdata`, `wikidata`, `s3data`, `qdrantdata`, `phoenix`, `ollama`, `alloydata`, `prometheusdata`, `lokidata`, `tempodata` e `grafanadata`. Não use `down --volumes` em produção.

## Backup e restauração

O flow `backup` do Kestra copia a base `vlade` e os objetos. Guarde as cópias fora do host. O flow não copia a base `vlade_graph`, nem os volumes `graphdata` e `wikidata`. Se o grafo ou a LLM-Wiki estão ligados, copie essas bases e esses volumes também. Se você usa o Qdrant, copie o volume `qdrantdata`. O `.env` contém senhas, mas não faz parte do backup do banco. Guarde-o em um cofre separado.

Para restaurar, pare a API e o worker. Restaure o PostgreSQL e o bucket de objetos. Depois suba os serviços e rode `vlade-rag db upgrade`. Confira a saúde e uma busca em cada base.

## Segurança

- Use TLS no proxy reverso e nas conexões com provedores.
- Troque as senhas padrão e revogue chaves antigas.
- O Alloy lê o socket do Docker em modo somente leitura. Restrinja o acesso ao arquivo do Compose.
- O `cadvisor` roda como privilegiado. Remova-o se a política da máquina não permitir.
- O `tenant_id` fica nos traces e nos logs. Ele não entra em rótulos de métrica.
- O texto de perguntas e respostas entra nos spans só com `VLADE_LIMITS__STORE_QUERY_TEXT=true`. Desligue esse recurso em dados sensíveis.

## Solução de problemas

| Sintoma | Ação |
|---|---|
| `/health/ready` falha | Veja os logs da API. Confira as credenciais do banco, do bucket e do cache |
| API sem traces | Confira `VLADE_OTEL__ENABLED`, o endpoint do Alloy e os logs do coletor |
| Prometheus sem métricas da aplicação | Veja se o endpoint de escrita remota do Alloy responde |
| Dashboard sem dados | Confira o seletor de tempo e se o painel depende de uma falha |
| Fila crescendo | Veja os logs do worker e rode `vlade-rag ops recover-jobs` |
| Loki sem logs | Confira se o Alloy lê o socket do Docker e se os containers têm o rótulo do projeto |
| Grafana sem dashboards | Confira os logs do provisionador e se a pasta `grafana/dashboards/` existe |
