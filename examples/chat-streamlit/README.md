# Chat de teste do Vlade-RAG (Streamlit)

Este app é um cliente da API REST do Vlade-RAG. Ele serve para simular o uso do framework e para testar uma base de conhecimento. O app não faz parte do pacote `vlade-rag` e tem as próprias dependências.

## O que o app faz

- Conecta na API com a URL e uma chave de API.
- Lista as bases do tenant e cria uma base nova.
- Envia arquivos Markdown, texto, HTML, PDF e DOCX e espera o fim da ingestão. A imagem Docker lê PDF e DOCX com o extra `lite-parsers`, sem OCR. Um PDF digitalizado exige o extra `docling` na API. Se a API recusa um arquivo, o app mostra o motivo.
- Lista os arquivos da base. Você marca os arquivos que o chat usa.
- Apaga um arquivo depois de uma confirmação.
- Mostra a resposta em streaming, com as fontes, o trecho citado, o modelo e os tokens.
- Não mostra imagens nem links da resposta e dos trechos. Um documento malicioso pode pedir ao modelo uma imagem com uma URL externa, e o navegador acessaria essa URL. O app mostra o texto do link e a URL como texto. A mesma regra vale para as páginas da wiki e para os resultados do grafo.
- Tem três telas, que você escolhe na barra lateral: Chat, Wiki e Grafo.

## LLM-Wiki, OKF e grafo

O app usa as funções da fase 6 (ADR-0032 e ADR-0033). Cada função precisa de uma configuração no servidor:

| Função | Configuração no servidor | Papel da chave |
|---|---|---|
| Tela Wiki: ler páginas e rodar o lint | `VLADE_WIKI__ENABLED=true` | `reader` |
| Tela Wiki: gerar página. Chat: botão "Salvar na wiki" | `VLADE_WIKI__ENABLED=true` | `writer` |
| Filtro OKF | Nenhuma. O parser de Markdown lê o frontmatter OKF | `reader` |
| Tela Grafo | `VLADE_GRAPH__DATABASE_URL`, a base de dados `vlade_graph` e `graph.enabled` na base | `reader` |

### Tela Wiki

A tela lista as páginas OKF da base. Para cada página, a tela mostra o corpo, o frontmatter (fontes, geração e status) e um botão para baixar o arquivo `.md`.

- **Gerar página:** digite um tema. O modelo de geração da base lê no máximo `VLADE_WIKI__MAX_SOURCES` trechos sobre o tema e escreve a página com citações. O servidor substitui uma página com o mesmo nome de arquivo.
- **Verificar a wiki (lint):** mostra links quebrados, páginas órfãs, páginas vencidas e arquivos `index.md` e `log.md` ausentes. O lint não chama o modelo.

No chat, cada resposta tem o botão **Salvar na wiki**. O botão gera uma página com a pergunta como tema. Você pode editar o tema antes de gerar. Cada página gerada faz uma chamada ao modelo e gasta créditos do provedor.

O botão aparece só quando o servidor tem a wiki ligada. Se a wiki está desligada, a tela Wiki mostra a variável que falta.

### Filtro OKF

Um arquivo Markdown pode começar com um frontmatter OKF v0.2. A API grava os campos nos metadados dos trechos com o prefixo `okf_` e usa o campo `title` como título do documento. A seção **Documento OKF**, abaixo do envio de arquivos, mostra um exemplo.

Em **Opções > Filtro OKF**, digite um valor em `type` ou em `status`. O chat usa só os trechos de documentos com esse valor. Um documento sem frontmatter OKF fica fora. O app junta o filtro OKF ao filtro de arquivos: as duas condições valem.

O filtro não aceita `tags`. A API compara um valor só, e `tags` é uma lista.

### Tela Grafo

A tela mostra se a base usa o grafo e se o chat usa o retriever `graph`. Digite uma pergunta ou um termo e clique em **Buscar no grafo**. A tela mostra as entidades, as relações e os trechos que sustentam o resultado.

O grafo fica desligado por padrão. Para ligar o grafo, o servidor precisa de `VLADE_GRAPH__DATABASE_URL` e da base de dados `vlade_graph`. A base de conhecimento precisa de `graph.enabled` e `graph.model` na configuração. Veja o ADR-0032.

