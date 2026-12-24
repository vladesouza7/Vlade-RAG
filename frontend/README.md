# DocMind

O DocMind é a interface web da API do Vlade-RAG. Com o DocMind, você cria pastas (bases de conhecimento), envia arquivos, faz perguntas, busca trechos e lê a wiki e o grafo de cada pasta.

O servidor do DocMind gera as páginas com FastAPI e Jinja2. O navegador usa htmx, Alpine.js e Tailwind CSS. A decisão está no [ADR-0038](../docs/adr/0038-interface-web-docmind-htmx.md).

## Como subir com o Docker Compose

1. Defina `DOCMIND_SECRET_KEY` no `.env` da raiz do repositório. Use 16 caracteres ou mais, por exemplo a saída de `python3 -c "import secrets; print(secrets.token_urlsafe(32))"`.
2. Suba a API e o DocMind:

   ```bash
   docker compose --profile dev --profile docmind up -d --build
   ```

3. Abra `http://127.0.0.1:8088` e digite a sua chave de API.

A porta escuta só em `127.0.0.1`. Para abrir a porta para a rede local, defina `VLADE_DOCMIND_BIND=0.0.0.0` no `.env`. Com HTTPS na frente do DocMind, defina também `DOCMIND_COOKIE_SECURE=true`.

## Como rodar sem Docker

Você precisa do [uv](https://docs.astral.sh/uv/) e de uma API do Vlade-RAG no ar.

```bash
cd frontend
uv sync
VRAG_API_URL=http://127.0.0.1:8000 make dev
```

O DocMind responde em `http://127.0.0.1:8090`.

## Configuração

| Variável | Padrão | Uso |
|---|---|---|
| `VRAG_API_URL` | `http://127.0.0.1:8000` | Servidor padrão da API |
| `VRAG_ALLOWED_SERVERS` | vazio | Outros servidores que o usuário pode escolher, separados por vírgula. Sem valor, o DocMind usa só o servidor padrão |
| `DOCMIND_ADDR` | `127.0.0.1:8090` | Endereço do servidor, no formato `[host]:porta` |
| `DOCMIND_SECRET_KEY` | aleatório | Segredo do cookie de sessão. Sem valor, as sessões terminam quando o servidor reinicia |
| `DOCMIND_COOKIE_SECURE` | `false` | Com `true`, o navegador envia o cookie só por HTTPS |
| `DOCMIND_GRAPH_PROVIDER` | `openrouter` | Valor inicial do provedor do grafo no formulário "Nova pasta" |
| `DOCMIND_GRAPH_MODEL` | vazio | Valor inicial do modelo de extração do grafo. Com um modelo, a opção do grafo em "Nova pasta" começa ligada. Defina a variável só quando o servidor tem o grafo |
| `DOCMIND_GRAPH_MAX_OUTPUT_TOKENS` | `4096` | Valor inicial dos tokens de saída da extração (256 a 65536) |

## Segurança

- A chave de API fica num cookie de sessão cifrado (AES-GCM), com `HttpOnly` e `SameSite=Strict`. O código JavaScript da página não lê a chave.
- A sessão termina em 12 horas. Com a opção "Manter conectado", a sessão dura 30 dias.
- O DocMind chama só o servidor padrão e os servidores de `VRAG_ALLOWED_SERVERS`.
- Uma requisição que muda dados precisa do cabeçalho `HX-Request` ou `X-DocMind`. O servidor recusa uma requisição de outra origem.
- A política de conteúdo (CSP) não permite script inline nem arquivos de outro domínio. Ela permite `'unsafe-eval'`, porque o Alpine.js avalia as expressões dos atributos.
- O histórico de conversas e de buscas e os nomes que você dá aos documentos ficam no navegador (`localStorage`). A exclusão de uma pasta apaga esses dados. Em **Configurações**, o botão **Limpar dados** apaga todos.

## Desenvolvimento

| Comando | Ação |
|---|---|
| `make dev` | Sobe o DocMind com recarga automática |
| `make css` | Gera `src/docmind/static/css/app.css`. Na primeira vez, baixa o Tailwind CSS (executável independente) para `.bin/` |
| `make css-watch` | Gera o CSS de novo a cada mudança |
| `make icons` | Gera a fonte de ícones Lucide só com os ícones que o código usa (classe `li-<nome>`) |
| `make test` | Testes em Python (pytest) e em JavaScript (`node --test`) |
| `make lint` | Ruff |

Depois de mudar um template, um arquivo de `static/js/` ou de `tailwind/`, execute `make css` e inclua o `app.css` no commit. A CI gera o CSS de novo e falha se o arquivo mudou.

Para usar um ícone, escolha o nome em https://lucide.dev/icons e escreva `<i class="li-<nome>" aria-hidden="true"></i>`, ou `{{ ui.icon('<nome>') }}` num template. Depois execute `make icons` e inclua a pasta `static/vendor/lucide/` no commit.

| Pasta | Conteúdo |
|---|---|
| `src/docmind/routes/` | Rotas, uma por grupo de telas |
| `src/docmind/templates/` | Templates Jinja2 |
| `src/docmind/static/js/` | Componentes Alpine.js e funções do navegador |
| `src/docmind/static/vendor/` | htmx, Alpine.js e a fonte de ícones Lucide |
| `tailwind/` | CSS de entrada do Tailwind, um arquivo por grupo de telas |
| `tests/` | Testes com uma API falsa (`httpx2.MockTransport`) |

## Licenças

O DocMind usa a licença MIT do Vlade-RAG. Os componentes de terceiros:

| Componente | Licença |
|---|---|
| htmx | 0BSD |
| Alpine.js | MIT |
| Tailwind CSS (só no build) | MIT |
| FastAPI, Starlette, Jinja2, httpx2, uvicorn | MIT ou BSD-3-Clause |
| cryptography, python-multipart | Apache-2.0 ou BSD-3-Clause |
| Lucide 1.94.0 (ícones) | ISC |
| fontTools (só no build da fonte de ícones) | MIT |

O texto da licença da Lucide está em `src/docmind/static/vendor/lucide/LICENSE`.
