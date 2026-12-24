# ADR-0035: Publicação no PyPI suspensa

- Status: Aceito
- Data: 2026-11-26
- Decisão no VLADE-RAG.md: Fase 5 (tarefa 5.6)

## Contexto

O `VLADE-RAG.md` pede a publicação do pacote no PyPI na fase 5. A tarefa 5.6 registra essa entrega. O mantenedor suspendeu a tarefa em 2026-11-23.

A CI compila a distribuição `vlade-rag` e uma wheel manylinux do motor Rust. Ela não compila as wheels de aarch64, macOS e Windows pedidas em RNF-09. O projeto não tem conta no PyPI nem token de publicação configurados.

O segundo critério de aceite da fase 5 do `ROADMAP.md` depende da tarefa 5.6. Ele pede que `pip install "vlade-rag[all]"` funcione nas plataformas de RNF-09.

## Decisão

1. O projeto não publica no PyPI neste momento. O `ROADMAP.md` mantém a tarefa 5.6 suspensa.
2. As distribuições ficam nos artefatos da CI e no repositório. Um usuário instala o pacote a partir do código-fonte ou de um artefato.
3. O `ROADMAP.md` suspende o segundo critério de aceite da fase 5. O primeiro critério continua válido.
4. O projeto não aplica RNF-09 enquanto não publica o pacote. O requisito continua no `PROJECT_SPEC.md` como meta futura.
5. Uma publicação futura exige ADR novo. O ADR novo define as plataformas, a conta, o token e o fluxo de release.

## Alternativas avaliadas

- **Publicar no PyPI agora:** a CI ainda não gera as wheels das plataformas de RNF-09. Recusado.
- **Publicar só a distribuição Python pura:** deixaria o motor Rust sem instalador fora do Linux x86_64. Recusado.
- **Remover RNF-09 do `PROJECT_SPEC.md`:** apagaria uma meta futura e esconderia o trabalho pendente. Recusado.

## Consequências

- O `ROADMAP.md` registra a tarefa 5.6 como suspensa e ajusta o critério de aceite da fase 5.
- O `PROJECT_SPEC.md` mantém RNF-09 com a observação de suspensão.
- Um usuário não instala o Vlade-RAG a partir do PyPI nesta versão.
- O release `1.0.0` não depende da publicação. As tarefas P0 e P1 continuam necessárias.
