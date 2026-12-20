# ADR-0032: Grafo de conhecimento com LightRAG

- Status: Aceito
- Data: 2026-11-25
- Revisão: 2026-12-08 (decisões 10 a 13)
- Revisão: 2026-12-20 (decisão 14)

## Contexto

A busca híbrida responde bem a perguntas sobre um trecho. Ela responde pior a perguntas que comparam autores, conceitos ou eventos espalhados por muitos documentos. Um grafo de entidades e de relações ajuda nesse tipo de pergunta (GraphRAG).

O mantenedor escolheu o LightRAG (`lightrag-hku`, licença MIT). O `microsoft/graphrag` ficou fora: o projeto está em modo de manutenção, grava em Parquet e LanceDB e não usa PostgreSQL.

A prova técnica da tarefa 6.0 (`scripts/spikes/lightrag_spike.py`) rodou com o LightRAG 1.5.8 no PostgreSQL 17 do projeto, sem modelo local. Os seis itens passaram:

1. `PGKVStorage`, `PGVectorStorage`, `PGTableGraphStorage` e `PGDocStatusStorage` funcionam numa base separada. O `PGTableGraphStorage` usa tabelas comuns e não precisa da extensão Apache AGE.
2. `ainsert_custom_chunks` grava o texto de cada trecho sem mudança. O hash SHA-256 do texto liga o trecho do LightRAG ao trecho do Vlade-RAG.
3. Dois `workspace` na mesma base não se enxergam.
4. `adelete_by_doc_id` remove as entidades, as relações e os trechos do documento e não afeta outro workspace.
5. `aquery_data` devolve entidades, relações e trechos sem gerar a resposta.
6. Nenhum pacote é instalado durante a execução. O `pipmaster` do LightRAG só instala o `asyncpg` e o `pgvector` quando eles faltam, e o extra `graph` instala os dois.

## Decisão

1. O port novo `GraphIndex` tem três operações: `index_document`, `delete_document` e `search`. O núcleo não importa o LightRAG (ADR-0002).
2. O adapter `LightRAGGraphIndex` fica no extra `graph`. O adapter `MemoryGraphIndex` serve para testes: ele não chama LLM.
3. O grafo fica numa base de dados própria (`vlade_graph`) com um papel próprio (`vlade_graph`). A variável `VLADE_GRAPH__DATABASE_URL` liga o grafo no servidor. Sem ela, nenhuma base consegue ligar o grafo.
4. Cada base tem um workspace `t<tenant>_k<base>`. O adapter calcula o workspace a partir do contexto da chamada e do id da base. Uma entrada do usuário nunca define o workspace.
5. O grafo fica desligado por padrão em cada base (`graph.enabled = false`). O grafo usa um modelo de extração próprio (`graph.provider`, `graph.model`), separado do modelo de resposta.
6. A ingestão enfileira um job `graph_index` depois da publicação de uma versão. O job troca a versão antiga do documento pela nova no grafo. Uma falha no job do grafo não marca a versão como falha: a busca vetorial da versão continua válida.
7. O retriever `graph` entra na fusão RRF com os outros retrievers. O retriever só devolve trechos publicados que passam no filtro de metadados (`published_chunks`).
8. A rota `POST /v1/knowledge-bases/{kb}/graph/search` e a ferramenta MCP `vlade_search_graph` mostram entidades, relações e trechos. A rota `POST /v1/knowledge-bases/{kb}/graph/reindex` enfileira um job por documento publicado.
9. O vetor de cada modelo de embeddings fica em tabelas próprias do LightRAG (`model_name` no `EmbeddingFunc`).
10. A extração escreve no idioma da base. O adapter envia ao LightRAG o idioma (`addon_params.language`). Numa base em português, o adapter também envia a lista de tipos de entidade em português (`addon_params.entity_types_guidance`). Sem esses parâmetros, o LightRAG escreve os nomes, os tipos e as descrições em inglês.
11. Uma extração nova entra no grafo antes de a extração antiga sair. Cada versão tem uma geração (coluna `generation` da tabela `vlade_graph_versions`). Na geração 0, o id do documento no LightRAG é o id da versão. A partir da geração 1, o id é `<versão>:<geração>`. Um job `graph_index` de uma versão que já está no grafo extrai a geração seguinte, troca o mapa de trechos e só então apaga a geração anterior. Uma versão nova apaga as versões antigas só depois da própria extração. Se o provedor falhar, o grafo continua como estava. Antes de extrair, o adapter apaga o cache de respostas da geração anterior. Assim, o modelo lê os trechos de novo, mesmo quando o prompt não mudou.
12. A busca do grafo (`SearchGraph`) junta numa só entidade os nomes que só diferem em maiúsculas, acentos, hífens, espaços, pontos ou artigo inicial. Por exemplo, "Barba Azul", "Barba-Azul" e "O Barba-Azul" viram uma entidade. O nome mantido é o nome com mais relações na resposta. A junção muda só a resposta, e o grafo gravado não muda. O LightRAG reconstrói uma entidade a partir do cache depois de uma exclusão, e essa reconstrução desfaria uma junção gravada.
13. Com `?confirm=true`, a rota `POST /v1/knowledge-bases/{kb}/graph/reindex` devolve os ids dos jobs criados (`job_ids`). O cliente acompanha cada job com `GET /v1/jobs/{id}`.
14. A busca continua sem o grafo quando o provedor do grafo falha (`ProviderUnavailable`) e outro retriever da base respondeu. A lista do grafo fica vazia, e a fusão usa as outras listas. O cache de busca e o cache semântico não guardam esse resultado parcial. Assim, a consulta seguinte chama o grafo de novo. O contador `vlade_retriever_skipped_total` conta cada lista ignorada. Uma base que usa só o retriever `graph` continua com a falha. Outra falha do grafo também continua com a falha.

