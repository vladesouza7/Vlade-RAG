"""Server configuration, read from environment variables."""

from __future__ import annotations

import logging
import os
import secrets
from dataclasses import dataclass, field
from urllib.parse import urlsplit

log = logging.getLogger("docmind")


class ConfigError(ValueError):
    """Invalid configuration."""


@dataclass(frozen=True)
class Config:
    # Address the server listens on (DOCMIND_ADDR), as [host]:port.
    host: str = "127.0.0.1"
    port: int = 8090
    # Default Vlade-RAG server (VRAG_API_URL).
    api_url: str = "http://127.0.0.1:8000"
    # Other servers the user may choose (VRAG_ALLOWED_SERVERS, comma separated). Empty: only the
    # default. The list keeps the server from reaching arbitrary hosts (SSRF).
    allowed_servers: tuple[str, ...] = field(default_factory=tuple)
    # Key that encrypts the session cookie (DOCMIND_SECRET_KEY). Without it, a random key is made
    # at start: every session ends when the server restarts.
    secret_key: str = ""
    # Send the session cookie only over HTTPS (DOCMIND_COOKIE_SECURE).
    cookie_secure: bool = False
    # Initial values of the graph extraction model in the "new folder" form.
    graph_provider: str = "openrouter"
    graph_model: str = ""
    graph_max_output_tokens: int = 4096


def load(environ: dict[str, str] | None = None) -> Config:
    env = os.environ if environ is None else environ

    def get(key: str, fallback: str) -> str:
        return (env.get(key) or "").strip() or fallback

    try:
        api_url = parse_server(get("VRAG_API_URL", "http://127.0.0.1:8000"))
    except ValueError as e:
        raise ConfigError(f"VRAG_API_URL: {e}") from e

    allowed: list[str] = []
    for raw in (env.get("VRAG_ALLOWED_SERVERS") or "").split(","):
        if not (raw := raw.strip()):
            continue
        try:
            allowed.append(parse_server(raw))
        except ValueError as e:
            raise ConfigError(f"VRAG_ALLOWED_SERVERS: {e}") from e

    try:
        host, port = parse_addr(get("DOCMIND_ADDR", "127.0.0.1:8090"))
    except ValueError as e:
        raise ConfigError(f"DOCMIND_ADDR: {e}") from e

    secret = get("DOCMIND_SECRET_KEY", "")
    if not secret:
        log.warning("DOCMIND_SECRET_KEY is not set: sessions end when the server restarts")
        secret = secrets.token_urlsafe(32)
    elif len(secret) < 16:
        raise ConfigError("DOCMIND_SECRET_KEY: use at least 16 characters")

    tokens = get("DOCMIND_GRAPH_MAX_OUTPUT_TOKENS", "4096")
    if not tokens.isdigit() or not 256 <= int(tokens) <= 65536:
        raise ConfigError("DOCMIND_GRAPH_MAX_OUTPUT_TOKENS: use a number from 256 to 65536")

    return Config(
        host=host,
        port=port,
        api_url=api_url,
        allowed_servers=tuple(allowed),
        secret_key=secret,
        cookie_secure=get("DOCMIND_COOKIE_SECURE", "false").lower() in ("1", "true", "yes"),
        graph_provider=get("DOCMIND_GRAPH_PROVIDER", "openrouter"),
        graph_model=get("DOCMIND_GRAPH_MODEL", ""),
        graph_max_output_tokens=int(tokens),
    )


def parse_server(raw: str) -> str:
    """Accept only the origin of a server: http(s)://host[:port], no path and no credentials."""
    value = raw.strip().rstrip("/")
    error = ValueError(f"invalid address {raw!r}: use http(s)://host:port")
    try:
        u = urlsplit(value)
        _ = u.port  # validates the port
    except ValueError:
        raise error from None
    if (
        u.scheme not in ("http", "https")
        or not u.hostname
        or u.username is not None
        or u.password is not None
        or u.path
        or u.query
        or u.fragment
        or "?" in value
        or "#" in value
    ):
        raise error
    return f"{u.scheme}://{u.netloc}"


def parse_addr(raw: str) -> tuple[str, int]:
    """Read ``[host]:port``. Without a host, listen on every interface (like ``:8080``)."""
    host, sep, port = raw.rpartition(":")
    if not sep or not port.isdigit() or not 0 < int(port) < 65536:
        raise ValueError(f"invalid address {raw!r}: use [host]:port")
    return (host.strip("[]") or "0.0.0.0"), int(port)  # noqa: S104 - an explicit choice of the operator
