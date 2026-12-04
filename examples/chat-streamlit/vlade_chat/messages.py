"""Messages for the user when the ingestion of a file fails.

The API writes job errors in English, for developers: ``{"step", "code", "message"}``. The chat
tells the user, in Portuguese, what failed, in which step, and what to do next. The original
error stays at the end of the message, so a developer can still read it.
"""

from __future__ import annotations

import re
from typing import Any

from vlade_chat.client import FINAL_JOB_STATUSES, VladeApiError

# Errors of the wiki and graph routes, in the words of the user. Key: (HTTP status, start of the
# English detail that the API writes in vlade_rag.core.application).
_FEATURE_ERRORS = {
    (404, "This server has no wiki store configured"): (
        "O servidor não tem a LLM-Wiki ligada. Defina VLADE_WIKI__ENABLED=true no arquivo .env "
        "do servidor e reinicie a API."
    ),
    (404, "This server has no OKF codec configured"): (
        "O servidor não tem a LLM-Wiki ligada. Defina VLADE_WIKI__ENABLED=true no arquivo .env "
        "do servidor e reinicie a API."
    ),
    (422, "No source chunks were found"): (
        "A base não tem trechos sobre este tema. Envie documentos sobre o tema ou escreva o "
        "tema com outras palavras."
    ),
    (422, "The knowledge graph is not configured on this server"): (
        "O servidor não tem o grafo de conhecimento. Defina VLADE_GRAPH__DATABASE_URL no arquivo "
        ".env do servidor, crie a base de dados vlade_graph e reinicie a API."
    ),
    (422, "The knowledge graph is not enabled for the base"): (
        "Esta base não usa o grafo de conhecimento. O grafo é ligado na configuração da base "
        "(graph.enabled e graph.model)."
    ),
}


def feature_error_message(exc: VladeApiError) -> str | None:
    """The message for a known error of the wiki or graph routes. ``None``: not known."""
    for (status, start), message in _FEATURE_ERRORS.items():
        if exc.status == status and exc.detail.startswith(start):
            return message
    if exc.status == 503 and "empty wiki page" in exc.detail:
        return (
            "O modelo devolveu uma página vazia. A página antiga não mudou. "
            "Tente de novo ou use outro modelo de geração na base."
        )
    return None


# Ingestion steps (vlade_rag.core.application.ingestion), in the words of the user.
STEP_LABELS = {
    "dispatch": "início do processamento",
    "extract": "leitura do arquivo",
    "normalize": "preparação do texto",
    "chunk": "divisão do texto em trechos",
    "embed": "geração dos vetores (embeddings)",
    "index_vectors": "indexação dos vetores",
    "validate_indexes": "verificação dos índices",
    "publish": "publicação do documento",
}

# vlade_rag.integrations.external.http: "<provider> is unreachable: ..." or
# "<provider> returned HTTP <status>: ...".
_PROVIDER = re.compile(r"^(?P<provider>[\w.-]+) (?:is unreachable|returned HTTP (?P<status>\d{3}))")


def job_failure_message(filename: str, job: dict[str, Any]) -> str:
    """The message for a job that did not succeed. Markdown for ``st.error``."""
    status = job.get("status")
    if status not in FINAL_JOB_STATUSES:
        return (
            f"{filename}: o processamento ainda não terminou. "
            "Confira a lista de arquivos em alguns minutos."
        )
    if status == "cancelled":
        return f"{filename}: o processamento foi cancelado. Envie o arquivo de novo."
    error = job.get("error") or {}
    code = str(error.get("code") or "internal")
    detail = str(error.get("message") or "")
    step = STEP_LABELS.get(str(error.get("step") or ""))
    where = f" na etapa de {step}" if step else ""
    text = f"{filename}: o processamento parou{where}. {_explain(code, detail)}"
    if detail:
        # A code span: the browser shows the text as is, with no link and no image.
        text += f"\n\nDetalhe técnico: `{code}: {detail.replace('`', chr(39))}`"
    return text


def _explain(code: str, detail: str) -> str:
    """What happened and what to do, for one error code of the API."""
    match = _PROVIDER.match(detail)
    provider = match.group("provider") if match else None
    http = int(match.group("status")) if match and match.group("status") else None
    if code == "unavailable":
        if provider == "ollama" and http is None:
            return (
                "A base usa o Ollama, que roda os modelos no próprio servidor. "
                "O Ollama não respondeu. Inicie o Ollama ou crie uma base nova "
                "com um provedor remoto, por exemplo o OpenRouter."
            )
        if http in (401, 403):
            return (
                f"O provedor {provider} recusou a chave de API (HTTP {http}). "
                "Verifique a chave no arquivo .env do servidor."
            )
        if http == 402:
            return (
                f"A conta do provedor {provider} está sem saldo (HTTP 402). "
                "Adicione créditos e envie o arquivo de novo."
            )
        if http == 429:
            return (
                f"O provedor {provider} limitou as requisições (HTTP 429). "
                "Espere alguns minutos e envie o arquivo de novo."
            )
        if http is not None:
            return (
                f"O provedor {provider} está com problemas (HTTP {http}). "
                "Espere alguns minutos e envie o arquivo de novo."
            )
        if provider:
            return (
                f"O provedor {provider} não respondeu. "
                "Verifique a conexão do servidor com a internet e envie o arquivo de novo."
            )
        return "Um serviço externo não respondeu. Espere alguns minutos e envie o arquivo de novo."
    if code == "invalid_argument":
        if "no text" in detail.lower():
            return (
                "O arquivo não tem texto que o sistema consiga ler. "
                "Um PDF digitalizado tem só imagens e precisa de OCR (extra docling na API)."
            )
        if provider:
            return (
                f"O provedor {provider} recusou o pedido (HTTP {http}). "
                "Verifique o nome do modelo na configuração da base."
            )
        return "O arquivo ou a configuração da base tem um problema. Leia o detalhe técnico."
    if code == "rate_limited":
        return "O limite de requisições acabou. Espere um minuto e envie o arquivo de novo."
    if code == "quota_exceeded":
        return "A cota do tenant acabou. Fale com o administrador do servidor."
    if code in ("forbidden", "unauthenticated"):
        return "A sua chave de API não tem permissão para esta ação."
    if code == "conflict":
        return "A base mudou durante o processamento. Envie o arquivo de novo."
    return "Ocorreu um erro inesperado no servidor. Leia os logs da API."
