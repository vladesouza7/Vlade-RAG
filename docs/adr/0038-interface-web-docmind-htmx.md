# ADR-0038: Interface web DocMind com HTMX, Alpine.js e Tailwind CSS

- Status: Aceito
- Data: 2026-12-17

## Contexto

O repositório tinha um app de teste em Streamlit (`examples/chat-streamlit`). O app servia para enviar arquivos e conversar com uma base, mas tinha poucas telas e uma aparência diferente da do DocMind.

O DocMind era um cliente web da API em React, num repositório separado. O DocMind tem telas de pastas, documentos, perguntas, busca de trechos, wiki, grafo e configurações. O usuário pediu duas mudanças:

1. Trazer o DocMind para este repositório, numa pasta `frontend/`, escrito com HTMX, Alpine.js e Tailwind CSS.
2. Remover o app em Streamlit.

O DocMind em React guardava a chave de API no navegador, cifrada com uma senha de proteção. Cada chamada à API saía do navegador por um proxy.

## Decisão

1. O DocMind fica em `frontend/`, com `pyproject.toml` e `uv.lock` próprios, fora do workspace uv. O pacote `vlade-rag` não depende do DocMind.
2. O servidor do DocMind usa FastAPI e Jinja2 e gera o HTML de cada tela. O HTMX troca partes da página. O Alpine.js guarda o estado que só existe no navegador: tema, tamanho do texto, menus, modais e o chat em andamento.
3. A chave de API fica no servidor do DocMind, num cookie de sessão cifrado com AES-GCM. O cookie tem `HttpOnly` e `SameSite=Strict`. O código JavaScript não lê a chave. A sessão termina em 12 horas, ou em 30 dias com a opção "Manter conectado". A tela de desbloqueio com senha deixa de existir.
4. O DocMind não tem proxy genérico para a API. Cada tela tem rotas próprias, e cada rota chama só as rotas da API de que precisa.
5. O DocMind chama só o servidor da configuração (`VRAG_API_URL`) ou um servidor da lista `VRAG_ALLOWED_SERVERS`. A lista evita que o DocMind acesse um endereço qualquer da rede (SSRF).
6. Uma requisição que muda dados precisa do cabeçalho `HX-Request` ou `X-DocMind`. O servidor recusa uma requisição de outra origem. Com o cookie `SameSite=Strict`, isso protege contra CSRF.
7. A resposta do chat chega em streaming. Um componente Alpine lê o corpo da resposta com `fetch`. O DocMind não usa a extensão SSE do HTMX: num teste anterior, as trocas fora da área alvo (OOB) vindas de SSE não funcionaram.
8. O histórico de conversas e de buscas e os nomes dados aos documentos ficam no `localStorage` do navegador, como no DocMind em React. Cada chave de uma pasta termina com o slug da pasta. A exclusão da pasta apaga essas chaves.
9. O Tailwind CSS 4 roda pelo executável independente (standalone CLI), sem Node.js. O CSS gerado (`static/css/app.css`) entra no repositório. A CI gera o CSS de novo e falha se o arquivo mudou. A imagem Docker não precisa do Tailwind.
10. O htmx 2, o Alpine.js 3 e a fonte de ícones Lucide ficam em `static/vendor/`. A página não carrega nada de outro domínio.
11. Os ícones vêm da Lucide (licença ISC), como fonte. O template escreve um ícone com a classe `li-<nome>`. O comando `make icons` gera uma fonte só com os ícones que o código usa e recusa um nome que a Lucide não tem.
12. O serviço `docmind` do Compose, no perfil `docmind`, substitui o serviço `chat`. A porta padrão é 8088 e escuta em `127.0.0.1`.
13. O repositório deixa de ter o app `examples/chat-streamlit`.

## Licenças

| Componente | Uso | Licença |
|---|---|---|
| FastAPI, Starlette | servidor | MIT, BSD-3-Clause |
| Jinja2 | templates | BSD-3-Clause |
| httpx2 | cliente da API, o mesmo do núcleo | BSD-3-Clause |
| cryptography | cookie cifrado | Apache-2.0 ou BSD-3-Clause |
| python-multipart | envio de arquivos | Apache-2.0 |
| uvicorn | servidor ASGI | BSD-3-Clause |
| htmx | navegador | 0BSD |
| Alpine.js | navegador | MIT |
| Tailwind CSS | ferramenta de build, não vai para o navegador | MIT |
| Lucide 1.94.0 | ícones | ISC |
| fontTools | ferramenta de build da fonte de ícones | MIT |

Todas as licenças estão na lista da seção 16.1, item 1, do `VLADE-RAG.md`.

A CI verifica as licenças das dependências Python do DocMind com o mesmo script do pacote (`scripts/check_licenses.py`).

## Alternativas avaliadas

- **Manter o DocMind em React num repositório separado:** dois repositórios para uma mesma versão da API. Cada mudança na API pedia uma mudança coordenada no outro repositório.
- **Copiar o DocMind em React para `frontend/`:** traria o Node.js, o Vite e muitas dependências npm para a CI e para a imagem. O usuário pediu HTMX, Alpine.js e Tailwind.
- **Manter a chave no navegador, cifrada com senha:** o JavaScript da página teria acesso à chave. Com a chave no servidor, um script injetado não lê a chave. O custo é uma sessão no servidor e um segredo (`DOCMIND_SECRET_KEY`).
- **Build do Alpine.js para CSP estrita:** permite tirar `'unsafe-eval'` da CSP, mas aceita só expressões simples nos atributos. A primeira versão usa o build padrão. A CSP continua sem script inline e sem domínio externo.
- **Remix Icon, os ícones do DocMind em React:** a versão 4.9.1 mudou para a Remix Icon License v1.0. Essa licença proíbe vender os ícones como produto separado, criar uma biblioteca de ícones concorrente e usar um ícone como logotipo. Ela não está na lista da seção 16.1. A troca pela Lucide mudou os nomes dos ícones nas telas.

## Consequências

- O DocMind precisa de `DOCMIND_SECRET_KEY`. Sem ela, o servidor gera um segredo a cada início, e as sessões terminam quando o servidor reinicia.
- A primeira tela pede só a chave de API. Não há mais senha de proteção.
- Quem muda um template ou um arquivo de `tailwind/` deve executar `make css` e incluir o `app.css` no commit. Quem usa um ícone novo deve executar `make icons` e incluir a pasta `static/vendor/lucide/` no commit.
- O repositório do DocMind em React não recebe mais mudanças por este projeto.
