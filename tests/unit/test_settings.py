import pytest
from pydantic import ValidationError

from vlade_rag.core.config import Settings


def test_defaults() -> None:
    settings = Settings()
    assert settings.environment == "dev"
    assert settings.api.host == "127.0.0.1"
    assert settings.api.port == 8000


def test_nested_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VLADE_ENVIRONMENT", "staging")
    monkeypatch.setenv("VLADE_API__HOST", "0.0.0.0")  # noqa: S104 - test value
    monkeypatch.setenv("VLADE_API__PORT", "9000")
    settings = Settings()
    assert settings.environment == "staging"
    assert settings.api.host == "0.0.0.0"  # noqa: S104 - test value
    assert settings.api.port == 9000


def test_invalid_port_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VLADE_API__PORT", "70000")
    with pytest.raises(ValidationError):
        Settings()


def test_oidc_is_off_by_default() -> None:
    oidc = Settings().auth.oidc
    assert oidc.enabled is False
    assert oidc.tenant_claim == "tenant"
    assert oidc.algorithms == ["RS256"]


def test_oidc_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VLADE_AUTH__OIDC__ENABLED", "true")
    monkeypatch.setenv("VLADE_AUTH__OIDC__ISSUER", "https://idp.example")
    monkeypatch.setenv("VLADE_AUTH__OIDC__AUDIENCE", "vlade")
    monkeypatch.setenv("VLADE_AUTH__OIDC__JWKS_URL", "https://idp.example/jwks")
    oidc = Settings().auth.oidc
    assert oidc.enabled is True
    assert oidc.issuer == "https://idp.example"
    assert oidc.jwks_url == "https://idp.example/jwks"


def test_semantic_cache_is_off_by_default() -> None:
    semantic = Settings().cache.semantic
    assert semantic.enabled is False
    assert semantic.threshold == 0.98


def test_semantic_cache_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VLADE_CACHE__SEMANTIC__ENABLED", "true")
    monkeypatch.setenv("VLADE_CACHE__SEMANTIC__THRESHOLD", "0.75")
    monkeypatch.setenv("VLADE_CACHE__SEMANTIC__MAX_ENTRIES", "16")
    settings = Settings()
    assert settings.cache.semantic.enabled is True
    assert settings.cache.semantic.threshold == 0.75
    assert settings.cache.semantic.max_entries == 16


def test_source_connectors_are_off_by_default() -> None:
    sources = Settings().sources
    assert sources.web.seeds == []
    assert sources.google_drive.access_token is None
    assert sources.sql.url is None
    # No tenant may sync a connector until the operator names one (ADR-0040).
    assert sources.web.tenants == sources.google_drive.tenants == sources.sql.tenants == []


def test_source_tenants_accept_tenant_ids_and_the_wildcard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant = "0190D1A2-7B3C-7DEF-8123-456789ABCDEF"
    monkeypatch.setenv("VLADE_SOURCES__SQL__TENANTS", f'[" {tenant} ", "*"]')
    assert Settings().sources.sql.tenants == [tenant.lower(), "*"]


@pytest.mark.parametrize("entry", ["acme", "all", ""])
def test_source_tenants_refuse_a_name_that_is_not_a_tenant_id(
    monkeypatch: pytest.MonkeyPatch, entry: str
) -> None:
    monkeypatch.setenv("VLADE_SOURCES__WEB__TENANTS", f'["{entry}"]')
    with pytest.raises(ValidationError, match="not a tenant id"):
        Settings()


def test_source_connector_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VLADE_SOURCES__WEB__SEEDS", '["https://docs.example.com"]')
    monkeypatch.setenv("VLADE_SOURCES__GOOGLE_DRIVE__ACCESS_TOKEN", "token")
    monkeypatch.setenv("VLADE_SOURCES__SQL__URL", "sqlite+aiosqlite:///tmp/source.db")
    monkeypatch.setenv("VLADE_SOURCES__SQL__QUERY", "SELECT title FROM documents")
    settings = Settings()
    assert settings.sources.web.seeds == ["https://docs.example.com"]
    token = settings.sources.google_drive.access_token
    assert token is not None and token.get_secret_value() == "token"
    assert settings.sources.sql.query == "SELECT title FROM documents"


def test_vector_index_backend_defaults_to_pgvector(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("VLADE_VECTOR_INDEX__BACKEND", raising=False)
    assert Settings().vector_index.backend == "postgres"


def test_qdrant_backend_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VLADE_VECTOR_INDEX__BACKEND", "qdrant")
    monkeypatch.setenv("VLADE_VECTOR_INDEX__QDRANT__URL", "http://qdrant:6333")
    monkeypatch.setenv("VLADE_VECTOR_INDEX__QDRANT__API_KEY", "secret")
    settings = Settings()
    assert settings.vector_index.backend == "qdrant"
    assert settings.vector_index.qdrant.url == "http://qdrant:6333"
    key = settings.vector_index.qdrant.api_key
    assert key is not None and key.get_secret_value() == "secret"


def test_empty_provider_keys_and_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VLADE_PROVIDERS__OPENAI__API_KEY", "")
    monkeypatch.setenv("VLADE_PROVIDERS__OPENROUTER__API_KEY", "sk-or")
    settings = Settings()
    assert settings.providers.openai.api_key is None
    assert settings.providers.openai.base_url == "https://api.openai.com/v1"
    assert settings.providers.openrouter.base_url == "https://openrouter.ai/api/v1"
    key = settings.providers.openrouter.api_key
    assert key is not None and key.get_secret_value() == "sk-or"


def test_empty_graph_url_means_no_graph(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VLADE_GRAPH__DATABASE_URL", "")
    assert Settings().graph.database_url is None
    monkeypatch.setenv("VLADE_GRAPH__DATABASE_URL", "postgresql://g:p@db:5432/vlade_graph")
    url = Settings().graph.database_url
    assert url is not None and url.get_secret_value().endswith("/vlade_graph")
