"""Screen "wiki": page list, open page, generation, lint, download and availability."""

from __future__ import annotations

import json
import re

import httpx2
from conftest import HTMX, KEY, FakeApi, problem
from fastapi.testclient import TestClient

WIKI = r"/v1/knowledge-bases/([^/]+)/wiki"

PAGES = [
    {
        "path": "temas/barba-azul.md",
        "type": "Topic",
        "title": "Barba Azul",
        "description": "O conto de Perrault.",
        "content": (
            "---\ntype: Topic\ntitle: Barba Azul\nsources: [a]\n---\n\n# Barba Azul\n\n"
            "## Visão geral\nConto de 1697 [^1].\n\n[^1]: Contos — p. 3"
        ),
    },
    {
        "path": "index.md",
        "type": "index",
        "title": None,
        "description": None,
        "content": "# Índice\n- [Barba Azul](temas/barba-azul.md)",
    },
]


def with_pages(fake: FakeApi, pages: list[dict] | None = None) -> None:
    pages = PAGES if pages is None else pages

    @fake.route("GET", WIKI + "/pages")
    def _list(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        return httpx2.Response(200, json=pages)

    @fake.route("GET", WIKI + "/pages/(.+)")
    def _get(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        page = next((p for p in pages if p["path"] == m.group(2)), None)
        if page is None:
            return problem(404, "Wiki page not found.")
        return httpx2.Response(200, json=page)


def test_list_and_first_page_sorted_by_path(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("vendas", "Vendas")
    with_pages(fake)
    res = signed_in.get("/f/vendas/wiki")
    assert res.status_code == 200
    html = res.text
    assert "2 páginas." in html
    # index.md comes first by path: it is the open page, with its file name as title.
    assert '<h2 id="wiki-title">index.md</h2>' in html
    assert 'href="/f/vendas/wiki?page=temas%2Fbarba-azul.md"' in html
    assert 'x-data="wiki"' in html and 'data-requested=""' in html
    assert "Gerar página" in html and "Verificar a wiki" in html


def test_open_page_from_the_url(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("vendas", "Vendas")
    with_pages(fake)
    html = signed_in.get("/f/vendas/wiki", params={"page": "temas/barba-azul.md"}).text
    assert '<h2 id="wiki-title">Barba Azul</h2>' in html
    assert "O conto de Perrault." in html
    assert "Tema" in html  # type label in Portuguese
    assert 'data-requested="1"' in html
    # The body without the repeated title, for DocMind.richText; the header in the disclosure.
    body = re.search(r'data-text="([^"]*)"', html)
    assert body is not None
    assert body.group(1).startswith("## Visão geral")
    assert "type: Topic\ntitle: Barba Azul\nsources: [a]" in html
    assert 'href="/f/vendas/wiki/download?page=temas%2Fbarba-azul.md"' in html


def test_unknown_page_falls_back_to_the_first(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("vendas", "Vendas")
    with_pages(fake)
    html = signed_in.get("/f/vendas/wiki", params={"page": "nao-existe.md"}).text
    assert '<h2 id="wiki-title">index.md</h2>' in html


def test_page_list_search_only_with_more_than_six_pages(
    signed_in: TestClient, fake: FakeApi
) -> None:
    fake.add_kb("vendas", "Vendas")
    with_pages(fake)
    assert "Procurar página" not in signed_in.get("/f/vendas/wiki").text
    many = [{**PAGES[1], "path": f"p{i}.md", "content": "x"} for i in range(7)]
    with_pages(fake, many)
    assert "Procurar página" in signed_in.get("/f/vendas/wiki").text


def test_empty_wiki(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("vendas", "Vendas")
    with_pages(fake, [])
    html = signed_in.get("/f/vendas/wiki").text
    assert "A wiki desta pasta está vazia" in html
    assert "Gerar a primeira página" in html
    assert 'id="wiki-view"' not in html


def test_empty_wiki_for_a_reader(client: TestClient, fake: FakeApi) -> None:
    fake.keys = {KEY: ["reader"]}
    fake.add_kb("vendas", "Vendas")
    with_pages(fake, [])
    assert client.post("/connect", data={"api_key": KEY}, headers=HTMX).status_code == 204
    html = client.get("/f/vendas/wiki").text
    assert "Esta chave só lê a wiki" in html
    assert "Gerar a primeira página" not in html
    assert "/wiki/generate" not in html


def test_wiki_disabled_on_the_server(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("vendas", "Vendas")

    @fake.route("GET", WIKI + "/pages")
    def _off(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        return problem(404, "This server has no wiki store configured.")

    html = signed_in.get("/f/vendas/wiki").text
    assert "Não foi possível abrir a wiki" in html
    assert "VLADE_WIKI__ENABLED=true" in html
    assert "Tentar de novo" in html
    assert signed_in.get("/f/vendas/wiki/available").json() == {"available": False}


def test_available(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("vendas", "Vendas")
    with_pages(fake)
    assert signed_in.get("/f/vendas/wiki/available").json() == {"available": True}


def test_revoked_key_ends_the_session(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("vendas", "Vendas")

    @fake.route("GET", WIKI + "/pages")
    def _revoked(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        return problem(401, "Invalid API key.")

    res = signed_in.get("/f/vendas/wiki")
    assert res.status_code == 303 and res.headers["location"] == "/"
    res = signed_in.post("/f/vendas/wiki/lint", headers=HTMX)
    assert res.headers.get("hx-redirect") == "/" or res.status_code in (204, 303)


# ---------------------------------------------------------------------- generate


def test_generate_modal(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("vendas", "Vendas")
    html = signed_in.get("/f/vendas/wiki/generate?origin=wiki", headers=HTMX).text
    assert "Gerar página da wiki" in html
    assert 'hx-post="/f/vendas/wiki/generate"' in html
    assert 'name="path"' in html and 'value="wiki"' in html
    assert 'x-data=\'{"subject": ""}\'' in html


def test_generate_modal_from_the_chat(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("vendas", "Vendas")
    res = signed_in.get(
        "/f/vendas/wiki/generate", params={"subject": "Qual o prazo d'entrega?"}, headers=HTMX
    )
    html = res.text
    assert 'name="path"' not in html  # the chat does not ask for a file name
    assert 'value="other"' in html
    assert "Qual o prazo d&#39;entrega?</textarea>" in html
    assert "\\u0027" in html  # the subject inside the single-quoted x-data is escaped


def test_generate_modal_without_htmx_goes_to_the_wiki(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("vendas", "Vendas")
    res = signed_in.get("/f/vendas/wiki/generate")
    assert res.status_code == 303 and res.headers["location"] == "/f/vendas/wiki"


def test_generate_from_the_wiki_opens_the_new_page(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("vendas", "Vendas")
    seen: list[dict] = []

    @fake.route("POST", WIKI + "/synthesize")
    def _synth(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        seen.append(json.loads(request.content))
        return httpx2.Response(200, json={**PAGES[0], "path": "prazo.md"})

    res = signed_in.post(
        "/f/vendas/wiki/generate",
        data={"subject": " Prazo de entrega ", "path": "prazo.md", "origin": "wiki"},
        headers=HTMX,
    )
    assert res.status_code == 204
    assert res.headers["hx-redirect"] == "/f/vendas/wiki?page=prazo.md"
    assert seen == [{"subject": "Prazo de entrega", "path": "prazo.md"}]
    with_pages(fake)
    assert "Página prazo.md gerada." in signed_in.get("/f/vendas/wiki").text


def test_generate_from_the_chat_stays(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("vendas", "Vendas")
    seen: list[dict] = []

    @fake.route("POST", WIKI + "/synthesize")
    def _synth(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        seen.append(json.loads(request.content))
        return httpx2.Response(200, json={**PAGES[0], "path": "prazo.md"})

    res = signed_in.post(
        "/f/vendas/wiki/generate", data={"subject": "Prazo", "origin": "other"}, headers=HTMX
    )
    assert res.status_code == 204
    assert seen == [{"subject": "Prazo"}]
    events = json.loads(res.headers["hx-trigger"])
    assert "closeModal" in events
    assert events["wiki-page-saved"] == {"slug": "vendas", "path": "prazo.md"}
    assert events["toast"]["text"] == "Página prazo.md salva. Abra a Wiki no menu para ler."


def test_generate_errors(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("vendas", "Vendas")
    res = signed_in.post("/f/vendas/wiki/generate", data={"subject": "  "}, headers=HTMX)
    assert "Escreva o tema da página." in res.text

    @fake.route("POST", WIKI + "/synthesize")
    def _none(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        return problem(422, "No source chunks were found for the subject.")

    res = signed_in.post("/f/vendas/wiki/generate", data={"subject": "Xyz"}, headers=HTMX)
    assert res.status_code == 200
    assert "A pasta não tem trechos sobre este tema" in res.text

    @fake.route("POST", WIKI + "/synthesize")
    def _empty(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        return problem(503, "The model returned an empty wiki page.")

    res = signed_in.post("/f/vendas/wiki/generate", data={"subject": "Xyz"}, headers=HTMX)
    assert "O modelo devolveu uma página vazia" in res.text

    @fake.route("POST", WIKI + "/synthesize")
    def _forbidden(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        return problem(403, "Forbidden.")

    res = signed_in.post("/f/vendas/wiki/generate", data={"subject": "Xyz"}, headers=HTMX)
    assert "não tem permissão" in res.text


def test_generate_needs_the_csrf_header(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("vendas", "Vendas")
    res = signed_in.post(
        "/f/vendas/wiki/generate",
        data={"subject": "x"},
        headers={"Origin": "http://evil.test", "Sec-Fetch-Site": "cross-site"},
    )
    assert res.status_code == 403


# ---------------------------------------------------------------------- lint and download


def test_lint_with_problems(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("vendas", "Vendas")

    @fake.route("POST", WIKI + "/lint")
    def _lint(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        return httpx2.Response(
            200,
            json={
                "pages": 3,
                "links": 1,
                "problems": ["Broken link: pessoas/ana.md.", "Missing log.md.", "Novo."],
            },
        )

    html = signed_in.post("/f/vendas/wiki/lint", headers=HTMX).text
    assert "alert warning" in html
    assert "3 páginas, 1 link." in html
    assert "Link quebrado: pessoas/ana.md não existe." in html
    assert "Falta o arquivo log.md." in html
    assert "<li>Novo.</li>" in html


def test_lint_without_problems(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("vendas", "Vendas")

    @fake.route("POST", WIKI + "/lint")
    def _lint(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        return httpx2.Response(200, json={"pages": 1, "links": 0, "problems": []})

    html = signed_in.post("/f/vendas/wiki/lint", headers=HTMX).text
    assert "alert success" in html and "Nenhum problema" in html


def test_lint_error_is_a_toast(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("vendas", "Vendas")

    @fake.route("POST", WIKI + "/lint")
    def _off(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        return problem(404, "This server has no wiki store configured.")

    res = signed_in.post("/f/vendas/wiki/lint", headers=HTMX)
    assert res.status_code == 400
    assert 'data-message="O servidor não tem a LLM-Wiki ligada.' in res.text


def test_download(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("vendas", "Vendas")
    with_pages(fake)
    res = signed_in.get("/f/vendas/wiki/download", params={"page": "temas/barba-azul.md"})
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/markdown")
    assert 'filename="barba-azul.md"' in res.headers["content-disposition"]
    assert res.text == PAGES[0]["content"]
    assert signed_in.get("/f/vendas/wiki/download", params={"page": "x.md"}).status_code == 502
