"""API errors in the words of the user (Portuguese). The API writes its details in English."""

from __future__ import annotations

import re

from docmind.rag import RagError

# The API names the provider that failed (vlade_rag.integrations.external.http), sometimes after
# a prefix such as "LightRAG query failed: ": "<provider> is unreachable: ..." or
# "<provider> returned HTTP <status>: ...".
PROVIDER_FAILURE = re.compile(r"([\w.-]+) (?:is unreachable|returned HTTP (\d{3}))")

WIKI_OFF = (
    "O servidor não tem a LLM-Wiki ligada. Defina VLADE_WIKI__ENABLED=true no .env do servidor e "
    "reinicie a API."
)

# Known errors of the wiki, graph and upload routes: (HTTP status, start of the API detail, text).
FEATURE_ERRORS: list[tuple[int, str, str]] = [
    (404, "This server has no wiki store configured", WIKI_OFF),
    (404, "This server has no OKF codec configured", WIKI_OFF),
    (
        422,
        "No source chunks were found",
        "A pasta não tem trechos sobre este tema. Envie documentos sobre o tema ou escreva o tema "
        "com outras palavras.",
    ),
    (
        422,
        "The knowledge graph is not configured on this server",
        "O servidor não tem o grafo de conhecimento. Defina VLADE_GRAPH__DATABASE_URL no .env do "
        "servidor, crie a base de dados vlade_graph e reinicie a API.",
    ),
    (
        422,
        "The knowledge graph is not enabled for the base",
        "Esta pasta não usa o grafo de conhecimento. O grafo é ligado ao criar a pasta (opção "
        "“Grafo de conhecimento”).",
    ),
]


def feature_error(e: BaseException) -> str | None:
    """Message of a known wiki, graph or upload error. None: the error is not known."""
    if not isinstance(e, RagError):
        return None
    for status, start, message in FEATURE_ERRORS:
        if e.status == status and e.message.startswith(start):
            return message
    if e.status == 503 and "empty wiki page" in e.message:
        return (
            "O modelo devolveu uma página vazia. A página antiga não mudou. Tente de novo ou use "
            "outro modelo de geração na pasta."
        )
    if "No parser is configured" in e.message:
        return (
            "O servidor não lê este tipo de arquivo. Sem os extras lite-parsers ou docling, a API "
            "lê só Markdown, texto e HTML."
        )
    return None


def provider_error(message: str) -> str | None:
    """Message of a failed model provider (LLM or embeddings). None: no provider in the text."""
    m = PROVIDER_FAILURE.search(message)
    if m is None:
        return None
    provider, http = m.group(1), int(m.group(2)) if m.group(2) else None
    if http is None:
        if provider == "ollama":
            return (
                "A pasta usa o Ollama, que roda os modelos no próprio servidor, e ele não "
                "respondeu. Inicie o Ollama ou use uma pasta com um provedor remoto."
            )
        return (
            f"O servidor não conseguiu falar com o provedor {provider}. Verifique a conexão do "
            "servidor com a internet e tente de novo."
        )
    if http in (401, 403):
        return (
            f"O provedor {provider} recusou a chave de API (HTTP {http}). Verifique a chave no "
            ".env do servidor."
        )
    if http == 402:
        return (
            f"A conta do provedor {provider} está sem saldo (HTTP 402). Adicione créditos e "
            "tente de novo."
        )
    if http == 429:
        return (
            f"O provedor {provider} limitou as requisições (HTTP 429). Espere alguns minutos e "
            "tente de novo."
        )
    return (
        f"O provedor de IA {provider} está fora do ar (HTTP {http}). O problema é do provedor. "
        "Espere alguns minutos e tente de novo, ou use uma pasta com outro provedor."
    )


def friendly(e: BaseException) -> str:
    """Plain-language message of an error."""
    known = feature_error(e)
    if known:
        return known
    if isinstance(e, RagError):
        match e.status:
            case 0:
                return (
                    "Não foi possível falar com o servidor. Verifique a conexão e tente novamente."
                )
            case 401:
                return (
                    "A chave de acesso é inválida ou expirou. Confira se foi copiada por completo."
                )
            case 403:
                return "Sua chave de acesso não tem permissão para esta ação."
            case 404:
                return "Não encontrado. O item pode ter sido excluído."
            case 409:
                return "Já existe um item com esse nome. Escolha outro."
            case 413:
                return "O arquivo é grande demais (limite de 50 MB)."
            case 422:
                return f"Algum dado não foi aceito: {e.message}"
            case 429:
                return "Muitas solicitações seguidas. Aguarde um instante e tente de novo."
        if e.status >= 500:
            return provider_error(e.message) or (
                "O servidor não respondeu como esperado. Tente novamente em instantes."
            )
        return e.message
    return str(e) or "Algo deu errado."
