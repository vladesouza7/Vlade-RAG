"""Streamlit chat to try a Vlade-RAG server: choose a base, send files, ask questions.

Three screens share the sidebar: the chat, the LLM-Wiki of the base (OKF pages) and the
knowledge graph. Run: uv run streamlit run app.py (see README.md).
"""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

import streamlit as st

from vlade_chat.client import FILE_KEY, VladeApiError, VladeClient, file_filter, graph_kb_config
from vlade_chat.markdown import safe_markdown
from vlade_chat.messages import feature_error_message, job_failure_message
from vlade_chat.okf import OKF_EXAMPLE, merge_filters, okf_filter, split_frontmatter
from vlade_chat.slug import SLUG, slugify

st.set_page_config(page_title="Vlade-RAG Chat", page_icon="💬", layout="wide")

UPLOAD_TYPES = ["md", "markdown", "txt", "html", "htm", "pdf", "docx"]
SCREENS = ["Chat", "Wiki", "Grafo"]
GRAPH_MODES = ["padrão da base", "hybrid", "local", "global", "mix", "naive"]


@dataclass(frozen=True, slots=True)
class Setup:
    """What the sidebar chose."""

    client: VladeClient
    base: dict[str, Any]
    screen: str
    filters: dict[str, Any] | None
    can_chat: bool
    top_k: int
    stream: bool

    @property
    def slug(self) -> str:
        return str(self.base["slug"])


# ------------------------------------------------------------------------ state


def _state() -> Any:
    ss = st.session_state
    ss.setdefault("history", {})  # base slug -> list of chat messages
    ss.setdefault("doc_texts", {})  # document id -> normalized text, for citation excerpts
    ss.setdefault("uploader_key", 0)
    ss.setdefault("wiki_ok", {})  # base slug -> the server answers the wiki routes
    ss.setdefault("wiki_flash", {})  # base slug -> message to show after a rerun
    ss.setdefault("wiki_selected", {})  # base slug -> path of the page on screen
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
        ss.wiki_ok = {}  # another server or key: ask again
    return ss.client  # type: ignore[no-any-return]


def _error(exc: VladeApiError) -> None:
    known = feature_error_message(exc)
    if known:
        st.error(known)
    elif exc.status == 0:
        st.error(f"Sem conexão com a API: {exc.detail}")
    else:
        st.error(f"A API respondeu {exc.status} ({exc.code}): {exc.detail}")


def wiki_available(client: VladeClient, ss: Any, base: str) -> bool:
    """True when the server has the LLM-Wiki on. The answer stays in the session."""
    if base not in ss.wiki_ok:
        try:
            client.wiki_pages(base)
            ss.wiki_ok[base] = True
        except VladeApiError:
            ss.wiki_ok[base] = False  # the Wiki screen shows the reason
    return bool(ss.wiki_ok[base])


# ---------------------------------------------------------------------- sidebar