## Alternativas avaliadas

- **`microsoft/graphrag`:** em modo de manutenção, sem PostgreSQL, custo alto de indexação.
- **Grafo implementado no projeto:** controle total e RLS, mas reescreve a extração, a deduplicação de entidades e os modos de consulta que o LightRAG já tem.
- **`PGGraphStorage` com Apache AGE:** o próprio LightRAG marca esse armazenamento como obsoleto. Ele exige uma imagem PostgreSQL com AGE.

- **sqlite-vec ou outro armazenamento em SQLite:** o LightRAG 1.5.8 não oferece essa opção. Os armazenamentos de vetor dele são Faiss, NanoVectorDB, Milvus, Qdrant, Mongo, OpenSearch e `PGVectorStorage`. Um armazenamento em SQLite exige código próprio para as quatro interfaces do LightRAG (KV, vetor, grafo e status de documento). Esse código teria de acompanhar cada versão do LightRAG. O grafo fica só no PostgreSQL com pgvector, como o resto do projeto (ADR-0004). O `QdrantVectorDBStorage` do LightRAG existe, mas o adapter não o usa. Trocar os vetores do grafo para o Qdrant pede uma decisão nova.

## Consequências

- O isolamento do grafo depende do código: o LightRAG separa os dados por uma coluna `workspace`, sem a segunda barreira do RLS. A base separada e o papel separado limitam o alcance de um erro. Um teste automatizado verifica o isolamento pela API, pelo MCP e direto no adapter.
- O LightRAG lê a conexão do PostgreSQL de variáveis de ambiente do processo (`POSTGRES_*`) e usa um pool único por processo. O adapter define essas variáveis a partir de `VLADE_GRAPH__DATABASE_URL`. Um processo usa uma só base de grafo.
- O LightRAG grava um arquivo de controle no diretório de trabalho (`VLADE_GRAPH__WORKING_DIR`). O Compose monta um volume para esse diretório.
- A extração chama o LLM em cada trecho. O projeto LightRAG recomenda um modelo com pelo menos 32B de parâmetros, contexto de 32k e sem modo "thinking". Cada consulta também chama o LLM para extrair palavras-chave. O custo e a latência são maiores que os da busca híbrida.
- `ainsert_custom_chunks` está marcado como API legada no LightRAG 1.5.8. Um teste de integração (`tests/integration/test_lightrag_graph.py`) fixa o comportamento esperado. Uma versão nova do LightRAG precisa passar nesse teste.
- As 58 dependências do extra `graph` têm licença permitida pelo ADR-0001.
- Uma remontagem chama o LLM em todos os trechos de novo, também com o mesmo modelo, porque o adapter apaga o cache da geração anterior. A remontagem tem o custo de uma extração completa.
- Durante uma remontagem, o grafo tem as duas gerações da versão por pouco tempo. Uma busca nesse intervalo pode mostrar uma entidade das duas gerações.
- A junção de nomes da decisão 12 pode juntar duas entidades diferentes com o mesmo nome, por exemplo "A Casa" (um livro) e "Casa" (um lugar). A entidade mantida mostra as descrições das duas.
- A primeira instalação do LightRAG fez o `tenacity` voltar de 9.2.1 para 9.1.4 no lock. A bateria de testes passou com a versão nova do lock.