Para criar uma base com o grafo pelo app:

1. Na barra lateral, abra **Criar base**.
2. Marque **Ligar o grafo de conhecimento (LightRAG)**.
3. Informe o provedor, o modelo de extração e o limite de tokens de saída da extração. As variáveis `VLADE_CHAT_GRAPH_PROVIDER`, `VLADE_CHAT_GRAPH_MODEL` e `VLADE_CHAT_GRAPH_MAX_OUTPUT_TOKENS` dão os valores iniciais dos três campos. Um modelo com raciocínio gasta tokens de saída antes da resposta. Para um modelo assim, use um limite maior que o padrão de 4096, por exemplo 16384.
4. Clique em **Criar** e envie os arquivos.

A base nova usa os retrievers `dense`, `lexical` e `graph`, e o chat usa o grafo em cada resposta. Depois de cada ingestão, o servidor roda um job `graph_index` por documento. O modelo de extração lê cada trecho do documento e gasta créditos do provedor. A API não muda a configuração de uma base que já existe. Para usar o grafo com os documentos de uma base antiga, crie uma base nova e envie os arquivos de novo.

## Pré-requisitos

- Uma API do Vlade-RAG no ar. Veja o [guia do iniciante](../../docs/GUIA-INICIANTE.md).
- Uma chave de API do tenant. O papel da chave define o que o app faz:

  | Papel | Ações |
  |---|---|
  | `reader` | Fazer perguntas e ver os arquivos |
  | `writer` | Também enviar arquivos |
  | `admin` | Também criar bases e apagar arquivos |
- O [`uv`](https://docs.astral.sh/uv/) instalado.

## Como rodar com o Docker Compose

O Compose do projeto tem o serviço `chat` no perfil `chat`. O serviço chama a API pela rede do Compose, em `http://api:8000`. O serviço não recebe chave de API: cada usuário digita a própria chave na barra lateral.

1. Na raiz do repositório, suba a API e o app:

   ```bash
   docker compose --profile dev --profile chat up -d --build
   ```

2. Abra `http://localhost:8501` no navegador.

3. Na barra lateral, mantenha a URL `http://api:8000` e digite a chave de API.

A porta do app escuta só em `127.0.0.1`. Para outra pessoa da rede local testar o app, defina `VLADE_CHAT_BIND=0.0.0.0` no `.env` e rode o comando do passo 1 de novo. A pessoa abre `http://<IP da máquina>:8501`. A API continua fechada para a rede, porque o app chama a API dentro do Compose. Para mudar a porta, defina `VLADE_CHAT_HOST_PORT`.

## Como rodar sem o Docker

1. Entre na pasta do app:

   ```bash
   cd examples/chat-streamlit
   ```

2. Informe a URL da API e a chave. Se você pular este passo, preencha os dois campos na barra lateral.

   ```bash
   export VLADE_CHAT_API_URL=http://localhost:8000
   export VLADE_CHAT_API_KEY=vrag_...
   ```

3. Inicie o app:

   ```bash
   uv run streamlit run app.py
   ```

4. Abra `http://localhost:8501` no navegador.

## Como o filtro de arquivos funciona

O app grava a chave de metadados `chat_file_id` em cada arquivo que ele envia. Quando você desmarca um arquivo, a pergunta vai com o filtro `{"chat_file_id": {"in": [...]}}`. A busca usa só os trechos dos arquivos marcados.

Um arquivo enviado por outro meio, por exemplo pela CLI ou por `curl`, não tem essa chave. O app mostra esses arquivos abaixo da lista. Eles entram nas respostas só quando você marca todos os arquivos da lista. Com todos os arquivos marcados, a pergunta vai sem filtro.

## Testes

Os testes cobrem o cliente HTTP com um transporte falso. Eles não precisam de servidor nem de rede.

```bash
uv run pytest
```

## Licenças

O app usa o Streamlit (Apache-2.0) e o httpx (BSD-3-Clause). As duas licenças são permissivas e atendem ao [ADR-0001](../../docs/adr/0001-licenca-mit.md).
