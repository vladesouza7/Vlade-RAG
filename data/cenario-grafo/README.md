# Cenário local: grafo de conhecimento com LightRAG

Este cenário testa o grafo de conhecimento da fase 6 (ADR-0032) na pilha local, pelo chat ou por um script.

O tema são os contos de fadas e os autores que escreveram versões desses contos: Giambattista Basile, Charles Perrault, os irmãos Grimm e Hans Christian Andersen. Os fatos ficam espalhados em oito notas. Por exemplo, uma nota diz que a família Hassenpflug contou Chapeuzinho Vermelho aos Grimm. Outra nota diz que Ludwig Hassenpflug casou com a irmã dos Grimm. O grafo liga pessoas, obras e lugares que aparecem em notas diferentes.

## Arquivos

| Arquivo | Assunto |
|---|---|
| `documentos/01-giambattista-basile.md` | Basile e o *Pentamerone* (Nápoles, 1634–1636) |
| `documentos/02-charles-perrault.md` | Perrault e os *Contos da Mamãe Gansa* (Paris, 1697) |
| `documentos/03-irmaos-grimm.md` | Jacob e Wilhelm Grimm, os contos, Göttingen e o dicionário |
| `documentos/04-contadores-dos-grimm.md` | Dorothea Viehmann, a família Hassenpflug e a família Wild |
| `documentos/05-cinderela-tres-versoes.md` | Cinderela em Basile, Perrault e Grimm |
| `documentos/06-bela-adormecida-tres-versoes.md` | A Bela Adormecida em Basile, Perrault e Grimm |
| `documentos/07-chapeuzinho-duas-versoes.md` | Chapeuzinho Vermelho em Perrault e Grimm |
| `documentos/08-hans-christian-andersen.md` | Andersen, um autor que inventou os contos |
| `cenario.sh` | Script que executa o cenário completo |

As notas têm frontmatter OKF (`type` igual a `Author`, `People` ou `Tale`). Assim, o filtro OKF do chat também funciona nesta base.

## Pré-requisitos

1. A API e o DocMind estão no ar: `docker compose --profile dev --profile docmind up -d`.
2. O arquivo `.env` tem `VLADE_GRAPH__DATABASE_URL`, e a base de dados `vlade_graph` existe.
3. Você tem uma chave de API com o papel `admin`. O papel `admin` cria a base. Com a base criada, o papel `writer` envia os arquivos.

## Pelo DocMind

1. Abra `http://localhost:8088` e digite a chave de API.
2. No menu lateral, clique na pasta atual e escolha **Criar nova pasta**. Digite o nome `Demo grafo`.
3. Ligue a opção **Grafo de conhecimento (LightRAG)**. Confira os campos: provedor `coarena`, modelo `ergo-1-0`, tokens de saída `16384`.
4. Clique em **Criar pasta**. O DocMind abre a tela **Documentos** da pasta nova.
5. Clique em **Enviar arquivos** e escolha os oito arquivos da pasta `documentos`. Cada arquivo mostra "Pronto" quando a ingestão termina.
6. Escolha a tela **Grafo**. O quadro no alto mostra quantos arquivos já têm o grafo pronto. Clique em **Atualizar** até ver todos os arquivos prontos. Cada arquivo faz várias chamadas ao modelo. Conte alguns minutos para os oito arquivos.
7. Faça as buscas da tabela abaixo.

| Busca na tela Grafo | Modo | Resultado esperado |
|---|---|---|
| `Dorothea Viehmann` | `local` | A entidade Dorothea Viehmann e relações com os irmãos Grimm, Kassel e Niederzwehren |
| `Família Hassenpflug` | `local` | Relações com os Grimm, com Lotte Grimm e com Chapeuzinho Vermelho |
| `Quem escreveu versões de Cinderela?` | `global` | Basile, Perrault e os irmãos Grimm |
| `Contos inventados e contos recolhidos` | `hybrid` | Andersen de um lado, Basile, Perrault e os Grimm do outro |

Depois, escolha a tela **Perguntar** e faça perguntas que cruzam notas. Nesta base, o retriever `graph` entra na fusão de cada resposta:

- Por que algumas versões dos irmãos Grimm se parecem com as de Perrault?
- Que ligação existe entre a família Hassenpflug e a família Grimm?
- Que contos têm versões de Basile, de Perrault e dos Grimm?
- Qual autor da lista inventou a maior parte dos contos que publicou?

## Pelo script

Na raiz do repositório, dentro do WSL, execute:

```bash
KEY=vrag_... bash data/cenario-grafo/cenario.sh
```

O script cria a base `demo-grafo`, envia os arquivos, espera a ingestão e os jobs `graph_index`, faz duas buscas no grafo e faz uma pergunta. Variáveis opcionais:

| Variável | Padrão | Uso |
|---|---|---|
| `KB` | `demo-grafo` | Slug da base |
| `GRAPH_PROVIDER` | `coarena` | Provedor do modelo de extração |
| `GRAPH_MODEL` | `ergo-1-0` | Modelo de extração |
| `GRAPH_MAX_TOKENS` | `16384` | Tokens de saída da extração |
| `GRAPH_TIMEOUT` | `1800` | Tempo máximo de espera do grafo, em segundos |

Se você executar o script de novo, ele não duplica os documentos. Cada arquivo usa o nome dele como `external_id`. Um arquivo sem mudança fica com `skipped` e não cria um job novo de grafo.

## Se o grafo falhar

- Uma falha do grafo não desfaz a ingestão. O documento continua publicado, e o chat responde com os retrievers `dense` e `lexical`.
- A tela **Grafo** e o passo 4 do script mostram o erro de cada arquivo.
- O modelo `ergo-1-0` sempre raciocina, e o raciocínio gasta tokens de saída. Se a extração devolve um texto vazio, crie a base de novo com um limite maior de tokens de saída. O máximo é 32768.
- Os logs da API mostram os detalhes: `docker compose logs api`.

## Custo e limites

- Cada arquivo faz várias chamadas ao modelo de extração: uma extração por trecho e resumos das entidades.
- A API não muda a configuração de uma base que já existe. Para mudar o modelo de extração, crie uma base nova.
- Para desligar o grafo no servidor, comente `VLADE_GRAPH__DATABASE_URL` no `.env` e execute `docker compose --profile dev up -d api`. O grafo fica na base de dados `vlade_graph` e no volume `graphdata`.
