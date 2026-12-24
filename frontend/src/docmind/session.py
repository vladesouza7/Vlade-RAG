"""Session: the API key and the chosen server, in an encrypted cookie.

The browser never reads the key. The cookie is HttpOnly and SameSite=Strict, and AES-GCM with a
key derived from DOCMIND_SECRET_KEY encrypts and authenticates its value. A changed or old cookie
fails to open and counts as no session.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import time
from dataclasses import dataclass

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from starlette.requests import Request
from starlette.responses import Response

COOKIE = "docmind_session"
# A "remember me" session lasts 30 days. Without it, the cookie ends with the browser session.
REMEMBER_SECONDS = 30 * 24 * 3600
# A session cookie without "remember me" also expires on the server side after 12 hours.
SESSION_SECONDS = 12 * 3600
_AAD = b"docmind-session-v1"


@dataclass(frozen=True)
class Session:
    api_key: str
    # Chosen server. Empty: the default server of the configuration.
    server: str = ""
    remember: bool = False
    issued_at: int = 0


class SessionCodec:
    def __init__(self, secret: str, *, secure: bool) -> None:
        self._aead = AESGCM(hashlib.sha256(("docmind:" + secret).encode()).digest())
        self.secure = secure

    def encode(self, session: Session) -> str:
        payload = json.dumps(
            {
                "k": session.api_key,
                "s": session.server,
                "r": session.remember,
                "t": int(time.time()),
            },
            separators=(",", ":"),
        ).encode()
        nonce = os.urandom(12)
        sealed = self._aead.encrypt(nonce, payload, _AAD)
        return base64.urlsafe_b64encode(nonce + sealed).decode().rstrip("=")

    def decode(self, raw: str | None) -> Session | None:
        if not raw or len(raw) > 4096:
            return None
        try:
            blob = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
            data = json.loads(self._aead.decrypt(blob[:12], blob[12:], _AAD))
        except (ValueError, InvalidTag):
            return None
        if not isinstance(data, dict) or not isinstance(data.get("k"), str) or not data["k"]:
            return None
        issued = int(data.get("t") or 0)
        remember = bool(data.get("r"))
        if time.time() - issued > (REMEMBER_SECONDS if remember else SESSION_SECONDS):
            return None
        return Session(str(data["k"]), str(data.get("s") or ""), remember, issued)

    def read(self, request: Request) -> Session | None:
        return self.decode(request.cookies.get(COOKIE))

    def write(self, response: Response, session: Session) -> None:
        response.set_cookie(
            COOKIE,
            self.encode(session),
            max_age=REMEMBER_SECONDS if session.remember else None,
            httponly=True,
            secure=self.secure,
            samesite="strict",
            path="/",
        )

    def clear(self, response: Response) -> None:
        response.delete_cookie(
            COOKIE, path="/", httponly=True, secure=self.secure, samesite="strict"
        )
