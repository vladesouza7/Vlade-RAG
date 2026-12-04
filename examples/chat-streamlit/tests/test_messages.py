"""User messages for failed ingestion jobs: no server, no Streamlit."""

from __future__ import annotations

from vlade_chat.messages import job_failure_message


def _failed(step: str, code: str, message: str) -> dict[str, object]:
    return {"status": "failed", "error": {"step": step, "code": code, "message": message}}


def test_unreachable_ollama_says_what_to_do() -> None:
    job = _failed(
        "embed",
        "unavailable",
        "ollama is unreachable: ConnectError('All connection attempts failed')",
    )
    text = job_failure_message("barbaazul.pdf", job)
    assert text.startswith(
        "barbaazul.pdf: o processamento parou na etapa de geração dos vetores (embeddings)."
    )
    assert "O Ollama não respondeu." in text
    assert "crie uma base nova com um provedor remoto" in text
    # The original error stays visible for a developer.
    assert "`unavailable: ollama is unreachable: ConnectError(" in text


def test_remote_provider_http_status_gives_the_cause() -> None:
    key = job_failure_message(
        "a.md", _failed("embed", "unavailable", "openrouter returned HTTP 401: x")
    )
    assert "O provedor openrouter recusou a chave de API (HTTP 401)." in key
    credit = job_failure_message(
        "a.md", _failed("embed", "unavailable", "openrouter returned HTTP 402: x")
    )
    assert "sem saldo" in credit
    busy = job_failure_message(
        "a.md", _failed("embed", "unavailable", "coarena returned HTTP 503: x")
    )
    assert "O provedor coarena está com problemas (HTTP 503)." in busy


def test_unreachable_remote_provider_is_not_called_ollama() -> None:
    text = job_failure_message(
        "a.md", _failed("embed", "unavailable", "openrouter is unreachable: ConnectTimeout('')")
    )
    assert "O provedor openrouter não respondeu." in text
    assert "Ollama" not in text


def test_document_without_text_points_to_ocr() -> None:
    text = job_failure_message(
        "scan.pdf", _failed("normalize", "invalid_argument", "The document has no text.")
    )
    assert "na etapa de preparação do texto." in text
    assert "precisa de OCR" in text


def test_unknown_step_and_code_still_give_a_message() -> None:
    text = job_failure_message("a.md", _failed("novo_passo", "internal", "KeyError"))
    assert text.startswith("a.md: o processamento parou. Ocorreu um erro inesperado")
    assert "`internal: KeyError`" in text


def test_backtick_in_detail_does_not_break_the_code_span() -> None:
    text = job_failure_message("a.md", _failed("extract", "invalid_argument", "bad `value`"))
    assert text.endswith("`invalid_argument: bad 'value'`")


def test_job_still_running_and_cancelled_job() -> None:
    running = job_failure_message("a.md", {"status": "running", "error": None})
    assert "ainda não terminou" in running
    cancelled = job_failure_message("a.md", {"status": "cancelled", "error": None})
    assert "foi cancelado" in cancelled
