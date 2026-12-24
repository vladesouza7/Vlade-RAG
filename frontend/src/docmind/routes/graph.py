"""Screen "graph" of a folder: the knowledge graph of Vlade-RAG (LightRAG, ADR-0032). Entities,
relations and the chunks that support them.

Routes:

- ``GET /f/{slug}/graph?q=<text>&mode=<mode>``: the screen; with ``q``, the search result. The
  server computes the layout (``docmind.graph_layout``) and draws the SVG; static/js/graph.js
  only handles selection, hover and dimming. The search form swaps ``#graph-results``.
- ``GET /f/{slug}/graph/reindex``: the preview of a rebuild (admin), as a modal for ``#modal``.
- ``POST /f/{slug}/graph/reindex``: start the rebuild: one graph job per document. The answer
  triggers ``graph-reindex`` ({slug, ids}); graph.js keeps the job ids in this browser.
- ``POST /f/{slug}/graph/jobs``: the progress card of a list of graph jobs (it polls itself
  while a job runs).
- ``GET /f/{slug}/graph/enable``: the modal "turn on the graph" (admin), with the cost of the
  build. ``POST`` stores the settings (ADR-0039 of Vlade-RAG) and goes back to the screen with
  ``?jobs=<ids>``, so the progress card follows the build.
- ``POST /f/{slug}/graph/chat``: add the graph to the chat of a folder whose graph is on.
"""

from __future__ import annotations

import asyncio
import json
import re
import unicodedata
from collections import defaultdict
from typing import Annotated, Any
from urllib.parse import quote

from fastapi import APIRouter, Form, Query, Request
from starlette.responses import HTMLResponse, Response

from docmind.config import Config
from docmind.errors import friendly
from docmind.formatting import number, plural
from docmind.graph_layout import layout, short
from docmind.rag import JSON, Rag, RagError
from docmind.web import (
    config,
    folder_page,
    graph_defaults,
    rag_for,
    redirect,
    render,
    render_folder_page,
    toast,
)

router = APIRouter()

MODES = [
    {"value": "", "label": "Modo da pasta", "hint": "Usa o modo configurado na pasta"},
    {"value": "hybrid", "label": "Híbrido", "hint": "Entidades próximas e temas gerais"},
    {"value": "local", "label": "Local", "hint": "Entidades e vizinhos diretos"},
    {"value": "global", "label": "Global", "hint": "Relações e temas da pasta inteira"},
    {"value": "mix", "label": "Misto", "hint": "Grafo somado à busca por vetores"},
    {"value": "naive", "label": "Simples", "hint": "Só trechos, sem o grafo"},
]
MODE_VALUES = {m["value"] for m in MODES} - {""}

# Color of each entity type: one of the 8 colors of the categorical palette (tokens --graph-1 to
# --graph-8, with their own shades in the light and dark themes). The color follows the type,
# never the order in the result. Rare types and "other" are gray. Portuguese and English names.
TYPE_SLOT = {
    "pessoa": 1,
    "person": 1,
    "criatura": 2,
    "creature": 2,
    "organizacao": 3,
    "organization": 3,
    "local": 4,
    "location": 4,
    "conceito": 5,
    "concept": 5,
    "artefato": 6,
    "artifact": 6,
    "conteudo": 7,
    "content": 7,
    "evento": 8,
    "event": 8,
}

# LightRAG joins with "<SEP>" the descriptions that one entity or relation gets from different
# chunks.
SEP = "<SEP>"
HIT_CHARS = 1200
MAX_JOBS = 500
JOB_ID = re.compile(r"[0-9A-Fa-f-]{8,64}")
FINAL_JOB = {"succeeded", "failed", "cancelled"}


def slot_of(type_: str | None) -> int:
    """Position of the type in the palette (1 to 8), without accents or case; 0 = gray."""
    plain = "".join(
        c for c in unicodedata.normalize("NFD", type_ or "") if not 0x300 <= ord(c) <= 0x36F
    )
    return TYPE_SLOT.get(plain.lower(), 0)


def color_of(type_: str | None) -> str:
    slot = slot_of(type_)
    return f"var(--graph-{slot})" if slot else "var(--graph-other)"


def description_parts(text: str | None) -> list[str]:
    """The descriptions apart, trimmed, without empty or repeated ones."""
    parts = (p.strip() for p in (text or "").split(SEP))
    return list(dict.fromkeys(p for p in parts if p))


