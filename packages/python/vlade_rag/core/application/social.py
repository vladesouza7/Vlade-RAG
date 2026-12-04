"""Detection of social messages: greetings, thanks, compliments and goodbyes (ADR-0036).

A social message gets a short reply from the LLM, without retrieval and without sources. The
detection is conservative on purpose. A social message that it misses gets the "not found"
answer, as before. A question that it takes for a social message loses its answer, which is
worse. So the message must be short, must have a social marker, must not ask for anything and
can have at most one word outside the known vocabulary (a name, for example).
"""

from __future__ import annotations

import re
import unicodedata

SOCIAL_REPLY_PROMPT = "social_reply"  # name of the prompt in the PromptRegistry
MAX_WORDS = 12
MAX_UNKNOWN_WORDS = 1

# Phrases of two or more words, after normalization (lower case, no accents).
_SOCIAL_PHRASES = (
    "bom dia", "boa tarde", "boa noite", "muito obrigado", "muito obrigada", "muito bom",
    "muito boa", "bom trabalho", "boa resposta", "bom resultado", "boa explicacao", "bom demais",
    "boa demais", "mandou bem", "mandou muito bem", "show de bola", "nota dez", "tamo junto",
    "ate logo", "ate mais", "ate breve", "good morning",
    "good afternoon", "good evening", "good job", "well done", "great job", "nice job",
    "see you", "thank you",
)  # fmt: skip
# Social questions: the only messages with "?" that can be social.
_SOCIAL_QUESTIONS = (
    "tudo bem", "tudo bom", "como vai", "como voce esta", "como vc esta", "how are you",
    "how is it going", "how are things",
)  # fmt: skip
_SOCIAL_WORDS = frozenset(
    {
        "oi", "ola", "opa", "eai", "salve", "obrigado", "obrigada", "obg", "brigado", "valeu",
        "vlw", "grato", "grata", "agradeco", "agradecido", "agradecida", "parabens", "excelente",
        "otimo", "otima", "perfeito", "perfeita", "show", "legal", "incrivel", "maravilha",
        "maravilhoso", "maravilhosa", "sensacional", "top", "genial", "massa", "beleza", "blz",
        "ok", "okay", "certo", "entendi", "tchau", "adeus", "hello", "hi", "hey", "thanks",
        "thx", "great", "awesome", "excellent", "perfect", "nice", "amazing", "congrats",
        "congratulations", "bye", "goodbye", "cheers", "bacana", "arrasou", "brilhante",
        "fantastico", "fantastica", "gratidao", "obrigadao", "tmj", "ty", "tks",
    }
)  # fmt: skip
# Words that a social message can have without changing its meaning.
_FILLER_WORDS = frozenset(
    {
        "a", "o", "as", "os", "um", "uma", "de", "da", "do", "das", "dos", "pela", "pelo",
        "pelas", "pelos", "por", "para", "pra", "com", "e", "muito", "muita", "muitos",
        "muitas", "mesmo", "demais", "super", "bem", "bom", "boa", "tudo", "seu", "sua", "seus",
        "suas", "voce", "vc", "voces", "tu", "te", "lhe", "me", "meu", "minha", "isso", "isto",
        "essa", "esse", "foi", "ficou", "esta", "estou", "sou", "que", "ai", "ae", "ne", "so",
        "mais", "vez", "novamente", "pessoal", "gente", "dia", "tarde", "noite", "the", "an",
        "for", "your", "you", "very", "much", "it", "this", "that", "was", "is", "all",
        "really", "too", "my", "lot", "again", "guys", "everyone", "good", "there",
    }
)  # fmt: skip
# What a compliment or a thank-you is about.
_PRAISE_OBJECTS = frozenset(
    {
        "resultado", "resposta", "respostas", "ajuda", "trabalho", "atendimento", "explicacao",
        "retorno", "apoio", "sistema", "assistente", "result", "answer", "answers", "help",
        "work", "support", "explanation", "assistant",
    }
)  # fmt: skip
# Words that ask for something: the message is a question or a request, not a social message.
_REQUEST_WORDS = frozenset(
    {
        "qual", "quais", "quando", "onde", "como", "quem", "quanto", "quanta", "quantos",
        "quantas", "porque", "oque", "explique", "explica", "resuma", "resume",
        "liste", "lista", "mostre", "mostra", "diga", "fale", "informe", "preciso", "quero",
        "gostaria", "pode", "poderia", "consegue", "sabe", "existe", "tem", "what", "when",
        "where", "how", "who", "why", "which", "whose", "explain", "summarize", "list", "tell",
        "need", "want", "could", "would", "can", "does",
    }
)  # fmt: skip
# Requests whose verb is also a social word: "show" praises in Portuguese ("show de bola") and
# asks in English ("show me the contract"). A word must not be in two of these sets.
_REQUEST_PHRASES = ("show me", "show us", "show the", "show all", "show my", "show your")

_NON_WORD = re.compile(r"[^a-z0-9]+")


def _normalize(text: str) -> str:
    """Lower case, no accents, words separated by one space."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    plain = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join(_NON_WORD.sub(" ", plain).split())


def _remove_phrases(text: str, phrases: tuple[str, ...]) -> tuple[str, bool]:
    found = False
    for phrase in sorted(phrases, key=len, reverse=True):
        text, count = re.subn(rf"\b{re.escape(phrase)}\b", " ", text)
        found = found or count > 0
    return text, found


def is_social_message(text: str) -> bool:
    """True when the text is only a greeting, a thank-you, a compliment or a goodbye."""
    normalized = _normalize(text)
    if not normalized or len(normalized.split()) > MAX_WORDS:
        return False
    if any(re.search(rf"\b{re.escape(phrase)}\b", normalized) for phrase in _REQUEST_PHRASES):
        return False
    rest, social_question = _remove_phrases(normalized, _SOCIAL_QUESTIONS)
    if "?" in text and not social_question:
        return False
    rest, found = _remove_phrases(rest, _SOCIAL_PHRASES)
    found = found or social_question
    unknown = 0
    for word in rest.split():
        if word in _REQUEST_WORDS:
            return False
        if word in _SOCIAL_WORDS:
            found = True
        elif word not in _FILLER_WORDS and word not in _PRAISE_OBJECTS:
            unknown += 1
    return found and unknown <= MAX_UNKNOWN_WORDS
