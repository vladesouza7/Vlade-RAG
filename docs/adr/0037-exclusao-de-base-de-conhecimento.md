# ADR-0037: Exclusão de uma base de conhecimento

- Status: Aceito
- Data: 2026-12-17

## Contexto

A API só apagava um documento por vez (`DELETE /v1/knowledge-bases/{kb}/documents/{id}`). Não havia rota para apagar uma base inteira. O DocMind, cliente web da API, chama a base de "pasta". O usuário do DocMind pediu a função "remover pasta".

Sem essa rota, o usuário tinha de apagar cada documento e a base continuava na lista. Os dados da base ficam em vários lugares:

- PostgreSQL: a linha da base, os documentos, as versões, os trechos, os vetores e os jobs. As chaves estrangeiras destas tabelas têm `ON DELETE CASCADE` a partir de `knowledge_bases`.
- O espaço de embeddings ativo da base (`embedding_spaces`) e o índice HNSW do espaço. A tabela `embedding_spaces` não tem chave estrangeira para a base.
- Os arquivos originais no armazenamento de objetos, sob o prefixo `kb/{kb_id}/`.
- O grafo de conhecimento, no workspace LightRAG `t<tenant>_k<base>` (ADR-0032).
- As páginas da LLM-Wiki, numa pasta com o slug da base (ADR-0033).
- O cache semântico, com as chaves `semsearch:{kb_id}:{epoch}`.

A seção 5 do `VLADE-RAG.md` exige que a exclusão de um documento apague as versões, os chunks, os vetores e o arquivo original (direito de eliminação da LGPD). A exclusão de uma base deve cumprir a mesma regra para todos os documentos dela.

## Decisão

1. O caso de uso `DeleteKnowledgeBase` exige o papel `admin`. Ele segue o padrão de `DeleteDocument`: sem `confirm`, devolve uma prévia e não muda nada. Com `confirm`, apaga a base.
2. A rota é `DELETE /v1/knowledge-bases/{kb}`. Sem `?confirm=true`, a resposta é a prévia. A resposta tem `executed`, `knowledge_base_id`, `slug`, `active_jobs`, `will_delete` e `audit_event_id`. O campo `will_delete` conta documentos, versões, trechos, vetores, arquivos e páginas da wiki.
3. A exclusão confirmada recusa uma base com job `pending` ou `running`, com o erro `conflict` (HTTP 409). A prévia mostra o número de jobs ativos em `active_jobs`. A verificação e a exclusão ficam na mesma transação, com a linha da base bloqueada (`FOR UPDATE`). Uma inserção que referencia a base espera a transação e falha depois na chave estrangeira.
4. A ordem da exclusão confirmada é esta:
   1. PostgreSQL, numa transação: apaga a linha da base (as tabelas dependentes vão em cascata) e marca o espaço de embeddings ativo como `retired`. Depois deste passo, a base não existe para nenhum leitor.
   2. Armazenamento de objetos: apaga o prefixo `kb/{kb_id}/`.
   3. Índice vetorial: remove o índice do espaço (`VectorIndex.drop_space`) e apaga o espaço (`delete_embedding_space`).
   4. Grafo: `GraphIndex.delete_knowledge_base` apaga o workspace inteiro. O adaptador LightRAG chama `drop()` em cada armazenamento da instância. Cada `drop()` apaga só as linhas do workspace.
   5. Wiki: apaga cada página da base. Sem este passo, uma base nova com o mesmo slug mostraria as páginas antigas.
   6. Cache semântico: apaga as chaves com o prefixo `semsearch:{kb_id}:`.
5. O log de auditoria registra `knowledge_base.delete` com o resultado `preview` ou `success`. Os detalhes têm o slug e as contagens.
6. O port `KnowledgeRepository` ganhou `delete_knowledge_base`. O port `GraphIndex` ganhou `delete_knowledge_base`.
7. Esta versão não acrescenta uma ferramenta MCP nem um comando CLI. O contrato MCP não muda.

## Alternativas avaliadas

- **Apagar cada documento com `DeleteDocument`:** reaproveita o código, mas faz uma transação e uma chamada ao grafo por documento. No LightRAG, `adelete_by_doc_id` recalcula com o LLM as entidades que os documentos compartilham, só para apagar essas entidades logo depois. O custo cresce com o tamanho da base.
- **Cancelar os jobs ativos e apagar a base:** a pessoa não espera. Mas um worker pode estar no meio de um job, e o resultado dele falharia sem um estado claro. A recusa com 409 é previsível, e um job sempre termina: o lease vence e o job volta à fila ou falha depois do número máximo de tentativas.
- **Exclusão lógica (marca de "apagada" e limpeza posterior):** permite desfazer. Mas toda consulta precisaria filtrar a marca, e o direito de eliminação da LGPD pede que os dados saiam.
- **Limpar o armazenamento externo antes do PostgreSQL:** se a transação falha, os arquivos já saíram e a base fica sem os originais. A ordem escolhida deixa a base consistente para os leitores em qualquer falha.

## Consequências

- O DocMind e outros clientes podem apagar uma pasta numa só chamada, com prévia.
- Uma falha num passo depois do PostgreSQL (por exemplo, o banco do grafo fora do ar) devolve erro, e a base já não existe. Os dados desse passo e dos passos seguintes ficam sem dono. Uma nova chamada devolve `not_found`. A falha fica no log da API. O mesmo acontece hoje com `DeleteDocument`.
- Os espaços `retired` de reindexações antigas da base não têm ligação com a base. O comando `vlade-rag ops cleanup` apaga esses espaços depois do período de espera, como antes.
- O slug fica livre logo depois da exclusão. Uma base nova com o mesmo slug começa vazia: o id da base é novo, e o passo 5 apagou a wiki do slug.
- A instância LightRAG do workspace sai do cache do adaptador.
