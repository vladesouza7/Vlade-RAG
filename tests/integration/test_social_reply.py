"""Social replies of AnswerQuery (ADR-0036). Runs with in-memory adapters and with PostgreSQL."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from typing import Any

import pytest

from tests.conftest import NOT_FOUND_PT, World
from vlade_rag.core.application import (
    AnswerDelta,
    AnswerFinal,
    AnswerQuery,
    CreateKnowledgeBase,
    SubmitIngestion,
)
from vlade_rag.core.domain import (
    Generation,
    GenerationDelta,
    GenerationParams,
    KnowledgeBaseConfig,
    Message,
    RawDocument,
    TokenUsage,
)
from vlade_rag.core.domain.kb_config import EmbeddingsConfig, GenerationConfig

pytestmark = pytest.mark.anyio

COMPLIMENT = "Parabéns muito bom seu resultado."


class ScriptedLLM:
    """Answers with a fixed text and keeps the messages it received."""

    name = "scripted"

    def __init__(self, text: str) -> None:
        self.text = text
        self.calls: list[list[Message]] = []

    async def generate(self, messages: Sequence[Message], params: GenerationParams) -> Generation:
        self.calls.append(list(messages))
        usage = TokenUsage(input_tokens=10, output_tokens=5)
        return Generation(text=self.text, model="scripted-1", usage=usage, finish_reason="stop")

    async def stream(
        self, messages: Sequence[Message], params: GenerationParams
    ) -> AsyncIterator[GenerationDelta]:
        self.calls.append(list(messages))
        for word in self.text.split(" ") if self.text else []:
            yield GenerationDelta(text=word + " ")
        yield GenerationDelta(text="", usage=TokenUsage(input_tokens=10, output_tokens=5))


async def _base(world: World, **generation: Any) -> None:
    config = KnowledgeBaseConfig(
        embeddings=EmbeddingsConfig(provider="hashing", model="hashing-v1", dimension=64),
        generation=GenerationConfig(**generation),
    )
    await CreateKnowledgeBase(world.deps).execute(
        world.admin, slug="vendas", name="Vendas", config=config
    )
    await SubmitIngestion(world.deps).execute(
        world.admin,
        knowledge_base="vendas",
        raw=RawDocument(
            "manual.md", "text/markdown", "# Prazo\n\nO prazo é de cinco dias.".encode()
        ),
    )
    await world.drain_jobs()


def _use(world: World, llm: ScriptedLLM) -> None:
    world.deps.llms = lambda cfg: llm


def _no_retrieval(uc: AnswerQuery) -> None:
    async def fail(*args: object, **kwargs: object) -> list[object]:
        raise AssertionError("a social message must not run retrieval")

    uc.search.run = fail  # type: ignore[method-assign,assignment]


async def test_compliment_gets_a_reply_without_sources(world: World) -> None:
    await _base(world)
    llm = ScriptedLLM("Obrigado! Fico feliz em ajudar. Pergunte sobre os documentos.")
    _use(world, llm)
    uc = AnswerQuery(world.deps)
    _no_retrieval(uc)

    answer = await uc.execute(world.reader, knowledge_base="vendas", question=COMPLIMENT)

    assert answer.text == "Obrigado! Fico feliz em ajudar. Pergunte sobre os documentos."
    assert answer.citations == ()
    assert answer.grounded is False
    assert answer.prompt_name == "social_reply"
    system, user = llm.calls[0]
    assert "mensagem social" in system.content
    assert "<source" not in user.content  # no document text reaches the model
    assert COMPLIMENT in user.content


async def test_social_reply_streams_and_drops_citations(world: World) -> None:
    await _base(world)
    _use(world, ScriptedLLM("Obrigado pelo elogio [1]."))
    events = [
        e
        async for e in AnswerQuery(world.deps).stream(
            world.reader, knowledge_base="vendas", question="Obrigado!"
        )
    ]
    final = events[-1]
    assert isinstance(final, AnswerFinal)
    assert "".join(e.text for e in events if isinstance(e, AnswerDelta)).strip()
    assert final.answer.text == "Obrigado pelo elogio."
    assert final.answer.citations == ()
    assert final.replaced  # the client shows the final text in place of the streamed one


async def test_empty_model_output_becomes_the_fixed_reply(world: World) -> None:
    await _base(world)
    _use(world, ScriptedLLM(""))  # a model with thinking that spent every output token
    answer = await AnswerQuery(world.deps).execute(
        world.reader, knowledge_base="vendas", question="Bom dia"
    )
    assert answer.text.startswith("Olá! Estou à disposição")
    assert answer.grounded is False


async def test_question_still_goes_through_retrieval(world: World) -> None:
    await _base(world)
    answer = await AnswerQuery(world.deps).execute(
        world.reader, knowledge_base="vendas", question="Obrigado, qual é o prazo?"
    )
    assert answer.prompt_name == "answer_with_citations"
    assert answer.grounded
    assert answer.citations


async def test_social_replies_off_keeps_the_strict_flow(world: World) -> None:
    await _base(world, social_replies=False)
    _use(world, ScriptedLLM("Obrigado!"))  # no citation: the validator replaces it
    answer = await AnswerQuery(world.deps).execute(
        world.reader, knowledge_base="vendas", question=COMPLIMENT
    )
    assert answer.prompt_name == "answer_with_citations"
    assert answer.text == NOT_FOUND_PT
    assert answer.grounded is False
