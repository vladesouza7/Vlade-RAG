# ADR-0036: Resposta a mensagens sociais

- Status: Aceito
- Data: 2026-12-03

## Contexto

Um usuário do chat de teste enviou um elogio: "Parabéns muito bom seu resultado." O sistema respondeu "Não encontrei essa informação nas fontes disponíveis."

O modelo respondeu ao elogio, mas o validador trocou o texto. A regra 11.5.4 do `ARCHITECTURE.md` manda trocar pela frase fixa de "informação não encontrada" toda resposta sem citação quando `require_citations` está ativo. Um cumprimento, um agradecimento, um elogio ou uma despedida não tem fonte para citar. Por isso a mensagem sempre recebe a frase fixa. Para o usuário, a resposta parece um erro.

A seção 10 do `VLADE-RAG.md` já põe a análise da intenção da consulta no pipeline de consulta. O requisito 10.4 continua válido: o sistema não deve inventar uma resposta quando o contexto não sustenta a resposta. Uma resposta social não afirma nenhum fato.

O mantenedor escolheu esta abordagem em 2026-12-03, entre três opções: detecção no framework com resposta do LLM, detecção no framework com frases fixas, ou detecção só no app de chat.

## Decisão

1. `AnswerQuery` detecta uma mensagem social antes da recuperação. A função `is_social_message` (`core/application/social.py`) detecta a mensagem sem LLM, em português e em inglês.
2. A detecção é conservadora. A mensagem é social só quando cumpre todas estas condições:
   - Tem no máximo 12 palavras.
   - Tem pelo menos um marcador social: cumprimento, agradecimento, elogio ou despedida.
   - Não tem palavra de pedido ou de pergunta, como "qual", "como", "explique" ou "preciso".
   - Não tem `?`, a menos que seja uma pergunta social, como "tudo bem?" ou "como vai?".
   - Tem no máximo uma palavra fora do vocabulário conhecido, por exemplo um nome.
3. Uma mensagem social não passa pela recuperação nem pelo motor de orquestração. O LLM da base recebe o prompt `social_reply`, sem blocos `<source>`. O prompt pede uma ou duas frases cordiais, proíbe informações e fatos e termina com um convite para perguntar sobre os documentos.
4. A resposta social tem `grounded` igual a `false`, nenhuma citação e `prompt_name` igual a `social_reply`. Se o texto tem um `[n]`, o sistema remove o índice.
5. Se o modelo devolve um texto vazio, a resposta recebe a frase fixa do prompt `social_reply`. A consulta não falha, porque o usuário só cumprimentou, agradeceu ou elogiou. A regra 11.5.5 vale só para uma pergunta.
6. A opção `generation.social_replies` da base liga a detecção. O padrão é `true`. Com `false`, toda mensagem passa pela recuperação, e a regra 11.5.4 vale como antes.
7. A métrica `vlade_answers_social_total` conta as respostas sociais. Elas não entram em `vlade_answers_grounded_total`, para não baixar a taxa de respostas fundamentadas do dashboard.

## Alternativas avaliadas

- **Frases fixas no framework, sem LLM:** previsível e sem custo, mas o texto da resposta nunca muda. O mantenedor preferiu a resposta do modelo. A frase fixa ficou só como resposta de reserva para um texto vazio.
- **Detecção só no app de chat:** não muda o framework, mas a API e o MCP continuam com a resposta "Não encontrei essa informação". Cada aplicação cliente teria de repetir a detecção.
- **Deixar o modelo decidir, no prompt com fontes, e marcar a resposta social:** trata mensagens mistas. Mas um documento poderia instruir o modelo a usar a marca e escapar da exigência de citações. O prompt social sem fontes não tem esse risco.
- **Classificar a intenção com o LLM:** mais flexível, mas acrescenta uma chamada ao LLM em toda consulta.

## Consequências

- O usuário recebe uma resposta cordial a um elogio, um agradecimento, um cumprimento ou uma despedida, pela API, pelo MCP e pelo chat.
- Uma mensagem social não gasta embeddings nem busca. Ela gasta uma chamada ao LLM.
- A detecção pode errar nos dois sentidos. Uma mensagem social que ela não reconhece recebe a frase fixa de "informação não encontrada", como antes. Uma pergunta curta com uma palavra social e um só termo desconhecido, sem `?`, pode receber a resposta social. Exemplo: "obrigado, prazo". O usuário pode repetir a pergunta.
- O texto do usuário vai ao LLM sem fontes. O prompt trata a mensagem como dado. O texto não chega a nenhum documento e não muda o que o sistema guarda.
- A saída MCP de `vlade_query` não tem `prompt_name`. Um agente vê uma resposta social como `grounded: false` e sem citações. O contrato MCP não muda nesta versão.
- O motor LangGraph não vê mensagens sociais. Sem o desvio, ele repetiria a busca, porque a resposta social nunca tem fonte.
