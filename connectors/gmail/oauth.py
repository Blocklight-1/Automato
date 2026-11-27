"""Inicio de sesión con Google para aplicaciones de escritorio (OAuth 2.0 con PKCE).

Basado en la documentación oficial revisada el 2026-11-24 (ver docs/PHASE4_PLAN.md):
redirección a http://127.0.0.1:<puerto aleatorio>, PKCE con S256, `state`
contra CSRF y comprobación obligatoria del permiso concedido.

Comportamiento real comprobado (2026-11-25, cuenta de pruebas): el canje del
código SIN `client_secret` falla con `invalid_request`, aunque la documentación
lo dé por opcional en escritorio. Con él, todo el flujo funciona, y la
revocación con el token en el cuerpo del formulario también.

SEGURIDAD:
* Se pide UN solo permiso: gmail.compose. Si Google concede otro conjunto
  (más o menos), se rechaza y se revocan los tokens recibidos.
* El receptor local escucha solo en 127.0.0.1, en un puerto aleatorio, acepta
  una única respuesta válida y se cierra. Comprueba la ruta, la cabecera Host
  (contra DNS rebinding) y el `state` (comparación en tiempo constante).
* La URL de autorización la comprueba también el Supervisor antes de abrir el
  navegador (check_auth_url), así que un conector manipulado no puede hacer
  que se abra otra página.
* Ningún token sale de este módulo hacia registros: todos se registran en
  REGISTRY y los errores son códigos.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

from connectors.gmail.google_http import GoogleClient, GoogleError
from core.redaction import REGISTRY

SCOPE = "https://www.googleapis.com/auth/gmail.compose"
AUTH_HOST = "accounts.google.com"
AUTH_PATH = "/o/oauth2/v2/auth"
CALLBACK_PATH = "/oauth2callback"
CLIENT_ID_RE = re.compile(r"[0-9]{4,24}-[a-z0-9]{8,64}\.apps\.googleusercontent\.com")
_STATE_RE = re.compile(r"[A-Za-z0-9_\-]{32,128}")
_CODE_RE = re.compile(r"[A-Za-z0-9/_\-.~]{10,1024}")
_TOKEN_RE = re.compile(r"[A-Za-z0-9/_\-.~+=]{10,4096}")
AUTH_PARAMS = ("client_id", "redirect_uri", "response_type", "scope", "state",
               "code_challenge", "code_challenge_method")
MAX_SECRET = 256


class OAuthError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


# ---------------------------------------------------------------- utilidades
def valid_client_id(client_id: object) -> bool:
    return isinstance(client_id, str) and CLIENT_ID_RE.fullmatch(client_id) is not None


def valid_client_secret(secret: object) -> bool:
    return (isinstance(secret, str) and 8 <= len(secret) <= MAX_SECRET
            and re.fullmatch(r"[A-Za-z0-9_\-]+", secret) is not None)


def new_pkce() -> tuple[str, str]:
    """(verificador, desafío S256). Verificador de 86 caracteres (43-128 permitidos)."""
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
    return verifier, challenge.rstrip(b"=").decode("ascii")


def build_auth_url(client_id: str, redirect_uri: str, state: str, challenge: str) -> str:
    query = urlencode({
        "client_id": client_id, "redirect_uri": redirect_uri, "response_type": "code",
        "scope": SCOPE, "state": state, "code_challenge": challenge,
        "code_challenge_method": "S256",
    })
    return f"https://{AUTH_HOST}{AUTH_PATH}?{query}"


def check_auth_url(url: object, client_id: str) -> str:
    """Comprobación del Supervisor antes de abrir el navegador.

    Devuelve la URL si es exactamente la que esperamos; si no, lanza OAuthError.
    """
    if not isinstance(url, str) or len(url) > 2048 or not url.isascii():
        raise OAuthError("auth_url_invalid")
    p = urlsplit(url)
    if (p.scheme != "https" or p.hostname != AUTH_HOST or p.port is not None
            or p.username or p.password or p.fragment or p.path != AUTH_PATH):
        raise OAuthError("auth_url_invalid")
    try:
        q = parse_qs(p.query, keep_blank_values=True, strict_parsing=True)
    except ValueError:
        raise OAuthError("auth_url_invalid") from None
    if sorted(q) != sorted(AUTH_PARAMS) or any(len(v) != 1 for v in q.values()):
        raise OAuthError("auth_url_invalid")
    one = {k: v[0] for k, v in q.items()}
    r = urlsplit(one["redirect_uri"])
    if (one["client_id"] != client_id or one["response_type"] != "code"
            or one["scope"] != SCOPE or one["code_challenge_method"] != "S256"
            or not _STATE_RE.fullmatch(one["state"])
            or not re.fullmatch(r"[A-Za-z0-9_\-]{43}", one["code_challenge"])
            or r.scheme != "http" or r.hostname != "127.0.0.1" or r.port is None
            or r.path != CALLBACK_PATH or r.query or r.fragment or r.username):
        raise OAuthError("auth_url_invalid")
    return url


# ---------------------------------------------------------------- receptor local
class _Handler(BaseHTTPRequestHandler):
    server_version = "Automato"
    sys_version = ""
    # Fase 5 (2c): sin límite, un programa local que abre la conexión y no envía
    # nada bloquea handle_request() y wait() no llega nunca a su plazo.
    timeout = 5

    def log_message(self, *a):
        pass

    def _page(self, status: int, text: str) -> None:
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        rec: LoopbackReceiver = self.server.receiver  # type: ignore[attr-defined]
        if self.headers.get("Host") != f"127.0.0.1:{rec.port}":
            self._page(400, "Petición no válida.")
            return
        p = urlsplit(self.path)
        if p.path != CALLBACK_PATH:
            self._page(404, "No encontrado.")
            return
        try:
            q = parse_qs(p.query, keep_blank_values=True, strict_parsing=True)
        except ValueError:
            q = {}
        if any(len(v) != 1 for v in q.values()):
            q = {}
        one = {k: v[0] for k, v in q.items()}
        got_state = one.get("state", "")
        if not isinstance(got_state, str) or not hmac.compare_digest(
                got_state.encode("ascii", "replace"), rec.state.encode("ascii")):
            # Posible intento de CSRF: se aborta el inicio de sesión.
            rec.finish(error="state_mismatch")
            self._page(400, "Inicio de sesión no válido. Vuelve a Automato e inténtalo de nuevo.")
            return
        if "error" in one:
            rec.finish(error="user_denied" if one["error"] == "access_denied" else "google_error")
            self._page(200, "No se ha conectado la cuenta. Puedes cerrar esta pestaña.")
            return
        code = one.get("code", "")
        if not _CODE_RE.fullmatch(code):
            rec.finish(error="bad_callback")
            self._page(400, "Respuesta no válida. Vuelve a Automato e inténtalo de nuevo.")
            return
        REGISTRY.register(code)
        rec.finish(code=code)
        self._page(200, "Listo. Puedes cerrar esta pestaña y volver a Automato.")

    def do_POST(self):  # noqa: N802
        self._page(405, "Método no permitido.")


class LoopbackReceiver:
    """Escucha una sola respuesta de Google en 127.0.0.1 (puerto aleatorio)."""

    def __init__(self, state: str):
        self.state = state
        self._server = HTTPServer(("127.0.0.1", 0), _Handler, bind_and_activate=False)
        # Sin SO_REUSEADDR: nadie puede compartir el puerto.
        self._server.allow_reuse_address = False
        self._server.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        self._server.server_bind()
        self._server.server_activate()
        self._server.receiver = self  # type: ignore[attr-defined]
        self._server.timeout = 0.25
        self.port = self._server.server_address[1]
        self.redirect_uri = f"http://127.0.0.1:{self.port}{CALLBACK_PATH}"
        self._done = threading.Event()
        self.code: str | None = None
        self.error: str | None = None

    def finish(self, *, code: str | None = None, error: str | None = None) -> None:
        if not self._done.is_set():
            self.code, self.error = code, error
            self._done.set()

    def cancel(self) -> None:
        self.finish(error="cancelled")

    def wait(self, timeout: float) -> str:
        """Devuelve el código de autorización o lanza OAuthError."""
        deadline = time.monotonic() + timeout
        try:
            while not self._done.is_set():
                if time.monotonic() >= deadline:
                    self.finish(error="timeout")
                    break
                self._server.handle_request()
        finally:
            self._server.server_close()
        if self.error:
            raise OAuthError(self.error)
        return self.code  # type: ignore[return-value]


# ---------------------------------------------------------------- tokens
def _token_response(resp: dict, *, need_refresh: bool) -> dict:
    access = resp.get("access_token")
    if not isinstance(access, str) or not _TOKEN_RE.fullmatch(access):
        raise OAuthError("bad_token_response")
    REGISTRY.register(access)
    refresh = resp.get("refresh_token")
    if refresh is not None:
        if not isinstance(refresh, str) or not _TOKEN_RE.fullmatch(refresh) or len(refresh) > 1024:
            raise OAuthError("bad_token_response")
        REGISTRY.register(refresh)
    expires = resp.get("expires_in")
    if type(expires) is not int or not 60 <= expires <= 86400:
        raise OAuthError("bad_token_response")
    if str(resp.get("token_type", "")).lower() != "bearer":
        raise OAuthError("bad_token_response")
    scope = resp.get("scope")
    out = {"access_token": access, "refresh_token": refresh, "expires_in": expires,
           "scope_ok": isinstance(scope, str) and set(scope.split()) == {SCOPE}}
    if need_refresh and not refresh:
        out["missing_refresh"] = True
    return out


def exchange_code(client: GoogleClient, *, client_id: str, client_secret: str | None,
                  code: str, verifier: str, redirect_uri: str) -> dict:
    fields = {"grant_type": "authorization_code", "code": code, "client_id": client_id,
              "code_verifier": verifier, "redirect_uri": redirect_uri}
    if client_secret:
        fields["client_secret"] = client_secret
    try:
        resp = client.post_form("oauth", "/token", fields)
    except GoogleError as e:
        raise OAuthError(e.google_code or e.code) from None
    return _token_response(resp, need_refresh=True)


def refresh_access(client: GoogleClient, *, client_id: str, client_secret: str | None,
                   refresh_token: str) -> dict:
    fields = {"grant_type": "refresh_token", "refresh_token": refresh_token,
              "client_id": client_id}
    if client_secret:
        fields["client_secret"] = client_secret
    try:
        resp = client.post_form("oauth", "/token", fields)
    except GoogleError as e:
        raise OAuthError(e.google_code or e.code) from None
    return _token_response(resp, need_refresh=False)


def revoke(client: GoogleClient, token: str) -> None:
    """Revoca un token en Google. Va en el cuerpo del formulario, no en la URL."""
    try:
        client.post_form("oauth", "/revoke", {"token": token})
    except GoogleError as e:
        raise OAuthError(e.google_code or e.code) from None
