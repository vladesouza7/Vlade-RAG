"""Streamlit chat to try a Vlade-RAG server: choose a base, send files, ask questions.

Run: uv run streamlit run app.py (see README.md).
"""

from __future__ import annotations

import os
import uuid
from typing import Any

import streamlit as st

from vlade_chat.client import FILE_KEY, VladeApiError, VladeClient, file_filter
from vlade_chat.markdown import safe_markdown
from vlade_chat.slug import SLUG, slugify

st.set_page_config(page_title="Vlade-RAG Chat", page_icon="💬", layout="wide")

UPLOAD_TYPES = ["md", "markdown", "txt", "html", "htm", "pdf", "docx"]


# ------------------------------------------------------------------------ state


def _state() -> Any:
    ss = st.session_state
    ss.setdefault("history", {})  # base slug -> list of chat messages
    ss.setdefault("doc_texts", {})  # document id -> normalized text, for citation excerpts
    ss.setdefault("uploader_key", 0)
    return ss


def _client(url: str, key: str) -> VladeClient | None:
    if not url or not key:
        return None
    ss = st.session_state
    if ss.get("client_conf") != (url, key):
        if ss.get("client") is not None:
            ss.client.close()
        ss.client = VladeClient(url, key)
        ss.client_conf = (url, key)
    return ss.client  # type: ignore[no-any-return]


def _error(exc: VladeApiError) -> None:
    if exc.status == 0:
        st.error(f"Sem conexão com a API: {exc.detail}")
    else:
        st.error(f"A API respondeu {exc.status} ({exc.code}): {exc.detail}")


# ---------------------------------------------------------------------- sidebar


def sidebar(ss: Any) -> tuple[VladeClient, str, dict[str, Any] | None, int, bool] | None:
    """Draw the sidebar. Returns (client, base, filter, top_k, stream) when the chat can run."""
    with st.sidebar:
        st.header("Conexão")
        url = st.text_input(
            "URL da API", os.environ.get("VLADE_CHAT_API_URL", "http://localhost:8000")
        )
        key = st.text_input(
            "Chave de API", os.environ.get("VLADE_CHAT_API_KEY", ""), type="password"
        )
        client = _client(url, key)
        if client is None:
            st.info("Informe a URL e a chave de API.")
            return None
        if not client.ready():
            st.error("A API não responde em /health/ready.")
            return None
        try:
            bases = client.list_knowledge_bases()
        except VladeApiError as exc:
            _error(exc)
            return None
        st.success("API conectada.")

        st.header("Base de conhecimento")
        with st.expander("Criar base"):
            create_base_form(client, ss)
        if not bases:
            st.info("Crie uma base para começar.")
            return None
        slugs = [b["slug"] for b in bases]
        names = {b["slug"]: f"{b['name']} ({b['slug']}, {b['document_count']} docs)" for b in bases}
        default = slugs.index(ss.get("selected_base")) if ss.get("selected_base") in slugs else 0
        base = st.selectbox("Base", slugs, index=default, format_func=names.__getitem__)
        ss.selected_base = base

        st.header("Arquivos")
        upload_files(client, base, ss)
        try:
            docs = client.list_documents(base)
        except VladeApiError as exc:
            _error(exc)
            return None
        filters, can_chat = choose_files(docs)
        delete_file(client, base, docs)

        st.header("Opções")
        top_k = st.slider("Trechos no contexto (top_k)", 1, 20, 8)
        stream = st.toggle("Resposta em streaming", value=True)
        if st.button("Limpar conversa"):
            ss.history[base] = []
            st.rerun()
    if not can_chat:
        return None
    return client, base, filters, top_k, stream


def _name_changed() -> None:
    """Fill the slug from the name, unless the user edited the slug by hand."""
    ss = st.session_state
    if not ss.slug_edited:
        ss.new_kb_slug = slugify(ss.new_kb_name)


def _slug_changed() -> None:
    ss = st.session_state
    # Back to the generated value (or empty): follow the name again.
    ss.slug_edited = ss.new_kb_slug not in ("", slugify(ss.new_kb_name))