def weight_text(w: float | None) -> str:
    """1.5 -> '1,5'; 2.0 -> '2'; at most 2 decimals (toLocaleString pt-BR)."""
    value = round(float(w or 0), 2)
    if value.is_integer():
        return number(int(value))
    whole, _, frac = f"{value:.2f}".partition(".")
    return f"{number(int(whole))},{frac.rstrip('0')}"


def clean_text(text: str) -> str:
    """Replace the list markers of PDFs (private use characters) with '•'."""
    return re.sub("[-]", "•", text)


def _coord(v: float) -> float:
    return round(v, 2)


def drawing(entities: list[JSON], relations: list[JSON]) -> dict[str, Any] | None:
    """The SVG of the result: nodes, edges, legend and the detail of each node. None: no nodes."""
    lay = layout(entities, relations)
    if not lay.nodes:
        return None
    pos = {v.id: v for v in lay.nodes}
    max_w = max([1.0, *(float(r.get("weight") or 1) for r in relations)])
    edges = []
    by_node: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in relations:
        a, b = pos[str(r["source"])], pos[str(r["target"])]
        keywords = str(r.get("keywords") or "")
        edges.append(
            {
                "source": a.id,
                "target": b.id,
                "x1": _coord(a.x),
                "y1": _coord(a.y),
                "x2": _coord(b.x),
                "y2": _coord(b.y),
                "width": round(1 + 2.5 * (float(r.get("weight") or 1) / max_w), 2),
                "title": f"{a.id} → {b.id}{': ' + keywords if keywords else ''}",
            }
        )
        parts = description_parts(r.get("description"))
        by_node[a.id].append({"arrow": f"→ {b.id}", "keywords": keywords, "parts": parts})
        if b.id != a.id:
            by_node[b.id].append({"arrow": f"← {a.id}", "keywords": keywords, "parts": parts})
    nodes = [
        {
            "id": v.id,
            "type": v.type,
            "x": _coord(v.x),
            "y": _coord(v.y),
            "r": v.r,
            "label_y": v.r + 13,
            "label": short(v.id),
            "color": color_of(v.type),
            "parts": description_parts(v.description),
            "relations": by_node.get(v.id, []),
        }
        for v in lay.nodes
    ]
    types = list(dict.fromkeys(v.type for v in lay.nodes if v.type))
    # Legend in the order of the palette; the gray types share one item.
    colored = sorted((t for t in types if slot_of(t)), key=slot_of)
    return {
        "width": lay.width,
        "height": _coord(lay.height),
        "nodes": nodes,
        "edges": edges,
        "links": [[e["source"], e["target"]] for e in edges],
        "legend": [{"type": t, "color": color_of(t)} for t in colored],
        "gray": [t for t in types if not slot_of(t)],
    }


def result_view(result: JSON) -> dict[str, Any]:
    entities = list(result.get("entities") or [])
    relations = list(result.get("relations") or [])
    hits = []
    for h in result.get("chunks") or []:
        text = str(h.get("text") or "")
        text = f"{text[:HIT_CHARS]}…" if len(text) > HIT_CHARS else text
        hits.append({**h, "text": clean_text(text)})
    return {
        "entities": [
            {
                **e,
                "color": color_of(e.get("type")),
                "parts": description_parts(e.get("description")),
            }
            for e in entities
        ],
        "relations": [
            {
                **r,
                "parts": description_parts(r.get("description")),
                "weight_text": weight_text(r.get("weight")),
            }
            for r in relations
        ],
        "hits": hits,
    }


def graph_settings(kb: JSON | None) -> dict[str, Any]:
    config = (kb or {}).get("config") or {}
    graph = config.get("graph") or {}
    retrievers = (config.get("retrieval") or {}).get("retrievers") or []
    return {
        "enabled": bool(graph.get("enabled")),
        "provider": graph.get("provider"),
        "model": graph.get("model"),
        "tokens": graph.get("max_output_tokens"),
        "mode": graph.get("mode"),
        "in_chat": "graph" in retrievers,
    }


def job_ids(text: str) -> list[str]:
    """The valid job ids of a comma-separated list, at most MAX_JOBS."""
    return [i.strip() for i in text.split(",") if JOB_ID.fullmatch(i.strip())][:MAX_JOBS]


