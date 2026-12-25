# Revisão de segurança de dezembro de 2026

- Data: 2026-12-25
- Escopo: as mudanças do branch `homolog` em relação ao branch `main`, até o commit `e2428adc`.
- Resultado: a revisão não encontrou nenhuma vulnerabilidade de severidade alta ou média com confiança de 8 ou mais, numa escala de 1 a 10.

## Método

A revisão seguiu cada dado do código novo desde a entrada do usuário até a operação sensível. A revisão registra só um problema com um caminho de exploração concreto. A revisão não avaliou estes temas:

- negação de serviço e limites de uso
- segredos gravados em disco
- bibliotecas de terceiros desatualizadas
- testes e documentos em Markdown.

A revisão leu estas partes:

- a interface web DocMind (`frontend/`)
- as rotas novas da API e as ferramentas MCP
- os conectores de origem (`ingestion/sources/`)
- o armazenamento da wiki e o parser OKF
- o SQL do adaptador PostgreSQL e as migrações `0002` a `0005`
- os caches de busca e o cache semântico
- a autenticação OIDC
- os arquivos de implantação (`deploy/compose`, `deploy/kestra`, `deploy/podman`).

## Controles verificados

| Tema | O que a revisão confirmou |
|---|---|
| XSS no DocMind | O Jinja2 escapa todos os valores (autoescape). O código não usa `\|safe` nem `Markup`. Os valores dentro de `x-data` do Alpine passam por `\|tojson`. O `richtext.js` escapa cada parte do texto antes de montar o HTML que vai para `x-html`. |
| CSRF e sessão no DocMind | O `CsrfGuard` (`frontend/src/docmind/security.py`) exige o cabeçalho `HX-Request` ou `X-DocMind`, um `Origin` da mesma origem e um `Sec-Fetch-Site` que não seja de outro site. O cookie de sessão é `SameSite=Strict` e `HttpOnly`. A sessão é cifrada com AES-GCM, com um nonce aleatório e uma validade que o servidor confere. |
| SSRF no DocMind | O servidor que o usuário escolhe precisa estar em `VRAG_ALLOWED_SERVERS`. O cliente httpx usa `follow_redirects=False` e `trust_env=False`. |
| Autorização na API | Cada caso de uso novo chama `ctx.require` com o papel correto. O papel `admin` exclui uma base, liga, desliga e remonta o grafo, reindexa e exclui uma página da wiki. O papel `writer` grava uma página da wiki. O papel `reader` lê as listas e faz as buscas. O acesso aos dados passa pelo RLS de cada tenant. As ferramentas MCP de escrita também exigem `mcp.write_tools_enabled` no tenant. |
| Path traversal | A função `validate_object_key` recusa `..`, uma `/` no início, a barra invertida e os caracteres de controle. O armazenamento da wiki (`knowledge/wiki/filesystem.py`) também confere que o caminho final fica na pasta do tenant. |
| SSRF nos conectores | O download aceita só `https` na porta 443, para um host da lista do operador, sem credenciais na URL e sem redirecionamento. Todos os endereços IP do host precisam ser públicos. |
| SQL injection | As consultas novas usam parâmetros. As f-strings inserem só constantes, `int(top_k)` e os marcadores de `filter_sql`. A função `vlade_bm25_search` usa `format` com `%L`, um campo de uma lista fixa e o tenant de `app.tenant_id`. |
| Desserialização | O código carrega YAML só com `yaml.safe_load`. O código não usa `pickle` nem `eval`, e nenhum subprocesso recebe uma entrada do usuário. |
| Caches | As chaves de cache contêm o tenant, a base e o `epoch` da base. Os ids que vêm do cache passam outra vez pelo repositório com RLS. Cada base tem uma área própria (workspace) no LightRAG. |
| Segredos | Nenhuma chave aparece em logs nem no código. No Compose, as portas escutam só em `127.0.0.1`, e os segredos obrigatórios usam a sintaxe `:?`. |

## Pontos de atenção

A revisão não confirmou estes pontos como vulnerabilidades. A revisão registra os pontos para uma decisão futura.

### 1. Os conectores de origem valem para o servidor inteiro (corrigido)

- Arquivos: `packages/python/vlade_rag/core/application/sources.py` e `packages/python/vlade_rag/bootstrap.py`.
- Confiança: 5 de 10.
- Situação: corrigido em 2026-12-25.

O operador configura as origens `web`, `google_drive` e `sql` uma vez para o servidor inteiro. Um usuário com o papel `writer` de qualquer tenant podia chamar `POST /v1/knowledge-bases/{kb}/sources/{source}/sync`. Assim, o conteúdo da pasta do Google Drive ou das linhas SQL do operador entrava na base desse usuário, e o usuário podia ler esse conteúdo.

Correção: o ADR-0040 registra a regra. Cada conector tem uma lista de tenants em `VLADE_SOURCES__<CONECTOR>__TENANTS`, com ids (UUID) de tenant ou `*` para todos. A lista é vazia por padrão, e nenhum tenant sincroniza um conector com a lista vazia. O `SyncSource` confere a lista antes de ler o conector. Um tenant fora da lista recebe o mesmo erro que recebe para um conector que não existe. Os testes de `tests/unit/test_sync_source.py` cobrem esse caso.

### 2. Janela de DNS rebinding no download (corrigido)

- Arquivo: `packages/python/vlade_rag/ingestion/sources/download.py`.
- Confiança: 4 de 10.
- Situação: corrigido em 2026-12-25.

A função `_check_public` resolvia o nome do host e conferia os endereços IP. Depois, o httpx resolvia o nome outra vez. Entre as duas resoluções, um atacante que controla o DNS de um subdomínio de um domínio permitido podia trocar o endereço por um IP interno. Esse ataque exigia o controle desse DNS e uma lista de domínios permitidos ampla.

Correção: a função `_resolve_public` resolve o nome uma vez e devolve os endereços conferidos. O httpx conecta a esses endereços IP e não resolve o nome outra vez. O cabeçalho `Host` e o SNI levam o nome original, e o TLS verifica o certificado para o nome. Se um endereço recusa a conexão, o download tenta o endereço seguinte. Os testes de `tests/unit/test_source_download.py` cobrem esse caso. A correção também conclui a tarefa 5.13 do roadmap e resolve a limitação L23.

### 3. A sincronização de origem confere o papel só no fim (corrigido)

- Arquivo: `packages/python/vlade_rag/core/application/sources.py`.
- Impacto: baixo.
- Situação: corrigido em 2026-12-25.

O caso de uso `SyncSource` não conferia o papel do usuário no início. Com uma chave `reader`, o servidor listava a origem e baixava o primeiro item. Só então o `SubmitIngestion` recusava o pedido, porque exige o papel `writer`. Nenhum dado voltava para o usuário.

Correção: o `SyncSource` agora chama `ctx.require(Role.WRITER)` antes de procurar a origem. Com uma chave `reader`, o servidor recusa o pedido sem ler a origem, e o usuário não descobre quais origens o servidor tem. O teste `test_a_reader_cannot_sync_and_the_source_is_not_read` (`tests/unit/test_sync_source.py`) cobre esse caso.

## Próxima revisão

Revise as mudanças outra vez antes de cada promoção do branch `homolog` para o branch `main`. Use este documento como modelo e registre a data, o escopo e o commit.