def create_base_form(client: VladeClient, ss: Any) -> None:
    if ss.pop("reset_new_kb", False):  # widget values change only before the widgets run
        ss.new_kb_name, ss.new_kb_slug = "", ""
    ss.setdefault("slug_edited", False)
    name = st.text_input(
        "Nome", placeholder="Minha base", key="new_kb_name", on_change=_name_changed
    )
    slug = st.text_input(
        "Slug",
        placeholder="minha-base",
        key="new_kb_slug",
        on_change=_slug_changed,
        help="Preenchido a partir do nome. Você pode editar.",
    )
    if not st.button("Criar", disabled=not (slug and name)):
        return
    if not SLUG.match(slug):
        st.error("Use letras minúsculas, números e hífens no slug, até 63 caracteres.")
        return
    try:
        client.create_knowledge_base(slug, name)
    except VladeApiError as exc:
        _error(exc)
        return
    ss.selected_base = slug
    ss.reset_new_kb, ss.slug_edited = True, False
    st.rerun()


def upload_files(client: VladeClient, base: str, ss: Any) -> None:
    files = st.file_uploader(
        "Enviar arquivos",
        type=UPLOAD_TYPES,
        accept_multiple_files=True,
        key=f"uploader-{ss.uploader_key}",
    )
    if files and st.button(f"Enviar {len(files)} arquivo(s)", type="primary"):
        # Keep the result in the session: st.rerun() below clears what this run drew.
        ss.upload_report = (base, [send_file(client, base, file) for file in files])
        ss.uploader_key += 1  # empty the uploader for the next files
        st.rerun()
    elif files:
        st.caption("Clique no botão para enviar os arquivos escolhidos.")
    report_base, report = ss.get("upload_report", (None, []))
    for ok, message in report if report_base == base else []:
        (st.success if ok else st.error)(message)


def send_file(client: VladeClient, base: str, file: Any) -> tuple[bool, str]:
    """Send one file and wait for its ingestion. Returns (ok, message for the user)."""
    with st.status(f"{file.name}: enviando", expanded=False) as status:
        try:
            sent = client.upload(base, file.name, file.getvalue(), file.type, uuid.uuid4().hex)
            if sent["skipped"]:
                return True, f"{file.name}: sem mudança, a base já tem este conteúdo."
            status.update(label=f"{file.name}: processando")
            job = client.wait_job(sent["job"]["id"])
        except VladeApiError as exc:
            if "No parser is configured" in exc.detail:
                return False, (
                    f"{file.name}: a API não tem parser para este tipo de arquivo "
                    f"({exc.detail}). Sem os extras lite-parsers ou docling, a API lê só "
                    "Markdown, texto e HTML."
                )
            return False, f"{file.name}: a API respondeu {exc.status} ({exc.code}): {exc.detail}"
    if job["status"] == "succeeded":
        return True, f"{file.name}: pronto."
    error = (job.get("error") or {}).get("message") or "o job não terminou no tempo de espera."
    return False, f"{file.name}: {job['status']}, {error}"


def choose_files(docs: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, bool]:
    """Multiselect of the files the chat uses. Returns (filter, chat allowed)."""
    if not docs:
        st.info("A base não tem arquivos. Envie um arquivo para começar o chat.")
        return None, False
    chat_docs = {d["metadata"][FILE_KEY]: d for d in docs if FILE_KEY in d["metadata"]}
    others = [d for d in docs if FILE_KEY not in d["metadata"]]

    def label(file_id: str) -> str:
        doc = chat_docs[file_id]
        status = doc["status"] or "sem versão"
        return doc["title"] if status == "published" else f"{doc['title']} ({status})"

    selected: list[str] = []
    if chat_docs:
        selected = st.multiselect(
            "Usar no chat",
            list(chat_docs),
            default=list(chat_docs),
            format_func=label,
        )
    if others:
        titles = safe_markdown(", ".join(d["title"] for d in others[:10]))
        more = f" e mais {len(others) - 10}" if len(others) > 10 else ""
        st.caption(
            f"{len(others)} arquivo(s) enviados fora do chat: {titles}{more}. "
            "Eles entram nas respostas só quando todos os arquivos acima estão marcados."
        )
    if chat_docs and not selected:
        st.warning("Marque pelo menos um arquivo.")
        return None, False
    return file_filter(selected, list(chat_docs)), True


