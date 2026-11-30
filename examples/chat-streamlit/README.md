# Chat de teste do Vlade-RAG (Streamlit)

Este app é um cliente da API REST do Vlade-RAG. Ele serve para simular o uso do framework e para testar uma base de conhecimento. O app não faz parte do pacote `vlade-rag` e tem as próprias dependências.

## O que o app faz

- Conecta na API com a URL e uma chave de API.
- Lista as bases do tenant e cria uma base nova.
- Envia arquivos Markdown, texto, HTML, PDF e DOCX e espera o fim da ingestão. A imagem Docker lê PDF e DOCX com o extra `lite-parsers`, sem OCR. Um PDF digitalizado exige o extra `docling` na API. Se a API recusa um arquivo, o app mostra o motivo.
- Lista os arquivos da base. Você marca os arquivos que o chat usa.
- Apaga um arquivo depois de uma confirmação.
- Mostra a resposta em streaming, com as fontes, o trecho citado, o modelo e os tokens.

## Pré-requisitos

- Uma API do Vlade-RAG no ar. Veja o [guia do iniciante](../../docs/GUIA-INICIANTE.md).
- Uma chave de API do tenant. O papel da chave define o que o app faz:

  | Papel | Ações |
  |---|---|
  | `reader` | Fazer perguntas e ver os arquivos |
  | `writer` | Também enviar arquivos |
  | `admin` | Também criar bases e apagar arquivos |
- O [`uv`](https://docs.astral.sh/uv/) instalado.

## Como rodar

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
