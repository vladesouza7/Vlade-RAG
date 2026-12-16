# Deploy com Podman rootless (podman-compose 1.3)

Alternativa ao `docker compose` para hosts sem Docker, como Debian/DietPi com
Podman rootless. Foi validado em um Pentium E5300 (2 nucleos, 7 GB, sem AVX)
rodando Debian 13 com `podman 5.4.2` e `podman-compose 1.3.0`.

## O que este diretorio resolve

O `podman-compose` 1.3 nao e um clone fiel do `docker compose`. Quatro
diferencas custam tempo e estao tratadas aqui:

| Problema | Sintoma | Solucao |
|---|---|---|
| Nao interpola `${VAR:-default}` dentro de ancoras YAML | o container recebe a string literal `${VAR:-filesystem}` e a aplicacao falha em `SettingsError` | `resolve_compose.py` gera um compose com os valores do `.env` ja aplicados |
| Default com chaves (`${VAR:-{}}`) | sobra um `}` e o JSON do KB config quebra | `apply-compose-patches.py` troca por `${VAR}` |
| `depends_on` com `required: false` para servico de outro profile | `KeyError: 'rustfs'` ao subir a API | `apply-compose-patches.py` remove o bloco |
| Servico one-shot `migrate` inicia antes do DNS do aardvark | `Name or service not known` / `Connection refused` | `start.sh` sobe na ordem, espera o healthcheck e repete a migracao |

Tambem e preciso ter `nftables` e `aardvark-dns` instalados no host; sem eles o
netavark nem cria a rede (`unable to execute nft` / `aardvark-dns binary not
found`). Em Debian: `apt-get install nftables aardvark-dns`. Se o `nft` ficar em
`/usr/sbin` e o PATH do usuario nao incluir esse diretorio, crie
`ln -s /usr/sbin/nft /usr/local/bin/nft`.

## Instalacao

```sh
# 1. codigo no lugar definitivo (o compose usa contextos relativos)
sudo cp -a Vlade-RAG/. /srv/vlade-rag/
sudo chown -R "$USER" /srv/vlade-rag

# 2. configuracoes
cp .env.example /srv/vlade-rag/.env
chmod 600 /srv/vlade-rag/.env
$EDITOR /srv/vlade-rag/.env         # POSTGRES_PASSWORD, VLADE_APP_DB_PASSWORD,
                                    # VLADE_API_KEY_PEPPER, chaves de provedor

# 3. ajustes de compatibilidade e compose resolvido
python3 /srv/vlade-rag/deploy/podman/apply-compose-patches.py \
  /srv/vlade-rag/deploy/compose/docker-compose.yml
sh /srv/vlade-rag/deploy/podman/apply-env.sh

# 4. build (sempre pelo compose ORIGINAL: o resolvido tem caminhos relativos
#    que o podman-compose resolve a partir da pasta dele)
cd /srv/vlade-rag
podman-compose -p vlade-rag --env-file .env \
  -f deploy/compose/docker-compose.yml --profile dev build

# 5. subir
sh deploy/podman/start.sh
```

## systemd (usuario)

Copie as units e habilite:

```sh
mkdir -p ~/.config/systemd/user
cp deploy/podman/units/vrag.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now vrag.service
loginctl enable-linger "$USER"     # sobe sem login
```

A unit do DocMind fica no repositorio dele; `units/docmind.service` e o modelo
usado aqui (`After=vrag.service`).

## Arquivos

| Arquivo | Funcao |
|---|---|
| `resolve_compose.py` | aplica `${VAR}`, `${VAR-default}`, `${VAR:-default}` e `${VAR:?msg}` do `.env` no compose; grava o resultado em `docker-compose.resolved.yml` com modo `600` (o arquivo carrega segredos) |
| `apply-compose-patches.py` | dois ajustes idempotentes no compose oficial |
| `start.sh` | sobe Postgres/Valkey, espera o healthcheck, roda `migrate` com ate 5 tentativas e so entao sobe a API, conferindo `/health/ready` |
| `apply-env.sh` | regenera o compose resolvido e reinicia as units |
| `units/*.service` | modelos de unidade systemd de usuario |

## Notas

- **Nunca** comite `.env`, `secrets/` nem `docker-compose.resolved.yml`: os dois
  primeiros tem segredos, o terceiro tem os mesmos segredos ja resolvidos. O
  `.gitignore` do repositorio ja cobre `.env`; confira os demais.
- Provedores livres (qualquer API compativel com OpenAI) precisam de duas
  variaveis no `x-app-env` do compose, porque o Podman nao le o `.env` sozinho:
  `VLADE_PROVIDERS__COMPATIBLE__<NOME>__BASE_URL` e `...__API_KEY`.
- Sem SSE4.2/AVX, o extra `docling` (PyTorch) nao roda: use o extra
  `lite-parsers` (pypdf + python-docx), que le PDF com camada de texto e DOCX.
  PDF digitalizado precisa de OCR externo.
- Ao atualizar o repositorio, reaplique `apply-compose-patches.py` e gere o
  compose resolvido de novo.
