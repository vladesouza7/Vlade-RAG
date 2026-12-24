"""Session, security, connection, folders and settings."""

from __future__ import annotations

import json

import pytest
from conftest import HTMX, KEY, FakeApi
from fastapi.testclient import TestClient

from docmind.config import Config
from docmind.routes.folders import graph_kb_config, to_slug
from docmind.session import COOKIE, Session, SessionCodec
from docmind.web import graph_defaults

# ---------------------------------------------------------------------- session


def test_session_round_trip_and_tamper() -> None:
    codec = SessionCodec("secret-0123456789abcdef", secure=False)
    raw = codec.encode(Session("k1", "http://x:1", True))
    assert codec.decode(raw) == Session("k1", "http://x:1", True, codec.decode(raw).issued_at)
    assert codec.decode(raw[:-2] + ("A" if raw[-2] != "A" else "B") + raw[-1]) is None
    assert SessionCodec("another-secret-0123456789", secure=False).decode(raw) is None
    assert codec.decode(None) is None


def test_session_cookie_is_not_readable_by_scripts(client: TestClient) -> None:
    res = client.post("/connect", data={"api_key": KEY}, headers=HTMX)
    cookie = res.headers["set-cookie"]
    assert cookie.startswith(COOKIE + "=")
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie
    assert KEY not in cookie
    assert "Max-Age" not in cookie  # without "remember": a browser-session cookie


def test_remember_keeps_the_cookie_for_30_days(client: TestClient) -> None:
    res = client.post("/connect", data={"api_key": KEY, "remember": "1"}, headers=HTMX)
    assert "Max-Age=2592000" in res.headers["set-cookie"]


# ---------------------------------------------------------------------- security


def test_security_headers(client: TestClient) -> None:
    res = client.get("/")
    csp = res.headers["content-security-policy"]
    assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert res.headers["x-content-type-options"] == "nosniff"


def test_post_without_htmx_header_from_another_site_is_refused(client: TestClient) -> None:
    res = client.post(
        "/connect",
        data={"api_key": KEY},
        headers={"Origin": "http://evil.test", "Sec-Fetch-Site": "cross-site"},
    )
    assert res.status_code == 403


def test_post_with_wrong_origin_is_refused(client: TestClient) -> None:
    res = client.post(
        "/connect", data={"api_key": KEY}, headers={**HTMX, "Origin": "http://evil.test"}
    )
    assert res.status_code == 403


# ---------------------------------------------------------------------- connection


def test_welcome_without_session(client: TestClient) -> None:
    res = client.get("/")
    assert res.status_code == 200
    assert "Bem-vindo ao DocMind" in res.text
    assert 'hx-post="/connect"' in res.text


def test_wrong_key_shows_an_alert(client: TestClient) -> None:
    res = client.post("/connect", data={"api_key": "wrong"}, headers=HTMX)
    assert res.status_code == 200
    assert "chave de acesso é inválida" in res.text
    assert "set-cookie" not in res.headers


def test_server_down_shows_an_alert(client: TestClient, fake: FakeApi) -> None:
    fake.down = True
    res = client.post("/connect", data={"api_key": KEY}, headers=HTMX)
    assert "Não foi possível falar com o servidor" in res.text


def test_server_outside_the_allow_list_is_refused(client: TestClient, fake: FakeApi) -> None:
    res = client.post(
        "/connect", data={"api_key": KEY, "server": "http://169.254.169.254"}, headers=HTMX
    )
    assert "lista permitida" in res.text
    assert not any("169.254" in path for _, path in fake.calls)