def delete_file(client: VladeClient, base: str, docs: list[dict[str, Any]]) -> None:
    if not docs:
        return
    with st.expander("Apagar arquivo"):
        by_id = {d["id"]: d["title"] for d in docs}
        doc_id = st.selectbox("Arquivo", list(by_id), format_func=by_id.__getitem__)
        sure = st.checkbox("Confirmo a exclusão. Não dá para desfazer.")
        if st.button("Apagar", disabled=not sure, type="primary"):
            try:
                client.delete_document(base, doc_id)
                st.rerun()
            except VladeApiError as exc:
                _error(exc)


# ------------------------------------------------------------------------- chat


def excerpt(client: VladeClient, ss: Any, base: str, citation: dict[str, Any]) -> str | None:
    doc_id = str(citation["document_id"])
    if doc_id not in ss.doc_texts:
        try:
            ss.doc_texts[doc_id] = client.document_text(base, doc_id)
        except VladeApiError:
            ss.doc_texts[doc_id] = None
    text = ss.doc_texts[doc_id]
    if not text or citation["end_offset"] > len(text):
        return None
    return str(text[citation["start_offset"] : citation["end_offset"]]).strip()


def show_details(client: VladeClient, ss: Any, base: str, message: dict[str, Any]) -> None:
    citations = message.get("citations") or []
    meta = message.get("meta") or {}
    if citations:
        with st.expander(f"Fontes ({len(citations)})"):
            for c in citations:
                page = f", página {c['page']}" if c.get("page") else ""
                title = safe_markdown(f"[{c['index']}] {c['document_title']}")
                st.markdown(f"**{title}**{page}")
                text = excerpt(client, ss, base, c)
                if text:
                    st.caption(safe_markdown(text[:1200]))
    if meta:
        usage = meta.get("usage") or {}
        grounded = "com fontes" if meta.get("grounded") else "sem fontes"
        st.caption(
            f"Modelo: {meta.get('model')} · {grounded} · "
            f"tokens: {usage.get('input_tokens', '?')} entrada, "
            f"{usage.get('output_tokens', '?')} saída"
        )


def answer(
    client: VladeClient,
    base: str,
    question: str,
    filters: dict[str, Any] | None,
    top_k: int,
    stream: bool,
) -> dict[str, Any]:
    """Ask the API and draw the answer. Returns the assistant message for the history."""
    if not stream:
        with st.spinner("Pensando..."):
            out = client.query(base, question, filters=filters, top_k=top_k)
        st.markdown(safe_markdown(out["answer"]))
        meta = {k: v for k, v in out.items() if k not in ("answer", "citations")}
        return {
            "role": "assistant",
            "content": out["answer"],
            "citations": out["citations"],
            "meta": meta,
        }

    placeholder = st.empty()
    text, citations, meta = "", [], {}
    for event in client.query_stream(base, question, filters=filters, top_k=top_k):
        if event.name == "delta":
            text += event.data["text"]
            placeholder.markdown(safe_markdown(text) + "▌")
        elif event.name == "replace":
            text = event.data["text"]
        elif event.name == "citations":
            citations = event.data
        elif event.name == "done":
            meta = event.data
            text = meta.pop("answer", text) or text
        elif event.name == "error":
            raise VladeApiError(0, event.data.get("code", "error"), event.data.get("message", ""))
    placeholder.markdown(safe_markdown(text))
    return {"role": "assistant", "content": text, "citations": citations, "meta": meta}


def main() -> None:
    ss = _state()
    st.title("💬 Vlade-RAG Chat")
    ready = sidebar(ss)
    if ready is None:
        st.info("Configure a conexão, escolha a base e envie arquivos na barra lateral.")
        return
    client, base, filters, top_k, stream = ready
    scope = "todos os arquivos" if filters is None else f"{len(filters[FILE_KEY]['in'])} arquivo(s)"
    st.caption(f"Base **{base}** · usando {scope}")

    history = ss.history.setdefault(base, [])
    for message in history:
        with st.chat_message(message["role"]):
            st.markdown(safe_markdown(message["content"]))
            if message["role"] == "assistant":
                show_details(client, ss, base, message)

    question = st.chat_input("Pergunte sobre os documentos da base")
    if not question:
        return
    history.append({"role": "user", "content": question})
    with st.chat_message("user"):
        st.markdown(safe_markdown(question))
    with st.chat_message("assistant"):
        try:
            reply = answer(client, base, question, filters, top_k, stream)
        except VladeApiError as exc:
            _error(exc)
            return
        show_details(client, ss, base, reply)
    history.append(reply)


main()
