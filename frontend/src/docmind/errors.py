"""API errors in the words of the user (Portuguese). The API writes its details in English."""

from __future__ import annotations

from docmind.rag import RagError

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
            return "O servidor não respondeu como esperado. Tente novamente em instantes."
        return e.message
    return str(e) or "Algo deu errado."