@router.get("/f/{slug}/graph")
async def graph_screen(
    request: Request,
    slug: str,
    q: Annotated[str, Query()] = "",
    mode: Annotated[str, Query()] = "",
    jobs: Annotated[str, Query()] = "",
) -> Response:
    """``jobs``: the graph jobs that "turn on the graph" just created. graph.js keeps them in
    this browser, like the jobs of a rebuild, and removes the parameter from the address."""
    ctx = await folder_page(request, slug, "graph")
    if isinstance(ctx, Response):
        return ctx
    q = q.strip()
    mode = mode if mode in MODE_VALUES else ""
    result: dict[str, Any] | None = None
    draw: dict[str, Any] | None = None
    error: str | None = None
    if q and ctx.kb is not None:
        try:
            out = await ctx.rag.graph_search(slug, q, mode or None, None)
        except RagError as e:
            if e.status == 401:
                raise
            error = friendly(e)
        else:
            result = result_view(out)
            # The layout of 100 nodes takes about a second: keep the event loop free.
            draw = await asyncio.to_thread(drawing, out.get("entities") or [], result["relations"])
    return render_folder_page(
        ctx,
        "graph/page.html",
        graph=graph_settings(ctx.kb),
        q=q,
        mode=mode,
        modes=MODES,
        mode_label=next(m["label"] for m in MODES if m["value"] == mode),
        result=result,
        drawing=draw,
        search_error=error,
        started=job_ids(jobs) if jobs else None,
    )


# ---------------------------------------------------------------------- turn the graph on


def _enable_values(cfg: Config, graph: dict[str, Any]) -> dict[str, Any]:
    """Initial values of the form: the settings of the folder, then the DocMind defaults."""
    defaults = graph_defaults(cfg)
    return {
        "provider": graph.get("provider") or defaults["provider"],
        "model": graph.get("model") or defaults["model"],
        "tokens": graph.get("tokens") or defaults["tokens"],
    }


@router.get("/f/{slug}/graph/enable")
async def enable_form(request: Request, slug: str) -> Response:
    """The modal "turn on the graph" (admin): the extraction model and the cost of the build."""
    rag = rag_for(request)
    try:
        kb = await rag.get_kb(slug)
    except RagError as e:
        if e.status == 401:
            raise
        return render(request, "partials/error.html", {"message": friendly(e)}, status_code=400)
    graph = graph_settings(kb)
    values = _enable_values(config(request), graph)
    preview: JSON | None = None
    if values["model"]:
        settings = {"provider": values["provider"], "model": values["model"], "use_in_chat": True}
        try:
            preview = await rag.graph_enable(slug, settings, confirm=False)
        except RagError as e:
            if e.status == 401:
                raise
            # Without the graph on the server, or without permission, the form cannot work. An
            # invalid default model only hides the cost: the person types another model.
            if e.status == 403 or "not configured" in e.message:
                return render(
                    request, "partials/error.html", {"message": friendly(e)}, status_code=400
                )
    return render(
        request,
        "graph/enable_modal.html",
        {"slug": slug, "values": values, "preview": preview, "graph": graph},
    )


@router.post("/f/{slug}/graph/enable")
async def enable(
    request: Request,
    slug: str,
    provider: Annotated[str, Form()] = "",
    model: Annotated[str, Form()] = "",
    tokens: Annotated[str, Form()] = "",
    in_chat: Annotated[str, Form()] = "",
) -> Response:
    """Store the graph settings and start the build. The answer goes back to the graph screen
    with the new jobs, so the progress card follows them."""
    rag = rag_for(request)
    try:
        max_tokens = int(tokens or 0) or None
    except ValueError:
        max_tokens = None
    error: str | None = None
    if not provider.strip() or not model.strip():
        error = "Informe o provedor e o modelo de extração do grafo."
    elif max_tokens is not None and not 256 <= max_tokens <= 32768:
        error = "Os tokens de saída devem ficar entre 256 e 32.768."
    if error:
        return render(request, "partials/error.html", {"message": error}, status_code=400)
    settings: JSON = {
        "provider": provider.strip(),
        "model": model.strip(),
        "use_in_chat": bool(in_chat),
    }
    if max_tokens:
        settings["max_output_tokens"] = max_tokens
    try:
        out = await rag.graph_enable(slug, settings, confirm=True)
    except RagError as e:
        if e.status == 401:
            raise
        return render(request, "partials/error.html", {"message": friendly(e)}, status_code=400)
    ids = [str(i) for i in out.get("job_ids") or []]
    url = f"/f/{quote(slug, safe='')}/graph"
    if ids:
        url += "?jobs=" + ",".join(ids)
    jobs = plural(int(out.get("jobs") or 0), "tarefa criada", "tarefas criadas")
    text = f"Grafo ligado: {jobs}." if out.get("build") else "Grafo ligado."
    return redirect(request, url, toast_kind="success", toast_text=text)


