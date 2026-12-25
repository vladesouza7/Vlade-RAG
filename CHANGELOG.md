# Changelog

Este arquivo registra as mudanças relevantes de cada versão. O formato segue o [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/). O projeto usa [versionamento semântico](https://semver.org/lang/pt-BR/).

## [Não publicado]

### Segurança

- Os conectores de origem (`web`, `google_drive` e `sql`) agora têm uma lista de tenants que podem sincronizar o conector: `VLADE_SOURCES__<CONECTOR>__TENANTS`, com ids (UUID) de tenant ou `*` (ADR-0040). Antes, um usuário `writer` de qualquer tenant podia sincronizar um conector do operador e ler o conteúdo dele. Um tenant fora da lista recebe o mesmo erro que recebe para um conector que não existe. **Mudança incompatível:** sem a lista, nenhum tenant sincroniza o conector. Depois da atualização, preencha a lista de cada conector ligado. O servidor escreve um aviso no log da partida para cada conector sem lista. O ponto veio da revisão de segurança de dezembro de 2026.
- O download de `source_uri` por `https://` e o conector de sites não resolvem mais o nome do host duas vezes. Antes, o download conferia os endereços do nome e, depois, o cliente HTTP resolvia o nome outra vez. Um atacante com controle do DNS de um domínio permitido podia trocar o endereço por um IP interno entre as duas etapas (DNS rebinding). Agora a requisição vai para o endereço IP conferido, e o cabeçalho `Host` e o SNI levam o nome. O TLS continua a verificar o certificado para o nome. Isso conclui a tarefa 5.13 e resolve a limitação L23 (ADR-0028).
- A rota `POST /v1/knowledge-bases/{kb}/sources/{source}/sync` agora confere o papel `writer` antes de ler a origem. Antes, com uma chave `reader`, o servidor listava a origem e baixava o primeiro item, e só então recusava o pedido. Nenhum dado voltava para o usuário, mas o servidor fazia um trabalho desnecessário e mostrava quais origens existiam. O ponto veio da revisão de segurança de dezembro de 2026 (`docs/operacao/revisao-de-seguranca-2026-12.md`).
- Injeção de prompt por documento: o texto de um trecho com `</source>` fechava o bloco dele no prompt. O texto seguinte ficava fora das fontes, e o modelo podia ler esse texto como instrução. Um bloco `<source>` falso também era possível. Agora `format_sources` troca o `<` dessas tags por `&lt;` no texto do trecho, na pergunta e no tema da wiki. A síntese da wiki usa a mesma função e agora também aplica escape ao título do documento. O banco guarda o texto original.
- O servidor MCP agora avisa o agente cliente que o texto dos documentos, dos trechos, do grafo e da wiki é dado, não instrução. O aviso está nas instruções do servidor, nas descrições de `vlade_search`, `vlade_get_document` e `vlade_wiki_read` e nos prompts MCP (contrato MCP 1.2.1).
- O app `examples/chat-streamlit` mostrava a resposta e os trechos com Markdown completo. Uma imagem na resposta ou num trecho fazia o navegador acessar uma URL externa, e essa URL podia levar dados. Agora o app aplica escape a todo `[`. Assim o Markdown não tem imagens, links nem definições de referência.

### Corrigido

- O LightRAG chama `load_dotenv(".env")` quando o Python importa os módulos dele. Assim, o `.env` do diretório atual entrava no ambiente do processo. Um `VLADE_GRAPH__DATABASE_URL` desse arquivo ligava o grafo em todo runtime criado depois. Nos testes locais, 7 testes de `tests/e2e` falhavam por isso. Agora o adaptador importa o LightRAG sem essa chamada, e só as configurações do Vlade-RAG configuram o LightRAG.
- No DocMind, uma resposta sem fontes mostrava "Não encontrei essa informação nas fontes disponíveis" e, abaixo, a lista "Trechos que parecem tratar do assunto". Esses trechos não respondiam à pergunta e confundiam o leitor. Agora a resposta "não encontrei" aparece sem trechos. A rota `POST /f/{slug}/chat/retry` não devolve mais o campo `related`.
- No DocMind, a resposta do chat aparecia como uma lista de palavras soltas, com uma palavra por parágrafo. A causa estava no modelo, não no DocMind. Com `VLADE_PROVIDERS__OPENROUTER__THINK=false`, o servidor envia `reasoning` ao OpenRouter. O OpenRouter repassa o campo também a um modelo sem raciocínio. Com o `qwen/qwen3-235b-a22b-2507` no provedor DeepInfra, o modelo então escrevia uma linha em branco depois de cada palavra. Agora o servidor lê uma vez a lista `GET /models` do OpenRouter. Ele envia `reasoning` só a um modelo que aceita esse parâmetro ou que a lista não mostra.
- Uma falha do provedor do grafo derrubava a consulta inteira, embora a busca vetorial e a busca léxica funcionassem. Agora a busca continua sem o grafo e não guarda o resultado parcial em cache (ADR-0032, decisão 14). O contador `vlade_retriever_skipped_total` mostra cada lista ignorada.
- O DocMind mostrava "O servidor não respondeu como esperado" quando um provedor de modelo falhava. Agora a mensagem diz o nome do provedor e a causa: provedor fora do ar, chave recusada, conta sem saldo, limite de requisições ou falta de conexão.
- A indexação do grafo falhava com os embeddings padrão (`openai/text-embedding-3-small`, 1536 dimensões): a tabela de relações do LightRAG chegava a 71 bytes, acima do limite de 63 do PostgreSQL. Agora o adapter encurta o nome do modelo e termina o nome com um hash. Um nome que já cabe em 62 bytes não muda, e as bases existentes mantêm as tabelas.
- Uma resposta vazia do modelo virava "Não encontrei essa informação nas fontes disponíveis", mesmo quando a busca achava as fontes. Isso acontece com um modelo com raciocínio que gasta todos os `max_output_tokens` antes de responder, por exemplo numa rota de `openrouter/free`. Agora `POST /v1/knowledge-bases/{kb}/query` e `vlade_query` devolvem `unavailable` (HTTP 503, `retryable`), e a mensagem mostra o limite atual.
- A síntese de páginas da wiki gravava uma página sem corpo quando o modelo devolvia um texto vazio. Isso acontece com rotas gratuitas, como `openrouter/free`. A página anterior era perdida. Agora `POST /v1/knowledge-bases/{kb}/wiki/synthesize` e `vlade_wiki_synthesize` devolvem `unavailable` (HTTP 503, `retryable`) e não mudam a página.
- O frontmatter OKF não chegava ao índice (ADR-0033). O parser de Markdown lia os campos, mas a ingestão não gravava esses campos e ignorava o título. Agora os campos `okf_*` entram nos metadados de cada trecho, e os filtros de busca leem esses campos. Os metadados que o cliente envia têm prioridade. O `title` do frontmatter vira o título do documento quando o cliente não envia um título. O port `KnowledgeRepository` ganhou o método `rename_document`.
- O Compose não enviava as variáveis `VLADE_WIKI__*` aos containers, e a LLM-Wiki não ligava no Docker. Agora o bloco de ambiente comum envia `VLADE_WIKI__ENABLED` e `VLADE_WIKI__MAX_SOURCES` e fixa `VLADE_WIKI__ROOT` em `/data/wiki`. A API e o servidor MCP montam o volume `wikidata` nesse diretório, e a imagem cria o diretório com o usuário `vlade`.
- O serviço `mcp` do Compose não montava os volumes `objects` e `graphdata`. Com o armazenamento em arquivos, o worker não lia um documento enviado por `vlade_ingest_document`. Agora o `mcp` monta os mesmos volumes da API.
- A variável `VLADE_WIKI__MAX_SOURCES` não tinha efeito. A síntese de páginas da wiki usava sempre 8 trechos, um valor fixo em `SynthesizeWikiPage`. Agora o bootstrap passa o valor a `Dependencies.wiki_max_sources`, e a síntese recupera esse número de trechos.
- O lint da wiki marcava como órfã a página única de toda wiki nova. Agora uma wiki com uma página só não tem página órfã. Os links do `index.md` continuam fora da conta, porque o índice lista todas as páginas. O link de uma página para ela mesma não conta mais como referência. Um link externo terminado em `.md`, como `https://.../SPEC.md`, não aparece mais como link quebrado (contrato MCP 1.2.2).
- O `log.md` da wiki repetia o título `## <data>` para cada entrada do mesmo dia, e a partir da terceira entrada do dia a ordem ficava errada. Agora as entradas do mesmo dia ficam sob um título só, da mais nova para a mais antiga.
- `POST /v1/knowledge-bases/{kb}/wiki/pages` devolvia em `content` só o corpo enviado, sem o frontmatter OKF. O `GET` da mesma página devolvia o arquivo completo. Agora o caso de uso `WriteWikiPage` devolve a página gravada, e as duas rotas dão a mesma resposta.
- A extração do grafo escrevia os nomes, os tipos e as descrições em inglês numa base em português. Agora o adapter envia ao LightRAG o idioma da base e, numa base em português, os tipos de entidade em português (ADR-0032, decisão 10). Uma remontagem de uma versão que já estava no grafo não fazia nada, porque o LightRAG ignora um documento conhecido. Agora a remontagem extrai a versão de novo.
- A remontagem do grafo apagava a extração antiga antes de extrair de novo. Se o provedor falhava, a base ficava sem o documento no grafo até a próxima remontagem com sucesso. Uma versão nova de um documento tinha o mesmo problema. Agora cada versão tem uma geração (coluna `generation` de `vlade_graph_versions`), e a extração antiga sai só depois de a nova dar certo (ADR-0032, decisão 11).
- A busca do grafo mostrava a mesma entidade várias vezes, com grafias diferentes, por exemplo "Barba Azul", "Barba-Azul" e "O Barba-Azul". Agora `POST /v1/knowledge-bases/{kb}/graph/search` e `vlade_search_graph` juntam os nomes que só diferem em maiúsculas, acentos, hífens, espaços, pontos ou artigo inicial (ADR-0032, decisão 12). O grafo gravado não muda.
- A síntese da wiki repetia as fontes no fim da página. O prompt `wiki_synthesis` pedia ao modelo uma lista de fontes, e o servidor também acrescenta as notas `[^n]`. Agora o prompt (versão 2) diz ao modelo para não escrever essa lista. O prompt em português também dizia "page" em vez de "página". As páginas que já existem não mudam.
- As notas das fontes de uma página da wiki mostravam só o título do documento, e os trechos de um mesmo PDF davam notas iguais, por exemplo seis vezes "barbaazul.pdf". Agora a nota mostra também a página do trecho quando o documento tem páginas, por exemplo "barbaazul.pdf, p. 3".

### Adicionado

- Rotas `POST /v1/knowledge-bases/{kb}/graph/enable` e `POST /v1/knowledge-bases/{kb}/graph/disable` (ADR-0039). A primeira rota liga o grafo numa base que já existe e põe o retriever `graph` no chat. Sem `?confirm=true`, a rota mostra quantos documentos e trechos o servidor vai ler. A segunda rota desliga o grafo e mantém os dados do grafo. As duas rotas exigem o papel `admin`. No DocMind, a tela Grafo tem os botões "Ligar o grafo" e "Usar o grafo no chat".
- Documento `docs/ARCHITECTURE-C4.md`: a arquitetura no modelo C4, com os diagramas de contexto, de contêineres e de componentes e o fluxo de envio de um documento. O site de documentação desenha os diagramas Mermaid com uma cópia local do Mermaid 11.17.2 (licença MIT) em `docs/assets/vendor/mermaid/`. Assim o site não depende da CDN unpkg.com.
- Interface web DocMind em `frontend/` (ADR-0038). O servidor gera as páginas com FastAPI e Jinja2. O navegador usa htmx, Alpine.js e Tailwind CSS. O DocMind tem as telas Perguntar, Documentos, Buscar trechos, Wiki, Grafo e Configurações. O DocMind também cria e exclui pastas. A chave de API fica num cookie de sessão cifrado, e o código JavaScript não lê a chave. O serviço `docmind` do Compose, no perfil `docmind`, sobe a interface em `http://127.0.0.1:8088`.
- Rota `DELETE /v1/knowledge-bases/{kb}` (ADR-0037): apaga uma base inteira. A rota apaga os documentos, as versões, os trechos, os vetores e o espaço de embeddings ativo. Também apaga os arquivos originais, o grafo, as páginas da wiki e o cache semântico. Sem `?confirm=true`, a rota devolve só a prévia, com as contagens em `will_delete` e os jobs ativos em `active_jobs`. Com um job `pending` ou `running` na base, a confirmação devolve 409. O papel `admin` é necessário (`DeleteKnowledgeBase`). Os ports `KnowledgeRepository` e `GraphIndex` ganharam o método `delete_knowledge_base`.
- Rota `GET /v1/me`: devolve o tenant, o principal e os papéis da credencial. Um cliente usa a rota para esconder as ações que os papéis não permitem.
- Com `?confirm=true`, `POST /v1/knowledge-bases/{kb}/graph/reindex` devolve também `job_ids`, os ids dos jobs criados. O cliente acompanha cada job com `GET /v1/jobs/{id}`.
- O app `examples/chat-streamlit` usa a LLM-Wiki, o OKF e o grafo. A barra lateral tem três telas: Chat, Wiki e Grafo. A tela Wiki lista as páginas OKF da base, mostra o corpo e o frontmatter, gera uma página nova sobre um tema, roda o lint e baixa a página. No chat, o botão "Salvar na wiki" de cada resposta gera uma página sobre a pergunta. O filtro OKF, em Opções, limita o chat aos trechos com um `type` ou um `status` OKF. A tela Grafo mostra se a base usa o grafo e busca entidades, relações e trechos. O formulário "Criar base" liga o grafo numa base nova, com o provedor, o modelo e o limite de tokens de saída da extração, e com o retriever `graph`. As variáveis `VLADE_CHAT_GRAPH_PROVIDER`, `VLADE_CHAT_GRAPH_MODEL` e `VLADE_CHAT_GRAPH_MAX_OUTPUT_TOKENS` dão os valores iniciais. Quando o servidor não tem a wiki ou o grafo, o app diz que variável falta.
- Resposta a mensagens sociais (ADR-0036, RF-36). Antes, um elogio como "Parabéns muito bom seu resultado" recebia "Não encontrei essa informação nas fontes disponíveis", porque a resposta não tinha citação. Agora, `AnswerQuery` detecta sem LLM um cumprimento, um agradecimento, um elogio ou uma despedida. A mensagem não passa pela busca. O LLM da base responde com o prompt novo `social_reply`, sem fontes, em uma ou duas frases. A resposta tem `grounded` igual a `false`, nenhuma citação e `prompt_name` igual a `social_reply`. A opção `generation.social_replies` da base liga o comportamento e vem ligada por padrão. A métrica nova `vlade_answers_social_total` conta essas respostas.
- Opção `VLADE_PROVIDERS__OPENROUTER__THINK`: envia `reasoning: {"enabled": <valor>}` ao OpenRouter. Sem valor, o servidor não envia o campo e o modelo decide. O Compose usa `false` (`OPENROUTER_THINK`), como já faz com o Ollama. Com o raciocínio ligado, um modelo gratuito gastava até 4096 tokens antes de responder. Com `false`, a mesma pergunta usou de 72 a 244 tokens.
- Serviço `chat` do Compose, no perfil `chat`: sobe o app `examples/chat-streamlit` com a própria imagem e aponta o app para a API em `http://api:8000`. A porta escuta em `127.0.0.1`. `VLADE_CHAT_BIND` abre a porta para a rede local e `VLADE_CHAT_HOST_PORT` muda a porta. A CI sobe o serviço no job do Compose e verifica a saúde do app.
- Parsers leves de PDF e DOCX no extra `lite-parsers` (ADR-0034): `PypdfParser` (pypdf) lê a camada de texto página por página e grava a página de cada trecho. `DocxParser` (python-docx) escreve Markdown com títulos, listas e tabelas. O bootstrap usa esses parsers só quando o Docling não está instalado. O extra entra no extra `server` e na imagem Docker, que agora aceita PDF e DOCX.
- Rota `GET /v1/knowledge-bases/{kb}/documents`: lista os documentos da base, do mais novo ao mais antigo, com a versão atual e sem o texto. Aceita `limit` (1 a 200) e `offset`. O port `KnowledgeRepository` ganhou o método `list_documents`.
- App de exemplo `examples/chat-streamlit/`: chat em Streamlit que usa a API REST. A barra lateral conecta na API, escolhe ou cria a base, envia arquivos, marca os arquivos do chat e apaga arquivos. A resposta mostra as fontes e o trecho citado. O app tem dependências próprias, fora do pacote.
- OKF v0.2 e LLM-Wiki (fase 6, tarefas 6.10 e 6.12, ADR-0033): módulo `vlade_rag.okf` no extra `okf` (PyYAML), com parser, escritor e verificação de conformidade. O parser de Markdown guarda o frontmatter OKF nos metadados do documento. Novo port `WikiStore`, com adapters de sistema de arquivos e memória. Casos de uso de leitura, escrita, exclusão, geração e lint de páginas. Rotas `GET` e `POST /v1/knowledge-bases/{kb}/wiki/pages`, `POST /v1/knowledge-bases/{kb}/wiki/lint` e `POST /v1/knowledge-bases/{kb}/wiki/synthesize`. Ferramentas MCP `vlade_wiki_read`, `vlade_wiki_lint`, `vlade_wiki_write` e `vlade_wiki_synthesize` (contrato MCP 1.2.0). A wiki fica desligada por padrão, com `VLADE_WIKI__ENABLED` e `VLADE_WIKI__ROOT`.
- Grafo de conhecimento com LightRAG (fase 6, tarefas 6.0 a 6.7, ADR-0032): port `GraphIndex`, adapter `LightRAGGraphIndex` no extra `graph` e adapter em memória para testes. O grafo fica numa base PostgreSQL separada (`vlade_graph`) e fica desligado por padrão em cada base. A ingestão enfileira o job `graph_index` depois da publicação. O retriever `graph` entra na fusão RRF. Novas rotas `POST /v1/knowledge-bases/{kb}/graph/search` e `POST /v1/knowledge-bases/{kb}/graph/reindex`. Nova ferramenta MCP `vlade_search_graph` (contrato MCP 1.1.0). A Agent Skill ensina a ferramenta nova.
- Site de documentação (fase 5, tarefa 5.7, 2026-11-24): MkDocs com o tema Material, fonte na pasta `docs/` e página inicial em `docs/index.md`. A CI compila com `mkdocs build --strict` e guarda o resultado como artefato. O extra `docs` instala MkDocs Material.
- OIDC/OAuth 2.1 na API e no MCP (fase 5, tarefa 5.5, ADR-0031): `authenticate_bearer` aceita chave de API ou token JWT verificado pelo emissor e JWKS configurados. Os claims viram `TenantContext`, sem mudar os casos de uso. O extra `oidc` traz PyJWT com cryptography.
- Cache semântico de consultas (fase 5, tarefa 5.4, ADR-0030): camada opt-in sobre o port `Cache`, com chave por base e época, limiar de similaridade por cosine e limite de entradas. Funciona em busca densa sem filtros e sem transformação.
- Endpoint `POST /v1/knowledge-bases/{kb}/sources/{source}/sync` e flow Kestra `sync_source` (fase 5, tarefa 5.3, ADR-0029). O endpoint chama o caso de uso `SyncSource`. O flow tem gatilho diário desligado e aceita `source`, `knowledge_base`, `cursor` e `limit`.
- Conectores de origem (fase 5, tarefa 5.2, ADR-0029): `WebSource`, `GoogleDriveSource` e `SqlSource` implementam `DocumentSource`. O caso de uso `SyncSource` lista os itens e envia cada um à ingestão, sem duplicar documentos. O conector de sites reusa a política segura da ADR-0028. O extra `sql` traz SQLAlchemy e aiosqlite.
- Adapter Qdrant de `VectorIndex` (fase 5, tarefa 5.1, ADR-0004) no extra `qdrant`. O pgvector continua como padrão e como referência. O backend vem de `VLADE_VECTOR_INDEX__BACKEND`. A suíte de contrato cobre memória, pgvector e Qdrant, e um teste de integração compara o Recall@10 dos dois índices no mesmo espaço.

### Alterado

- O app `examples/chat-streamlit` explica a falha de ingestão de um arquivo. Antes, o app mostrava o erro técnico do job em inglês, por exemplo `failed, ollama is unreachable: ConnectError(...)`. Agora, o app diz em qual etapa o processamento parou, qual é a causa provável e o que o usuário deve fazer. O erro original continua no fim da mensagem, como detalhe técnico. O módulo `vlade_chat/messages.py` traduz os códigos `unavailable`, `invalid_argument`, `rate_limited`, `quota_exceeded`, `forbidden` e `conflict`, e os erros HTTP 401, 402, 429 e 5xx dos provedores.
- O flow `backup` do Kestra copia o bucket de objetos com `aws s3 sync` (imagem `amazon/aws-cli:2`). Antes, o flow usava `mc mirror` (imagem `minio/mc`), de um projeto arquivado. O flow passa a ler a variável `vlade_object_endpoint` e os segredos `VLADE_OBJECT_S3_ACCESS_KEY` e `VLADE_OBJECT_S3_SECRET_KEY`. As variáveis `vlade_backup_source_alias` e `vlade_backup_target_alias` saem de uso.
- Uma mudança de configuração de uma base incrementa o `epoch` da base (ADR-0039). Assim, o cache de busca e o cache semântico não devolvem um resultado da configuração anterior.
- No formulário "Nova pasta" do DocMind, a opção do grafo começa ligada quando `DOCMIND_GRAPH_MODEL` tem um valor.
- Publicação no PyPI suspensa (fase 5, tarefa 5.9, ADR-0035). O projeto não publica pacotes no PyPI nesta versão. As distribuições continuam disponíveis nos artefatos da CI e no repositório. O segundo critério de aceite da fase 5 e a meta RNF-09 ficam suspensos.

### Removido

- O app de teste em Streamlit (`examples/chat-streamlit`) e o serviço `chat` do Compose. O DocMind substitui os dois (ADR-0038). As variáveis `VLADE_CHAT_*` não têm mais efeito.

## [0.4.0] - 2026-11-23

### Adicionado

- Flows Kestra da tarefa 4.1 em `deploy/kestra/flows/`: `ingest_batch`, `reindex_knowledge_base`, `evaluate_nightly` e `backup`. Novo caso de uso `RunEvaluation`, endpoint `POST /v1/evaluations`, job `evaluation`, ferramenta MCP `vlade_evaluate` e registro de datasets por nome em `VLADE_EVALUATION__DATASETS_PATH`. As métricas de resposta com juiz pago continuam só na CLI
- Relatório de consumo de memória do perfil `dev` em `evals/reports/fase4-memoria/`: pico de 166 MiB com 550 buscas concorrentes, abaixo do limite de 3 GB (RNF-11).
- Ferramentas MCP de escrita com confirmação: `vlade_ingest_document`, `vlade_delete_document` e `vlade_reindex_knowledge_base` (fase 4, tarefa 4.3). Elas ficam fora de `tools/list` até `vlade-rag tenant mcp-write <slug> --enable`. A chamada sem `confirm` devolve só a prévia, com resultado de auditoria `preview`. O `source_uri` aceita `s3://` no bucket do tenant e `https://` com `VLADE_SOURCES__ALLOWED_DOMAINS`, sem redirecionamento e com bloqueio de endereços privados. A ferramenta `vlade_evaluate` entrou com a tarefa 4.1
- Reindexação sem parada (ADR-0027): `POST /v1/knowledge-bases/{kb}/reindex` e `vlade-rag reindex`, nos modos `embeddings` (modelo novo, espaço novo e troca atômica) e `full` (chunking novo, uma versão nova por documento). Sem `confirm`, a resposta é uma prévia. As buscas continuam durante a reindexação e nunca misturam espaços de embeddings.
- Módulo `ops` (tarefa 4.4): `vlade-rag ops cleanup` apaga espaços `retired` e `building` órfãos e versões `superseded` depois do período de espera. `vlade-rag ops recover-jobs` devolve jobs vencidos para a fila. `vlade-rag ops health` mostra as verificações de prontidão.
- Guia de implantação (tarefa 4.7): `docs/operacao/implantacao.md` descreve pré-requisitos, variáveis de ambiente, perfis, instalação, verificação, configuração inicial, observabilidade, operação diária, atualização, backup e segurança. A CI passou a verificar a pasta com o linter ASD-STE100.
- Catálogo de métricas da aplicação (tarefa 4.6): port `Metrics` no núcleo, adaptador OpenTelemetry e instrumentação de consultas, busca, geração de LLM, ingestão, fila e avaliação. O Prometheus recebe as métricas pelo Alloy. `tenant_id` não entra nos rótulos.
- Cinco dashboards provisionados no Grafana (tarefa 4.6): `rag-performance`, `llm-observability`, `retrieval-analytics`, `infrastructure` e `workflow-monitoring`. Oito alertas em `deploy/observability/prometheus/rules/alerts.yml`, cada um com um teste de falha provocada em `tests/promtool/alerts.test.yml`, executado pela CI. O script `scripts/observability/seed_telemetry.py` gera dados reais sem provedor externo.
- Pilha de observabilidade (tarefa 4.5, ADR-0015): Alloy, Prometheus, Loki, Tempo e Grafana no perfil `prod`, e o Alloy também no perfil `staging` para enviar aos backends externos. O Alloy recebe OTLP em `4317` e `4318`, escreve métricas no Prometheus, envia traces ao Tempo e lê os logs do Docker para o Loki. O Prometheus coleta Alloy, `node-exporter`, `cadvisor`, `postgres-exporter` e `redis-exporter`. O Grafana provisiona as fontes de dados, com o Tempo ligado aos logs do Loki. Todas as portas escutam em `127.0.0.1`. A configuração e o README estão em `deploy/observability/`.

### Corrigido

- A migração 0005 cria `vlade_pending_job_count`, uma função `SECURITY DEFINER` que conta os jobs pendentes. Antes, a RLS escondia as linhas e o gauge da fila ficava em zero.

## [0.3.0] - 2026-11-21

### Adicionado

- Métricas de recuperação sem LLM (Recall@K, Precision@K, MRR e NDCG@K) e o comando `vlade-rag eval run`, com o relatório da configuração completa. A pasta `evals/reports/` guarda a linha de base da fase 1 no dataset `legal-ptbr`.
- Reranker por API (`ApiReranker`, ADR-0018): chama o endpoint `/rerank` do OpenRouter ou de um provedor compatível, sem dependência nova. Configuração: `retrieval.rerank.provider: openrouter` e `retrieval.rerank.model`. O comando `vlade-rag eval run` aceita `--rerank-model` e `--rerank-provider` para medir um modelo sem mudar a base. Com o reranker, o Recall@1 no `legal-ptbr` sobe de 0,70 para 0,95 e a pergunta 20 passa para a posição 1.
- Transformadores de consulta (`query_transform`: `rewrite`, `multi_query` e `hyde`, ADR-0019): usam o LLM da base e fundem as consultas derivadas com RRF. A consulta original sempre roda e o reranker a usa. Se o LLM falha, a busca segue com a consulta original. Os valores padrão não mudam.
- Retriever fuzzy com `pg_trgm` (`retrievers: [dense, lexical, fuzzy]`). A migração 0002 cria a função que monta o índice trigram na primeira busca fuzzy. Quem atualiza uma instalação roda `vlade-rag db upgrade`.
- Retriever `bm25` com `pg_search` (ParadeDB, AGPL-3.0), na imagem opcional `vlade-postgres-bm25` (`deploy/postgres/Dockerfile.bm25`, ADR-0022). A migração 0003 cria as funções da busca. A primeira busca `bm25` cria a extensão e o índice. No Compose, a imagem muda com `POSTGRES_DOCKERFILE` e `POSTGRES_IMAGE`. Sem `pg_search`, o retriever `bm25` devolve uma mensagem que cita a imagem. A CI roda os testes do retriever contra a imagem.
- Motor de consulta LangGraph (extra `langgraph`, ADR-0023). A seção `orchestration` da configuração da base escolhe o motor (`pipeline` ou `langgraph`). Ela também liga duas arestas condicionais. A primeira reescreve a consulta uma vez quando o melhor resultado é fraco (`rewrite_below_score`). A segunda busca de novo com mais chunks quando a resposta não tem fundamento (`max_attempts`, `retry_top_k_factor`). Com as arestas desligadas, os dois motores dão a mesma resposta.
- Gate de qualidade (RF-73, ADR-0024): `vlade-rag eval gate` mede a recuperação em bases descartáveis, sem provedor, e falha se uma métrica cai mais que o limite de `evals/gate/gate.json`. A opção `--update-baseline` grava a linha de base. A CI roda o gate em todo pull request.
- Avaliação de respostas com RAGAS (extra `eval`, RF-71, ADR-0025): `vlade-rag eval answers` roda cada pergunta pelo fluxo da base. Um LLM juiz mede faithfulness, answer relevancy, context precision e context recall. O padrão usa o OpenRouter, com o raciocínio do juiz desligado.
- Arize Phoenix no lugar do Langfuse (ADR-0026). O serviço `phoenix` entra no Compose, no perfil `phoenix`. Os spans de IA ganham os atributos OpenInference e um span raiz por consulta. `vlade-rag eval publish` publica uma avaliação como experimento. `VLADE_OTEL__METRICS` e `VLADE_OTEL__PROJECT` são novos, e a CLI também envia traces.
- `vlade-rag eval run` aceita `--retrievers` e `--query-transform`. O dataset `legal-ptbr` ganhou duas variantes das perguntas, com erros de digitação e com paráfrases, e o script `scripts/datasets/derive_legal_ptbr_variants.py`.
- Dataset `legal-ptbr-v2`: 150 documentos de 4 leis (LGPD, CDC, Marco Civil da Internet e Lei de Acesso à Informação) e 109 perguntas formais e coloquiais. Algumas perguntas têm dois ou mais documentos relevantes. Há uma variante com erros de digitação. Cada pergunta nova traz evidências conferidas no texto do artigo. O script `scripts/datasets/summarize_by_group.py` resume um relatório por grupo e por estilo.
- Reranker local (`SentenceTransformersReranker`, extra `local-models`): um cross-encoder do `sentence-transformers` que roda no processo do servidor, sem enviar texto para fora. Configuração: `retrieval.rerank.provider: sentence-transformers` e `VLADE_PROVIDERS__LOCAL_MODELS__DEVICE`, `__BATCH_SIZE` e `__MAX_LENGTH`. O modelo padrão `BAAI/bge-reranker-v2-m3` ocupa cerca de 2,3 GB de memória. O extra puxa o PyTorch e fica fora do extra `server`.
- Benchmark de latência e de vazão (`scripts/benchmarks/bench.py`, subcomandos `search`, `ttft`, `ingest` e `info`). O script mede a busca, o tempo até o primeiro token e a vazão de ingestão, com o tempo de cada etapa. Os relatórios estão em `evals/reports/fase3-benchmark/`. O ADR-0020 (proposto) trata das metas que falharam.

### Corrigido

- O `build_runtime` recebia o tracer e não o passava aos casos de uso. Só o span HTTP da API chegava ao coletor de traces.

## [0.2.0] - 2026-11-21

### Adicionado

- Provedores remotos prontos: OpenRouter, OpenCode Zen e qualquer API compatível com a OpenAI por variável de ambiente.
- `VLADE_DEFAULT_KB_CONFIG`: configuração padrão das bases novas, com mesclagem parcial.
- Cotas por tenant de documentos e de bytes, com `GET /v1/usage`, `vlade-rag usage` e `vlade-rag tenant quota`. Um arquivo acima da cota recebe `quota_exceeded` (HTTP 413).
- Lista e revogação de chaves de API: `vlade-rag key list` e `vlade-rag key revoke`.
- Limite de requisições por chave e por tenant (token bucket) e cota de requisições por dia. Uma chamada acima do limite recebe `rate_limited` (HTTP 429) com `Retry-After`. Configuração: `VLADE_LIMITS__RATE_PER_KEY_PER_MINUTE`, `VLADE_LIMITS__RATE_PER_TENANT_PER_MINUTE` e `vlade-rag tenant quota --requests-per-day`.
- Adapters Valkey (extra `cache`, `redis-py`): cache e limite de requisições compartilhados entre processos, ligados por `VLADE_CACHE__URL`. O Compose já usa o serviço `valkey`. `GET /health/ready` confere o cache.
- Cache de resultados de busca por base e por `kb_epoch`, com validade de 10 minutos.
- Servidor MCP (extra `mcp`, SDK oficial): ferramentas `vlade_list_knowledge_bases`, `vlade_search`, `vlade_query`, `vlade_get_document` e `vlade_get_ingestion_status`, resources `vlade://kb/{slug}` e `vlade://kb/{slug}/documents/{id}` e os prompts `vlade_answer_with_citations` e `vlade_summarize_document`. Transportes `stdio` e Streamable HTTP (`vlade-rag mcp serve`). A chave de API define o tenant e o papel. Cada chamada tem limite por grupo e grava um evento de auditoria com `interface = mcp`. O serviço `mcp` do Compose roda nos perfis `staging` e `prod`.
- Armazenamento de objetos pela API S3 (extra `s3`, `boto3`): `VLADE_OBJECT_STORAGE__BACKEND=s3` com AWS ou qualquer serviço compatível. O `GET /health/ready` confere o bucket. Os três adapters (memória, arquivos e S3) passam no mesmo contrato do port, e todos recusam chaves inseguras. O MinIO deixou de ser o serviço de exemplo (ADR-0017).
- Serviço `rustfs` no Compose (RustFS 1.0.6, Apache-2.0, ADR-0021) nos perfis `s3`, `staging` e `prod`. No notebook: `docker compose --profile dev --profile s3 up`. A CI roda o contrato do `ObjectStorage` contra um container do RustFS.
- Provedor Gemini pelo endpoint compatível com a API da OpenAI (`GEMINI_API_KEY`). A opção `embedding_dimensions` de cada provedor compatível envia `dimensions` nos embeddings.
- Agent Skill `skills/vlade-rag/` no padrão agentskills.io, com as regras de uso das ferramentas `vlade_*`.
- Teste do servidor MCP com o MCP Inspector em modo CLI (`scripts/mcp_inspector.sh`), no job `MCP server (Inspector)` da CI.
- Leitura da auditoria: `GET /v1/audit-events` e `vlade-rag audit list`. Eventos novos: cota negada, cota alterada, chave emitida e chave revogada.

## [0.1.0] - 2026-11-19

### Adicionado

- Domínio, ports e casos de uso do núcleo: bases de conhecimento, ingestão, documentos, busca e resposta com citações.
- Motor nativo em Rust e implementação de referência em Python: normalização, tokens aproximados, chunking, SHA-256, SimHash e fusão RRF. Testes de propriedade comparam as duas implementações.
- Adapters em memória para testes e protótipos.
- Adapters PostgreSQL com pgvector, busca textual `tsvector` com `unaccent`, fila de jobs, auditoria, chaves de API e Row-Level Security (ADR-0016).
- Provedores Ollama e API compatível com OpenAI (OpenAI e OpenRouter), com streaming e novas tentativas.
- Parsers de texto, Markdown, HTML e, com o extra `docling`, PDF e DOCX.
- API REST v1 com streaming SSE e erros RFC 9457. CLI com os comandos de administração, ingestão, busca e pergunta. Worker de ingestão.
- OpenTelemetry básico e logs JSON.
- Dataset `legal-ptbr` com 100 documentos e 20 perguntas.
- Compose: serviço de migração, worker, Ollama opcional (`--profile ollama`).

### Corrigido

- As políticas de RLS tratam `app.tenant_id` vazio como ausência de tenant.
- Os filtros de metadados no PostgreSQL não codificam mais o JSON duas vezes.

## [0.0.1] - 2026-11-19

### Adicionado

- Especificação mestre (`VLADE-RAG.md`), documentos fundadores e ADRs 0001 a 0015.
- Workspace `uv` com o pacote `vlade-rag` e workspace Cargo com o motor `vlade-rag-core`.
- Esqueleto dos módulos da arquitetura.
- Configuração tipada por variáveis `VLADE_*`.
- Endpoint `GET /health/live`.
- CLI `vlade-rag` com os comandos `version` e `api serve`.
- Ponte com o motor nativo e implementação de reserva em Python.
- CI: ruff, mypy, pytest com cobertura mínima de 85%, clippy, rustfmt, build das distribuições, verificação de licenças, linter de documentação e teste do Compose.
- Docker Compose com o perfil `dev`: API, PostgreSQL 17 com pgvector, Valkey.
- Arquivos de projeto open source: `README.md`, `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md`, modelos de issue e de pull request.
