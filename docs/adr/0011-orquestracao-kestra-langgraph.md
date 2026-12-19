# ADR-0011: Kestra para operação, LangGraph para consulta, fila no PostgreSQL

- Status: Aceito
- Data: 2026-11-19
- Revisão: 2026-12-19 (bibliotecas de fila e sinais para reavaliar)

## Contexto

O Vlade-RAG tem dois tipos de fluxo. Fluxos operacionais duram minutos ou horas e rodam por agenda ou evento: ingestão em lote, reindexação, avaliação, backup. Fluxos de consulta duram segundos e rodam a cada pergunta. O rascunho original previa Celery e Redis e depois trocou por Kestra.

## Decisão

1. O Kestra orquestra os fluxos operacionais. Os flows chamam a API REST do Vlade-RAG. Os flows não acessam o banco diretamente.
2. O fluxo de consulta tem duas implementações: um pipeline linear em Python puro (padrão) e um grafo LangGraph (opcional).
3. O Kestra não fica no caminho de uma consulta síncrona.
4. A fila de jobs de ingestão é a tabela `ingestion_jobs`, com `FOR UPDATE SKIP LOCKED`. O processo `vlade-rag worker` consome a fila.
5. A versão 1 não usa Celery.

## Alternativas avaliadas

- **Celery com Redis:** maduro, mas duplica o papel do Kestra e acrescenta um serviço.
- **Fila no Valkey:** rápida, mas o estado do job ficaria em dois lugares.
- **LangGraph obrigatório:** fluxos condicionais nativos, mas acopla o núcleo a uma biblioteca externa.

### Bibliotecas de fila (revisão de 2026-12-19)

O mantenedor avaliou de novo as bibliotecas de fila em Python. A fila no PostgreSQL continua. As licenças e o estado de cada projeto vêm do PyPI em 2026-12-19.

| Biblioteca | Versão | Licença | Motivo da recusa |
|---|---|---|---|
| Celery | 5.7.0 | BSD-3-Clause | Precisa de um broker externo. O modelo de execução é síncrono, e o código do projeto é assíncrono |
| Dramatiq | 2.2.1 | LGPL-3.0 ou posterior | Precisa de um broker externo e usa threads. A licença LGPL obriga a ficar em um extra opcional (seção 16.1 do `VLADE-RAG.md`) |
| Arq | 0.28.0 | MIT | É assíncrona, mas precisa do Redis ou do Valkey como broker. O estado do job fica fora da transação do documento |
| Taskiq | 0.13.0 | MIT | É assíncrona e aceita vários brokers. O PyPI marca o projeto como "Alpha" |
| Procrastinate | 3.12.0 | MIT | É assíncrona e guarda a fila no PostgreSQL. É a primeira candidata se a fila própria não bastar |

Com um broker externo, o job deixa de nascer na mesma transação que o documento. O projeto precisaria de uma tabela de saída (outbox) para não perder nem duplicar jobs.

O benchmark do ADR-0020 mostra que o banco limita a vazão da ingestão: cada documento custa 62 transações. Os embeddings também pesam. A entrega dos jobs ao worker não limita a vazão. Uma biblioteca de fila não muda esse resultado.

O worker atual já tem lease com heartbeat, retentativa (`job_max_attempts`), devolução de jobs com lease vencido, concorrência configurável e várias réplicas com `FOR UPDATE SKIP LOCKED`.

## Consequências

- O perfil `dev` funciona sem Kestra, com o worker dentro do processo da API.
- O estado de cada job fica em uma transação com os dados do job.
- Se a vazão da fila no PostgreSQL não bastar, um ADR novo avalia outra fila.
- Estes sinais pedem uma nova avaliação:
  - A métrica de crescimento da fila sobe sem parar, mesmo com mais réplicas do worker.
  - A carga chega a milhares de jobs curtos por minuto.
  - Um caso de uso exige a entrega do job em milissegundos.
- Antes de trocar a fila, faça estes passos, nesta ordem:
  1. Faça o plano do ADR-0020: menos transações por documento e escritas em lote.
  2. Aumente as réplicas do worker ou `VLADE_WORKER__CONCURRENCY`.
  3. Acorde o worker com `LISTEN/NOTIFY` do PostgreSQL, em vez da consulta a cada `VLADE_WORKER__POLL_INTERVAL`.
