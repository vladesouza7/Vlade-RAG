# ADR-0039: Ligar e desligar o grafo numa base que já existe

- Status: Aceito
- Data: 2026-12-24

## Contexto

O ADR-0032 deixa o grafo desligado por padrão em cada base (`graph.enabled = false`). A configuração do grafo entra só na criação da base. Nenhuma rota muda essa configuração depois:

- O `ReindexGraph` gera o grafo dos documentos de uma base, mas recusa uma base com o grafo desligado.
- A rota `POST /v1/knowledge-bases/{kb}/reindex` muda só `embeddings` e `chunking` (ADR-0027).
- Uma consulta escolhe só entre os retrievers que a base já tem.

Na prática, isso causou dois problemas:

1. Uma pasta criada sem a opção do grafo no DocMind não tinha como ligar o grafo. A única saída era criar outra pasta e enviar os arquivos de novo. Esse caminho paga outra vez os embeddings.
2. Uma base com o grafo ligado e sem o retriever `graph` mostrava o grafo na tela Grafo, mas o chat não usava o grafo. Para mudar isso, o operador precisava editar a configuração direto no PostgreSQL.

## Decisão

1. O caso de uso `EnableGraph` liga o grafo numa base que já existe. A rota é `POST /v1/knowledge-bases/{kb}/graph/enable`. O caso de uso exige o papel `admin`.
2. O corpo da rota aceita `provider`, `model`, `max_output_tokens` e `mode`. Um campo ausente mantém o valor atual da base.
3. O campo `use_in_chat` (padrão `true`) põe o retriever `graph` na base, e `query` e `search` passam a usar o grafo. Com `false`, o caso de uso tira o retriever `graph`.
4. O campo `build` diz se o caso de uso enfileira um job `graph_index` por documento publicado, como o `ReindexGraph`. Com `build` nulo, o caso de uso enfileira os jobs só em dois casos: o grafo estava desligado, ou o provedor, o modelo ou `max_output_tokens` mudaram. Assim, pôr o grafo no chat de uma base com o grafo ligado não custa extração.
5. Sem `?confirm=true`, a rota devolve uma prévia e não muda nada. A prévia traz a configuração que a rota vai gravar, o número de documentos publicados e o número de trechos publicados. O número de trechos é o número de chamadas ao modelo de extração.
6. Com `?confirm=true`, o caso de uso grava a configuração, registra o evento `graph.enable` na auditoria e enfileira os jobs. A resposta traz os ids dos jobs (`job_ids`).
7. O caso de uso `DisableGraph` desliga o grafo e tira o retriever `graph`. A rota é `POST /v1/knowledge-bases/{kb}/graph/disable`. O caso de uso exige o papel `admin` e registra o evento `graph.disable`. A rota não tem prévia, porque não tem custo e não muda nenhum documento.
8. O `DisableGraph` não apaga os dados do grafo. O `DeleteDocument` e o `DeleteKnowledgeBase` continuam a apagar esses dados, porque os dois chamam o grafo sempre que o servidor tem grafo. Um `EnableGraph` depois de um `DisableGraph` gera o grafo de novo.
9. O retriever `graph` não pode ser o único retriever que sai da base. O caso de uso devolve `invalid_argument` nesse caso.
10. O método `update_knowledge_base_config` do repositório incrementa o `epoch` da base. Assim, o cache de busca e o cache semântico não devolvem um resultado da configuração anterior.
11. O DocMind mostra o botão "Ligar o grafo" na tela Grafo de uma pasta com o grafo desligado. O modal mostra a prévia de custo antes da confirmação. Numa pasta com o grafo ligado e sem o retriever `graph`, o DocMind mostra o botão "Usar o grafo no chat". Os dois botões aparecem só para o papel `admin`.
12. No formulário "Nova pasta" do DocMind, a opção do grafo começa ligada quando `DOCMIND_GRAPH_MODEL` tem um valor. O operador define essa variável só quando o servidor tem o grafo.

## Alternativas avaliadas

- **Uma rota genérica para editar a configuração da base (`PATCH`):** resolve este caso e outros, mas permite mudar `embeddings` e `chunking` sem reindexação. Uma rota só para o grafo mantém a prévia de custo e não abre esse risco.
- **Pôr o grafo no `VLADE_DEFAULT_KB_CONFIG`:** o servidor junta esse padrão com a configuração de toda base nova. Todas as bases pagariam a extração, e o DocMind não teria como desligar o grafo na criação.
- **Apagar os dados do grafo no `DisableGraph`:** libera espaço, mas torna a rota destrutiva e exige uma confirmação. O dado de um documento apagado já sai do grafo pelo `DeleteDocument`.
- **Ferramenta MCP para ligar o grafo:** fica fora desta decisão. O MCP também não tem uma ferramenta para o `ReindexGraph`. Uma decisão nova pode acrescentar as duas.

## Consequências

- Uma base criada sem o grafo pode ligar o grafo sem enviar os arquivos de novo. A extração custa uma chamada ao modelo por trecho publicado, como uma remontagem.
- Se o envio dos jobs falha no meio, o caso de uso já gravou a configuração, e parte dos documentos fica sem job. A remontagem (`ReindexGraph`) cria os jobs que faltam.
- Uma base com o grafo desligado não recebe jobs `graph_index` na ingestão. Um grafo ligado de novo com `build = false` pode ter versões antigas de documentos. A busca do grafo devolve só trechos publicados (ADR-0032, decisão 7), mas as entidades dessas versões antigas continuam no grafo até uma remontagem.
- Toda mudança de configuração pelo repositório invalida os caches da base. A reindexação completa (ADR-0027) também passa a invalidar os caches quando grava o `chunking` novo.
- Um servidor sem grafo devolve `invalid_argument` na rota `graph/enable`. Uma pasta criada com a opção do grafo ligada num servidor sem grafo continua a falhar na busca. Por isso o DocMind só liga a opção por padrão com `DOCMIND_GRAPH_MODEL` definido.