@router.post("/f/{slug}/graph/chat")
async def use_in_chat(request: Request, slug: str) -> Response:
    """Add the graph to the answers of the chat of a folder whose graph is on. No extraction."""
    rag = rag_for(request)
    try:
        await rag.graph_enable(slug, {"use_in_chat": True, "build": False}, confirm=True)
    except RagError as e:
        if e.status == 401:
            raise
        return render(request, "partials/error.html", {"message": friendly(e)}, status_code=400)
    return redirect(
        request,
        f"/f/{quote(slug, safe='')}/graph",
        toast_kind="success",
        toast_text="O chat desta pasta agora usa o grafo nas respostas.",
    )


# ---------------------------------------------------------------------- rebuild


@router.get("/f/{slug}/graph/reindex")
async def reindex_preview(request: Request, slug: str) -> Response:
    rag = rag_for(request)
    try:
        preview = await rag.graph_reindex(slug, confirm=False)
    except RagError as e:
        if e.status == 401:
            raise
        # htmx does not swap a 4xx answer: static/js/app.js shows the message as a toast.
        return render(request, "partials/error.html", {"message": friendly(e)}, status_code=400)
    return render(request, "graph/reindex_modal.html", {"slug": slug, "preview": preview})


@router.post("/f/{slug}/graph/reindex")
async def reindex(request: Request, slug: str) -> Response:
    rag = rag_for(request)
    try:
        out = await rag.graph_reindex(slug, confirm=True)
    except RagError as e:
        if e.status == 401:
            raise
        return render(request, "partials/error.html", {"message": friendly(e)}, status_code=400)
    ids = [str(i) for i in out.get("job_ids") or []]
    response = Response(status_code=204)
    response.headers["HX-Trigger"] = json.dumps(
        {"closeModal": None, "graph-reindex": {"slug": slug, "ids": ids}}
    )
    jobs = plural(int(out.get("jobs") or 0), "tarefa criada", "tarefas criadas")
    return toast(response, "success", f"Remontagem iniciada: {jobs}.")


# ---------------------------------------------------------------------- jobs

STEP_LABELS = {
    "dispatch": "início do processamento",
    "extract": "leitura do arquivo",
    "normalize": "preparação do texto",
    "chunk": "divisão do texto em trechos",
    "embed": "geração dos vetores (embeddings)",
    "index_vectors": "indexação dos vetores",
    "validate_indexes": "verificação dos índices",
    "publish": "publicação do documento",
    "graph_index": "extração do grafo de conhecimento",
}
# vlade_rag.integrations.external.http: "<provider> is unreachable: ..." or
# "<provider> returned HTTP <status>: ...".
PROVIDER = re.compile(r"([\w.-]+) (?:is unreachable|returned HTTP (\d{3}))")


def job_failure(job: JSON) -> dict[str, str | None] | None:
    """Explain a job that did not succeed (port of jobFailure of DocMind). None: it succeeded
    or still runs."""
    status = job.get("status")
    if status == "cancelled":
        return {
            "message": "O processamento foi cancelado. Envie o arquivo de novo.",
            "technical": None,
        }
    if status != "failed":
        return None
    error = job.get("error") or next(
        (s["error"] for s in job.get("steps") or [] if s.get("error")), {}
    )
    code = str(error.get("code") or "internal")
    detail = str(error.get("message") or error.get("detail") or "")
    step = STEP_LABELS.get(str(error.get("step") or ""))
    where = f" na etapa de {step}" if step else ""
    return {
        "message": f"O processamento parou{where}. {_explain(code, detail)}",
        "technical": f"{code}: {detail}" if detail else None,
    }