def test_home_goes_to_the_first_folder(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("vendas", "Vendas")
    res = signed_in.get("/")
    assert res.status_code == 303
    assert res.headers["location"] == "/f/vendas/chat"


def test_home_goes_back_to_the_last_folder_and_section(
    signed_in: TestClient, fake: FakeApi
) -> None:
    fake.add_kb("a")
    fake.add_kb("b")
    assert signed_in.get("/f/b/docs").status_code == 200
    assert signed_in.get("/").headers["location"] == "/f/b/docs"


def test_home_without_folders_offers_the_first_one(signed_in: TestClient) -> None:
    res = signed_in.get("/")
    assert res.status_code == 200
    assert "Crie sua primeira pasta" in res.text


def test_home_without_folders_for_a_reader(client: TestClient, fake: FakeApi) -> None:
    fake.keys["reader-key-0000"] = ["reader"]
    client.post("/connect", data={"api_key": "reader-key-0000"}, headers=HTMX)
    res = client.get("/")
    assert "Nenhuma pasta para esta chave" in res.text


def test_revoked_key_ends_the_session(signed_in: TestClient, fake: FakeApi) -> None:
    fake.keys.clear()
    res = signed_in.get("/settings")
    assert res.status_code == 303 and res.headers["location"] == "/"
    assert f'{COOKIE}=""' in res.headers["set-cookie"] or "Max-Age=0" in res.headers["set-cookie"]


def test_disconnect(signed_in: TestClient) -> None:
    res = signed_in.post("/disconnect", headers=HTMX)
    assert res.headers["hx-redirect"] == "/"
    assert signed_in.get("/").text.count("Bem-vindo ao DocMind") == 1


def test_pages_need_a_session(client: TestClient) -> None:
    for path in ("/settings", "/f/x/chat", "/folders/new"):
        res = client.get(path)
        assert res.status_code == 303 and res.headers["location"] == "/", path


# ---------------------------------------------------------------------- folders


def test_slug() -> None:
    assert to_slug("Relatórios de Vendas 2026!") == "relatorios-de-vendas-2026"
    assert to_slug("  ¿¿  ") == ""
    assert len(to_slug("a" * 100)) == 63


def test_graph_config() -> None:
    assert graph_kb_config(" openrouter ", "x/y", 8192) == {
        "graph": {
            "enabled": True,
            "provider": "openrouter",
            "model": "x/y",
            "max_output_tokens": 8192,
        },
        "retrieval": {"retrievers": ["dense", "lexical", "graph"]},
    }


def test_create_folder(signed_in: TestClient, fake: FakeApi) -> None:
    res = signed_in.post("/folders", data={"name": "Contratos Ação"}, headers=HTMX)
    assert res.status_code == 204
    assert res.headers["hx-redirect"] == "/f/contratos-acao/docs"
    assert fake.kb("contratos-acao")["name"] == "Contratos Ação"
    flash = signed_in.get("/f/contratos-acao/docs")
    assert "data-flash" in flash.text and "criada" in flash.text


def test_create_folder_with_graph(signed_in: TestClient, fake: FakeApi) -> None:
    signed_in.post(
        "/folders",
        data={
            "name": "Grafo",
            "graph": "1",
            "graph_provider": "openrouter",
            "graph_model": "qwen/qwen3",
            "graph_max_output_tokens": "4096",
        },
        headers=HTMX,
    )
    assert fake.kb("grafo")["config"]["graph"]["model"] == "qwen/qwen3"


def test_graph_option_starts_on_with_a_configured_model(signed_in: TestClient) -> None:
    off = Config(api_url="http://api", secret_key="test-secret-key-0123456789")
    on = Config(api_url="http://api", secret_key="test-secret-key-0123456789", graph_model=" m ")
    assert graph_defaults(off)["on"] is False and graph_defaults(on)["on"] is True
    html = signed_in.get("/folders/new", headers=HTMX).text
    assert "{ on: false," in html  # the test configuration has no DOCMIND_GRAPH_MODEL
    assert "Também dá para ligar depois" in html


def test_create_folder_errors(signed_in: TestClient, fake: FakeApi) -> None:
    assert (
        "pelo menos uma letra" in signed_in.post("/folders", data={"name": "!!"}, headers=HTMX).text
    )
    res = signed_in.post("/folders", data={"name": "G", "graph": "1"}, headers=HTMX)
    assert "provedor e o modelo" in res.text
    fake.add_kb("dup")
    assert "Já existe" in signed_in.post("/folders", data={"name": "Dup"}, headers=HTMX).text


def test_new_folder_modal(signed_in: TestClient) -> None:
    res = signed_in.get("/folders/new", headers=HTMX)
    assert "Nova pasta" in res.text and 'form="create-kb-form"' in res.text


def test_delete_folder_preview_and_confirm(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("vendas", "Vendas")
    fake.documents["vendas"] = [{"id": "d1"}, {"id": "d2"}]
    modal = signed_in.get("/f/vendas/delete", headers=HTMX)
    assert "2 documentos" in modal.text and "8 trechos indexados" in modal.text
    assert "vendas" in [k["slug"] for k in fake.kbs]  # the preview changes nothing

    wrong = signed_in.post("/f/vendas/delete", data={"confirm_name": "vend"}, headers=HTMX)
    assert "não é igual" in wrong.text and fake.kb("vendas")

    res = signed_in.post("/f/vendas/delete", data={"confirm_name": " Vendas "}, headers=HTMX)
    assert res.status_code == 204 and res.headers["hx-redirect"] == "/"
    assert json.loads(res.headers["hx-trigger"]) == {"forgetFolder": {"slug": "vendas"}}
    assert fake.kb("vendas") is None


def test_delete_folder_with_active_jobs(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("vendas", "Vendas")
    fake.active_jobs["vendas"] = 2
    modal = signed_in.get("/f/vendas/delete", headers=HTMX)
    assert "Há arquivos em leitura" in modal.text and "2 arquivos" in modal.text
    res = signed_in.post("/f/vendas/delete", data={"confirm_name": "Vendas"}, headers=HTMX)
    assert "Espere a leitura terminar" in res.text and fake.kb("vendas")


def test_folder_that_no_longer_exists(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("a")
    res = signed_in.get("/f/gone/chat")
    assert res.status_code == 303 and res.headers["location"] == "/"


def test_layout_lists_folders_and_admin_actions(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("vendas", "Vendas", document_count=1)
    fake.add_kb("rh", "RH")
    page = signed_in.get("/f/vendas/chat").text
    assert 'href="/f/rh/chat"' in page and "1 doc." in page
    assert 'hx-get="/f/vendas/delete"' in page and "Criar nova pasta" in page


def test_reader_sees_no_admin_actions(client: TestClient, fake: FakeApi) -> None:
    fake.add_kb("vendas")
    fake.keys["reader-key-0000"] = ["reader"]
    client.post("/connect", data={"api_key": "reader-key-0000"}, headers=HTMX)
    page = client.get("/f/vendas/chat").text
    assert "Criar nova pasta" not in page and "/delete" not in page


# ---------------------------------------------------------------------- settings


def test_settings_masks_the_key(signed_in: TestClient) -> None:
    page = signed_in.get("/settings").text
    assert KEY not in page and KEY[-4:] in page
    assert "administração" in page


def test_usage(signed_in: TestClient) -> None:
    res = signed_in.get("/settings/usage", headers=HTMX)
    assert "Documentos" in res.text and "3" in res.text and "de 100" in res.text
    assert "2 KB" in res.text


def test_change_key(signed_in: TestClient, fake: FakeApi) -> None:
    fake.keys["new-key-000000"] = ["writer"]
    bad = signed_in.post("/settings/key", data={"api_key": "nope"}, headers=HTMX)
    assert "inválida" in bad.text and "set-cookie" not in bad.headers
    res = signed_in.post("/settings/key", data={"api_key": "new-key-000000"}, headers=HTMX)
    assert res.headers["hx-redirect"] == "/settings"
    assert "0000" in signed_in.get("/settings").text


@pytest.fixture
def cfg_with_servers() -> Config:
    return Config(
        api_url="http://rag.test",
        allowed_servers=("http://other.test:9000",),
        secret_key="test-secret-key-0123456789",
    )


def test_server_choice_only_from_the_allow_list(fake: FakeApi, cfg_with_servers: Config) -> None:
    import httpx2

    from docmind.app import create_app

    app = create_app(cfg_with_servers, transport=httpx2.MockTransport(fake))
    with TestClient(app, base_url="http://docmind.test", follow_redirects=False) as c:
        assert "http://other.test:9000" in c.get("/").text
        res = c.post(
            "/connect", data={"api_key": KEY, "server": "http://other.test:9000"}, headers=HTMX
        )
        assert res.status_code == 204
        assert c.get("/settings/server", headers=HTMX).status_code == 200
        assert ("GET", "/v1/knowledge-bases") in fake.calls
