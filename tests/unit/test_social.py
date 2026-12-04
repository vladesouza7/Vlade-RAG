"""Detection of social messages (ADR-0036). Conservative: a question never counts as social."""

from __future__ import annotations

import pytest

from vlade_rag.core.application.social import SOCIAL_REPLY_PROMPT, is_social_message
from vlade_rag.generation.prompts import BuiltinPromptRegistry


@pytest.mark.parametrize(
    "text",
    [
        "Parabéns muito bom seu resultado.",
        "Obrigado!",
        "Muito obrigada pela ajuda",
        "valeu",
        "Bom dia",
        "Oi, tudo bem?",
        "Olá, como vai?",
        "Excelente resposta, parabéns!",
        "Tchau, até logo",
        "Obrigado, Vlade!",  # one unknown word: a name
        "Thanks a lot!",
        "Great job, thank you",
        "Hi there, how are you?",
    ],
)
def test_social_messages(text: str) -> None:
    assert is_social_message(text)


@pytest.mark.parametrize(
    "text",
    [
        "Qual é o prazo de entrega?",
        "Como funciona a garantia?",
        "Obrigado, qual o prazo de entrega?",
        "Bom dia, preciso do contrato de locação",
        "Excelente. Agora resuma o documento.",
        "Parabéns é escrito com acento?",
        "O prazo de entrega é bom?",
        "valeu, contrato de locação",  # two words outside the vocabulary: a topic
        "garantia",
        "bom resultado do trimestre de vendas",
        "Thanks, what is the delivery time?",
        "",
        "Obrigado obrigado obrigado obrigado obrigado obrigado obrigado obrigado obrigado "
        "obrigado obrigado obrigado obrigado",  # longer than MAX_WORDS
    ],
)
def test_questions_and_requests_are_not_social(text: str) -> None:
    assert not is_social_message(text)


@pytest.mark.anyio
@pytest.mark.parametrize("language", ["pt", "en", "pt-BR"])
async def test_builtin_registry_has_the_social_prompt(language: str) -> None:
    template = await BuiltinPromptRegistry().get(SOCIAL_REPLY_PROMPT, language)
    assert template.name == SOCIAL_REPLY_PROMPT
    assert "{question}" in template.user
    assert "{sources}" not in template.user  # the social prompt never carries document text
    assert template.not_found_answer  # the fixed reply for an empty model output
