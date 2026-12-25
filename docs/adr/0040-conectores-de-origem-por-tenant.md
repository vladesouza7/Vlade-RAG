# ADR-0040: Lista de tenants de cada conector de origem

- Status: Aceito
- Data: 2026-12-25

## Contexto

O ADR-0029 cria os conectores de origem `web`, `google_drive` e `sql`. O operador configura cada conector uma vez, para o servidor inteiro. O conteúdo do conector é do operador: as páginas de um site, a pasta do Google Drive da conta do operador ou as linhas de um banco do operador.

O ADR-0029 não diz quais tenants podem sincronizar um conector. Até esta decisão, um usuário com o papel `writer` de qualquer tenant podia chamar `POST /v1/knowledge-bases/{kb}/sources/{source}/sync`. Assim, o conteúdo do conector entrava na base desse usuário, e o usuário podia ler esse conteúdo. A revisão de segurança de dezembro de 2026 registrou esse ponto (`docs/operacao/revisao-de-seguranca-2026-12.md`, ponto 1).

## Decisão

1. **Lista de tenants.** Cada conector tem uma lista de tenants que podem sincronizar o conector: `VLADE_SOURCES__WEB__TENANTS`, `VLADE_SOURCES__GOOGLE_DRIVE__TENANTS` e `VLADE_SOURCES__SQL__TENANTS`.
2. **Formato.** Cada item da lista é o id (UUID) de um tenant. O item `*` permite todos os tenants. O servidor recusa a configuração na partida se um item não é um UUID nem `*`. O comando `vlade-rag tenant create` e a rota `GET /v1/me` mostram o id do tenant.
3. **Padrão seguro.** A lista é vazia por padrão. Com a lista vazia, nenhum tenant pode sincronizar o conector. O servidor escreve um aviso no log da partida para cada conector ligado com a lista vazia.
4. **Conferência.** O caso de uso `SyncSource` confere o papel `writer` primeiro. Depois, ele confere se o tenant da credencial está na lista do conector. Só então ele lê o conector.
5. **Mesmo erro.** Um tenant fora da lista recebe o mesmo erro `invalid_argument` que recebe para um conector que não existe: "The source '...' is not configured for this tenant." Assim, o tenant não descobre quais conectores o servidor tem.

## Alternativas avaliadas

- **Lista vazia permite todos os tenants:** não quebra uma instalação que já sincroniza um conector. Mas o risco continua para o operador que não configura a lista. Recusado.
- **Um conector por tenant, configurado no banco:** permite que cada tenant tenha a própria origem e as próprias credenciais. Exige uma tabela, rotas de administração e um cofre para os tokens. Fica para uma decisão futura, se um caso real pedir.
- **Lista de slugs de tenant:** é mais fácil de ler. Mas o `TenantContext` tem só o id do tenant, e cada sincronização teria de consultar o banco para achar o slug. Um slug também pode mudar. Recusado.
- **Erro `permission_denied` para um tenant fora da lista:** é mais claro para o usuário. Mas mostra que o conector existe. Recusado.

## Consequências

- Esta mudança quebra uma instalação que já sincroniza um conector. Depois da atualização, o operador precisa preencher a lista do conector com os ids dos tenants ou com `*`.
- O conteúdo de um conector entra só nas bases dos tenants que o operador escolheu.
- O papel `writer` continua necessário. A lista não dá a um `reader` o direito de sincronizar.
- O teste `tests/unit/test_sync_source.py` cobre a lista com um id, a lista vazia, o item `*`, o erro igual ao de um conector ausente e o aviso da partida. O teste `tests/unit/test_settings.py` cobre o formato da lista.