def _explain(code: str, detail: str) -> str:
    m = PROVIDER.match(detail)
    provider = m.group(1) if m else None
    http = int(m.group(2)) if m and m.group(2) else None
    if code == "unavailable":
        if provider == "ollama" and http is None:
            return (
                "A pasta usa o Ollama, que roda os modelos no próprio servidor, e ele não "
                "respondeu. Inicie o Ollama ou crie uma pasta com um provedor remoto, como o "
                "OpenRouter."
            )
        if http in (401, 403):
            return (
                f"O provedor {provider} recusou a chave de API (HTTP {http}). Verifique a chave "
                "no .env do servidor."
            )
        if http == 402:
            return (
                f"A conta do provedor {provider} está sem saldo (HTTP 402). Adicione créditos e "
                "envie o arquivo de novo."
            )
        if http == 429:
            return (
                f"O provedor {provider} limitou as requisições (HTTP 429). Espere alguns minutos "
                "e envie o arquivo de novo."
            )
        if http is not None:
            return (
                f"O provedor {provider} está com problemas (HTTP {http}). Espere alguns minutos e "
                "envie o arquivo de novo."
            )
        if provider:
            return (
                f"O provedor {provider} não respondeu. Verifique a conexão do servidor com a "
                "internet e envie o arquivo de novo."
            )
        return "Um serviço externo não respondeu. Espere alguns minutos e envie o arquivo de novo."
    if code == "invalid_argument":
        if "no text" in detail.lower():
            return (
                "O arquivo não tem texto que o sistema consiga ler. Um PDF digitalizado tem só "
                "imagens e precisa de OCR (extra docling na API)."
            )
        if provider:
            return (
                f"O provedor {provider} recusou o pedido (HTTP {http}). Verifique o nome do "
                "modelo na configuração da pasta."
            )
        return "O arquivo ou a configuração da pasta tem um problema. Veja o detalhe técnico."
    if code == "rate_limited":
        return "O limite de requisições acabou. Espere um minuto e envie o arquivo de novo."
    if code == "quota_exceeded":
        return "A cota do servidor acabou. Fale com o administrador."
    if code in ("forbidden", "unauthenticated"):
        return "Sua chave de acesso não tem permissão para esta ação."
    if code == "conflict":
        return "A pasta mudou durante o processamento. Envie o arquivo de novo."
    return "Ocorreu um erro inesperado no servidor. Veja os logs da API."


async def _jobs(rag: Rag, ids: list[str]) -> list[JSON | None]:
    """The jobs, at most 8 requests at a time. A job the API does not give back is None."""
    gate = asyncio.Semaphore(8)

    async def one(job_id: str) -> JSON | None:
        async with gate:
            try:
                return await rag.get_job(job_id)
            except RagError as e:
                if e.status == 401:
                    raise
                return None

    return list(await asyncio.gather(*(one(i) for i in ids)))


async def _document_title(rag: Rag, slug: str, job: JSON) -> str:
    document_id = (job.get("input") or {}).get("document_id")
    if isinstance(document_id, str) and document_id:
        try:
            return str((await rag.get_document(slug, document_id)).get("title") or "Documento")
        except RagError as e:
            if e.status == 401:
                raise
    return "Documento"


@router.post("/f/{slug}/graph/jobs")
async def jobs(
    request: Request,
    slug: str,
    ids: Annotated[str, Form()] = "",
    titles: Annotated[str, Form()] = "",
    kind: Annotated[str, Form()] = "reindex",
) -> Response:
    """Progress of the graph jobs of a rebuild (kind "reindex") or of the uploads of this browser
    (kind "upload", with the titles of the files). Empty answer: nothing to show."""
    rag = rag_for(request)
    job_list = job_ids(ids)
    try:
        names = json.loads(titles) if titles else []
    except ValueError:
        names = []
    if not isinstance(names, list):
        names = []
    if not job_list:
        return HTMLResponse("")
    found = await _jobs(rag, job_list)
    items: list[dict[str, Any]] = []
    for i, job in enumerate(found):
        name = names[i] if i < len(names) and isinstance(names[i], str) and names[i] else None
        items.append({"title": name, "job": job, "failure": job_failure(job) if job else None})
    for item in items:
        if item["failure"] and not item["title"]:
            item["title"] = await _document_title(rag, slug, item["job"])
    reindex_kind = kind != "upload"
    context = {
        "url": f"/f/{quote(slug, safe='')}/graph/jobs",
        "vals": {"ids": ",".join(job_list), "titles": titles, "kind": kind},
        "items": items,
        "total": len(items),
        "done": sum(1 for it in items if it["job"] and it["job"].get("status") == "succeeded"),
        "running": sum(1 for it in items if it["job"] and it["job"].get("status") not in FINAL_JOB),
        "failed": [it for it in items if it["failure"]],
        "lost": sum(1 for it in items if not it["job"]),
        "label": "Remontagem do grafo" if reindex_kind else "Grafo",
        "unit": ("documento pronto", "documentos prontos")
        if reindex_kind
        else ("arquivo pronto", "arquivos prontos"),
        "dismissable": True,
    }
    return render(request, "graph/partials/jobs.html", context)
