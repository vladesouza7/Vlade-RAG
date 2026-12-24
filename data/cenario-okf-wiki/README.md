# Cenário local: OKF v0.2 e LLM-Wiki

Este cenário testa os dois recursos da fase 6 (ADR-0033) na pilha local:

- **OKF v0.2.** Quatro notas em Markdown sobre o conto *Barba Azul* têm frontmatter OKF. A ingestão grava os campos do frontmatter nos metadados dos trechos, com o prefixo `okf_`. A busca e as perguntas usam esses campos como filtro.
- **LLM-Wiki.** O LLM da base lê as notas e escreve uma página OKF com citações. O servidor mantém `index.md` e `log.md`.

## Arquivos

| Arquivo | `type` | `status` |
|---|---|---|
| `documentos/01-resumo.md` | `Summary` | `stable` |
| `documentos/02-personagens.md` | `Characters` | `stable` |
| `documentos/03-temas-e-moral.md` | `Theme` | `stable` |
| `documentos/04-variantes.md` | `Variants` | `draft` |
| `cenario.sh` | Script que executa o cenário completo | — |

## Pré-requisitos

1. A API e o DocMind estão no ar: `docker compose --profile dev --profile docmind up -d`.
2. O arquivo `.env` tem `VLADE_WIKI__ENABLED=true`.
3. Você tem uma chave de API com o papel `writer` ou `admin`.

## Como executar

Na raiz do repositório, dentro do WSL, execute:

```bash
KEY=vrag_... bash data/cenario-okf-wiki/cenario.sh
```

O script usa a base `demo-okf-wiki`. Para usar outra base, defina `KB=<slug>`. Se você executar o script de novo, ele não duplica os documentos: cada arquivo usa o nome dele como `external_id`, e um arquivo sem mudança fica com `skipped`.

## O que cada passo mostra

| Passo | Rota | Resultado esperado |
|---|---|---|
| 1 | `POST /v1/knowledge-bases` | A base `demo-okf-wiki` existe |
| 2 e 3 | `POST .../documents` | Quatro documentos com status `published`. O título de cada documento vem do campo `title` do frontmatter |
| 4 | `POST .../search` com `{"okf_status": "draft"}` | Só a nota de variantes |
| 5 | `POST .../query` com `{"okf_type": "Theme"}` | A resposta sobre a moral cita só a nota de temas |
| 6 | `POST .../wiki/synthesize` | A página `barba-azul.md`, com frontmatter OKF, a lista `sources` e notas de rodapé `[^n]` |
| 7 | `GET .../wiki/pages` | A página `barba-azul.md` |
| 8 | `POST .../wiki/lint` | Nenhum problema |

O lint marca uma página como órfã quando a wiki tem duas páginas ou mais e nenhuma outra página tem um link para ela. Os links do `index.md` não contam. Com uma página só, o lint não marca a página.

## Como testar no DocMind

O DocMind (`http://localhost:8088`) tem as telas Perguntar e Wiki:

1. No menu lateral, escolha a pasta `demo-okf-wiki` e a tela **Wiki**.
2. Clique em **Gerar página**. Digite o tema `Os personagens de Barba Azul` e o arquivo `personagens.md`. Clique em **Gerar página**.
3. Escolha a página na lista para ler o corpo e o frontmatter OKF.
4. Clique em **Verificar a wiki**. Com duas páginas sem links entre elas, o lint marca as duas como órfãs.
5. Na tela **Perguntar**, abra o menu **Todos os arquivos** embaixo da caixa da pergunta. Em **Filtro OKF**, digite `Theme` em `type`. Pergunte "Qual é a moral do conto?". A resposta cita só a nota de temas.
6. Em cada resposta, o botão **Salvar na wiki** gera uma página sobre a pergunta.

## Pelo MCP

Com a wiki ligada, o servidor MCP mostra as ferramentas `vlade_wiki_read`, `vlade_wiki_lint`, `vlade_wiki_write` e `vlade_wiki_synthesize`. O serviço `mcp` do Compose fica nos perfis `staging` e `prod`, não no perfil `dev`.

## Custo e limites

- Cada página da wiki usa uma chamada ao LLM de geração da base. O LLM recebe no máximo `VLADE_WIKI__MAX_SOURCES` trechos da busca. O valor padrão é 8.
- O LLM pode errar. A página guarda as fontes, mas o servidor não exige revisão humana antes de gravar a página (ADR-0014).
- Para desligar a wiki, comente `VLADE_WIKI__ENABLED=true` no `.env` e execute `docker compose --profile dev up -d api`. As páginas ficam no volume `wikidata`.
