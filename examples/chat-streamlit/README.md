# Chat de teste do Vlade-RAG (Streamlit)

Este app é um cliente da API REST do Vlade-RAG. Ele serve para simular o uso do framework e para testar uma base de conhecimento. O app não faz parte do pacote `vlade-rag` e tem as próprias dependências.

## O que o app faz

- Conecta na API com a URL e uma chave de API.
- Lista as bases do tenant e cria uma base nova.
- Envia arquivos Markdown, texto, HTML, PDF e DOCX e espera o fim da ingestão. A imagem Docker lê PDF e DOCX com o extra `lite-parsers`, sem OCR. Um PDF digitalizado exige o extra `docling` na API. Se a API recusa um arquivo, o app mostra o motivo.
- Lista os arquivos da base. Você marca os arquivos que o chat usa.
- Apaga um arquivo depois de uma confirmação.
- Mostra a resposta em streaming, com as fontes, o trecho citado, o modelo e os tokens.
- Não mostra imagens nem links da resposta e dos trechos. Um documento malicioso pode pedir ao modelo uma imagem com uma URL externa, e o navegador acessaria essa URL. O app mostra o texto do link e a URL como texto.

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