def sidebar(ss: Any) -> Setup | None:
    """Draw the sidebar. Returns the setup when a base is chosen."""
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
        by_slug = {b["slug"]: b for b in bases}
        slugs = list(by_slug)
        names = {b["slug"]: f"{b['name']} ({b['slug']}, {b['document_count']} docs)" for b in bases}
        default = slugs.index(ss.get("selected_base")) if ss.get("selected_base") in slugs else 0
        base = st.selectbox("Base", slugs, index=default, format_func=names.__getitem__)
        ss.selected_base = base
        screen = st.segmented_control("Tela", SCREENS, default="Chat", key="screen") or "Chat"

        st.header("Arquivos")
        upload_files(client, base, ss)
        try:
            docs = client.list_documents(base)
        except VladeApiError as exc:
            _error(exc)
            return None
        files, can_chat = choose_files(docs)
        delete_file(client, base, docs)

        st.header("Opções")
        top_k = st.slider("Trechos no contexto (top_k)", 1, 20, 8)
        stream = st.toggle("Resposta em streaming", value=True)
        okf = okf_filter_form()
        if st.button("Limpar conversa"):
            ss.history[base] = []
            st.rerun()
    return Setup(
        client=client,
        base=by_slug[base],
        screen=screen,
        filters=merge_filters(files, okf),
        can_chat=can_chat,
        top_k=top_k,
        stream=stream,
    )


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
        ss.new_kb_name, ss.new_kb_slug, ss.new_kb_graph = "", "", False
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
    graph = st.checkbox(
        "Ligar o grafo de conhecimento (LightRAG)",
        key="new_kb_graph",
        help=(
            "O modelo de extração lê cada trecho de cada documento e gasta créditos do "
            "provedor. O servidor precisa de VLADE_GRAPH__DATABASE_URL."
        ),
    )
    config = None
    if graph:
        provider = st.text_input(
            "Provedor do modelo de extração",
            os.environ.get("VLADE_CHAT_GRAPH_PROVIDER", "openrouter"),
            key="new_kb_graph_provider",
        )
        model = st.text_input(
            "Modelo de extração",
            os.environ.get("VLADE_CHAT_GRAPH_MODEL", ""),
            key="new_kb_graph_model",
            help="Use um modelo grande (32B ou mais), com contexto de 32k e sem raciocínio.",
        )
        max_tokens = st.number_input(
            "Tokens de saída da extração",
            min_value=256,
            max_value=32768,
            value=int(os.environ.get("VLADE_CHAT_GRAPH_MAX_OUTPUT_TOKENS", "4096")),
            step=1024,
            key="new_kb_graph_tokens",
            help=(
                "Um modelo com raciocínio gasta tokens de saída antes da resposta. "
                "Com um limite baixo, a resposta da extração pode vir vazia."
            ),
        )
        config = graph_kb_config(provider, model, int(max_tokens))
    ready = slug and name and (not graph or (provider.strip() and model.strip()))
    if not st.button("Criar", disabled=not ready):
        return
    if not SLUG.match(slug):
        st.error("Use letras minúsculas, números e hífens no slug, até 63 caracteres.")
        return
    try:
        client.create_knowledge_base(slug, name, config)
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
    with st.expander("Documento OKF (Markdown com frontmatter)"):
        st.caption(
            "Um arquivo Markdown pode começar com um frontmatter OKF v0.2. A API grava os "
            "campos nos metadados dos trechos, com o prefixo okf_, e usa o title como título. "
            "O filtro OKF, em Opções, usa os campos type e status."
        )
        st.code(OKF_EXAMPLE, language="markdown")
        st.download_button(
            "Baixar o exemplo", OKF_EXAMPLE, file_name="exemplo-okf.md", mime="text/markdown"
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
    return False, job_failure_message(file.name, job)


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


def okf_filter_form() -> dict[str, Any] | None:
    """Optional filter on the OKF frontmatter of the documents (fields okf_type, okf_status)."""
    with st.expander("Filtro OKF"):
        st.caption(
            "Com um valor, o chat usa só os trechos de documentos OKF com esse campo. "
            "Um documento sem frontmatter OKF fica fora."
        )
        okf_type = st.text_input("type", placeholder="concept", key="okf_type")
        okf_status = st.text_input("status", placeholder="stable", key="okf_status")
    return okf_filter(okf_type, okf_status)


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


def save_to_wiki(client: VladeClient, ss: Any, base: str, index: int, question: str) -> None:
    """Button that turns the subject of a question into a wiki page (LLM-Wiki, ADR-0033)."""
    with st.popover("Salvar na wiki"):
        st.caption(
            "O modelo da base lê os trechos sobre o tema e escreve uma página OKF com "
            "citações. Uma página com o mesmo nome de arquivo é substituída."
        )
        subject = st.text_input(
            "Tema da página", value=question, key=f"wiki-subject-{base}-{index}"
        )
        if st.button(
            "Gerar a página", key=f"wiki-save-{base}-{index}", disabled=not subject.strip()
        ):
            with st.spinner("Gerando a página..."):
                try:
                    view = client.wiki_synthesize(base, subject.strip())
                except VladeApiError as exc:
                    _error(exc)
                    return
            ss.wiki_selected[base] = view["path"]
            st.success(f"Página {view['path']} salva. Abra a tela Wiki para ler.")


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
            "question": question,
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
    return {
        "role": "assistant",
        "content": text,
        "citations": citations,
        "meta": meta,
        "question": question,
    }


def scope_label(filters: dict[str, Any] | None) -> str:
    if not filters:
        return "todos os arquivos"
    parts = []
    if FILE_KEY in filters:
        parts.append(f"{len(filters[FILE_KEY]['in'])} arquivo(s)")
    okf = [f"{key[4:]} = {value}" for key, value in filters.items() if key.startswith("okf_")]
    if okf:
        parts.append("filtro OKF " + ", ".join(okf))
    return " · ".join(parts)


def chat_screen(setup: Setup, ss: Any) -> None:
    client, base = setup.client, setup.slug
    if not setup.can_chat:
        st.info("Envie arquivos e marque pelo menos um arquivo na barra lateral.")
        return
    st.caption(f"Base **{base}** · usando {safe_markdown(scope_label(setup.filters))}")
    wiki = wiki_available(client, ss, base)

    history = ss.history.setdefault(base, [])
    for index, message in enumerate(history):
        with st.chat_message(message["role"]):
            st.markdown(safe_markdown(message["content"]))
            if message["role"] == "assistant":
                show_details(client, ss, base, message)
                if wiki and message.get("question"):
                    save_to_wiki(client, ss, base, index, message["question"])

    question = st.chat_input("Pergunte sobre os documentos da base")
    if not question:
        return
    history.append({"role": "user", "content": question})
    with st.chat_message("user"):
        st.markdown(safe_markdown(question))
    with st.chat_message("assistant"):
        try:
            reply = answer(client, base, question, setup.filters, setup.top_k, setup.stream)
        except VladeApiError as exc:
            _error(exc)
            return
        show_details(client, ss, base, reply)
        if wiki:
            save_to_wiki(client, ss, base, len(history), question)
    history.append(reply)


# ------------------------------------------------------------------------- wiki


def wiki_screen(setup: Setup, ss: Any) -> None:
    client, base = setup.client, setup.slug
    st.subheader("LLM-Wiki")
    st.caption(
        "Páginas OKF v0.2 que o modelo da base escreve a partir dos documentos, com citações. "
        "As fontes da base não mudam. A wiki fica ao lado delas."
    )
    try:
        pages = client.wiki_pages(base)
    except VladeApiError as exc:
        _error(exc)
        return
    ss.wiki_ok[base] = True
    flash = ss.wiki_flash.pop(base, None)
    if flash:
        st.success(flash)

    with st.expander("Gerar página", expanded=not pages):
        subject = st.text_input("Tema", key=f"wiki-new-subject-{base}")
        new_path = st.text_input(
            "Arquivo (opcional)",
            key=f"wiki-new-path-{base}",
            placeholder="tema.md",
            help="Sem valor, o nome vem do tema.",
        )
        if st.button("Gerar", type="primary", disabled=not subject.strip()):
            with st.spinner("Gerando a página com o modelo da base..."):
                try:
                    view = client.wiki_synthesize(base, subject.strip(), new_path.strip() or None)
                except VladeApiError as exc:
                    _error(exc)
                    return
            ss.wiki_selected[base] = view["path"]
            ss.wiki_flash[base] = f"Página {view['path']} gerada."
            st.rerun()

    if st.button("Verificar a wiki (lint)", disabled=not pages):
        try:
            report = client.wiki_lint(base)
        except VladeApiError as exc:
            _error(exc)
        else:
            summary = f"{report['pages']} página(s), {report['links']} link(s)."
            if report["problems"]:
                problems = "\n".join(f"- {safe_markdown(p)}" for p in report["problems"])
                st.warning(f"{summary}\n\n{problems}")
            else:
                st.success(summary + " Nenhum problema.")

    if not pages:
        st.info("A wiki desta base está vazia. Gere a primeira página acima.")
        return
    by_path = {p["path"]: p for p in pages}
    paths = sorted(by_path)
    chosen = ss.wiki_selected.get(base)
    default = paths.index(chosen) if chosen in paths else 0
    path = st.selectbox(
        "Página",
        paths,
        index=default,
        format_func=lambda p: f"{by_path[p]['title'] or p} ({p})",
    )
    ss.wiki_selected[base] = path
    show_wiki_page(by_path[path])


def show_wiki_page(page: dict[str, Any]) -> None:
    frontmatter, body = split_frontmatter(page["content"])
    st.caption(
        safe_markdown(
            f"Tipo OKF: {page['type']}"
            + (f" · {page['description']}" if page.get("description") else "")
        )
    )
    with st.container(border=True):
        st.markdown(safe_markdown(body))
    with st.expander("Frontmatter OKF (fontes, geração, status)"):
        st.code(frontmatter or "(sem frontmatter)", language="yaml")
    st.download_button(
        "Baixar a página (.md)",
        page["content"],
        file_name=PurePosixPath(page["path"]).name,
        mime="text/markdown",
    )


# ------------------------------------------------------------------------ graph


def graph_screen(setup: Setup) -> None:
    client, base = setup.client, setup.slug
    config = setup.base.get("config") or {}
    graph = config.get("graph") or {}
    retrievers = (config.get("retrieval") or {}).get("retrievers") or []
    st.subheader("Grafo de conhecimento (LightRAG)")
    if graph.get("enabled"):
        in_chat = (
            "O chat usa o grafo nas respostas (retriever graph)."
            if "graph" in retrievers
            else "O chat não usa o grafo nas respostas: a base não tem o retriever graph."
        )
        st.caption(
            safe_markdown(
                f"Grafo ligado nesta base · modelo de extração {graph.get('model')} · "
                f"modo {graph.get('mode')}. {in_chat}"
            )
        )
    else:
        st.warning(
            "O grafo está desligado nesta base. A busca abaixo devolve um erro. O grafo é "
            "ligado na configuração da base (graph.enabled e graph.model), e o servidor "
            "precisa de VLADE_GRAPH__DATABASE_URL."
        )
    query = st.text_input("Pergunta ou termo", key=f"graph-query-{base}")
    mode = st.selectbox("Modo", GRAPH_MODES)
    if not st.button("Buscar no grafo", type="primary", disabled=not query.strip()):
        return
    with st.spinner("Buscando no grafo..."):
        try:
            out = client.graph_search(
                base, query.strip(), mode=None if mode == GRAPH_MODES[0] else mode
            )
        except VladeApiError as exc:
            _error(exc)
            return
    entities, relations, chunks = out["entities"], out["relations"], out["chunks"]
    st.caption(
        f"{len(entities)} entidade(s), {len(relations)} relação(ões), {len(chunks)} trecho(s)."
    )
    if entities:
        st.markdown("**Entidades**")
        st.dataframe(entities, width="stretch", hide_index=True)
    if relations:
        st.markdown("**Relações**")
        st.dataframe(relations, width="stretch", hide_index=True)
    for hit in chunks:
        with st.expander(safe_markdown(f"[{hit['rank']}] {hit['document_title']}")):
            st.caption(safe_markdown(hit["text"][:1200]))


# ------------------------------------------------------------------------- main


def main() -> None:
    ss = _state()
    st.title("💬 Vlade-RAG Chat")
    setup = sidebar(ss)
    if setup is None:
        st.info("Configure a conexão e escolha a base na barra lateral.")
        return
    if setup.screen == "Wiki":
        wiki_screen(setup, ss)
    elif setup.screen == "Grafo":
        graph_screen(setup)
    else:
        chat_screen(setup, ss)


main()
