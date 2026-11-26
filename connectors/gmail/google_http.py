"""Cliente HTTPS del conector para hablar con Google (solo biblioteca estándar).

Es la ÚNICA salida a Google de Automato y solo la usa el conector. Ni la IA ni
el AI Gateway pueden llegar a Google (regla del usuario: la IA no interactúa
jamás con ninguna API que no sea la de su proveedor).

SEGURIDAD:
* Quien llama no da URLs: elige un destino de una lista cerrada ("oauth" o
  "gmail") y una ruta. Los hosts están fijos en el código.
* Solo HTTPS (TLS 1.2 o superior, certificados verificados). La única excepción
  es 127.0.0.1, y solo si se pide expresamente (pruebas).
* No sigue redirecciones e ignora los proxies del sistema y del entorno.
* Tiempo máximo y tamaño máximo de petición y de respuesta.
* Los errores son códigos estables. Del cuerpo de un error solo se conserva el
  código de error de Google si es una palabra corta conocida (p. ej.
  `invalid_grant`); nunca el texto, que podría reflejar un token.
* Los tokens que pasan por aquí se registran en REGISTRY para que no aparezcan
  nunca en registros ni auditoría.

Se separa a propósito de ai_gateway/http_client.py, aunque se parezcan: el
conector no debe importar código del Gateway ni al revés.
"""
from __future__ import annotations

import json
import re
import ssl
import urllib.error
import urllib.request
from urllib.parse import urlencode, urlsplit

from core.redaction import REGISTRY

# Destinos permitidos (comprobados en la documentación oficial, 2026-11-24).
# La página de autorización (accounts.google.com) NO está aquí: se abre en el
# navegador del usuario, nunca desde este cliente.
GOOGLE_ORIGINS = {
    "oauth": "https://oauth2.googleapis.com",
    "gmail": "https://gmail.googleapis.com",
}

DEFAULT_TIMEOUT = 30
DEFAULT_MAX_RESPONSE = 256 * 1024
DEFAULT_MAX_REQUEST = 1024 * 1024
_PATH = re.compile(r"/[A-Za-z0-9/_\-.]{0,200}")
_QUERY_KEY = re.compile(r"[A-Za-z_]{1,32}")
_GOOGLE_CODE = re.compile(r"[a-z_]{1,40}")
_GOOGLE_STATUS = re.compile(r"[A-Z_]{1,40}")


class GoogleError(Exception):
    def __init__(self, code: str, status: int | None = None, google_code: str | None = None):
        super().__init__(code)
        self.code = code
        self.status = status
        self.google_code = google_code  # p. ej. "invalid_grant"; nunca texto libre


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise GoogleError("redirect_refused", code)


def _status_code(status: int) -> str:
    return {400: "bad_request", 401: "unauthorized", 403: "forbidden", 404: "not_found",
            408: "timeout", 413: "request_too_large", 429: "rate_limited"}.get(
        status, "server_error" if status >= 500 else "http_error")


def _google_code(raw: bytes) -> str | None:
    """Extrae solo el código de error de Google, si tiene forma conocida."""
    try:
        obj = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        return None
    if not isinstance(obj, dict):
        return None
    err = obj.get("error")
    if isinstance(err, str) and _GOOGLE_CODE.fullmatch(err):        # OAuth
        return err
    if isinstance(err, dict):                                       # API de Gmail
        st = err.get("status")
        if isinstance(st, str) and _GOOGLE_STATUS.fullmatch(st):
            return st
    return None


class GoogleClient:
    def __init__(self, *, origins: dict[str, str] | None = None, timeout: int = DEFAULT_TIMEOUT,
                 max_response_bytes: int = DEFAULT_MAX_RESPONSE,
                 max_request_bytes: int = DEFAULT_MAX_REQUEST,
                 allow_loopback_http: bool = False):
        origins = dict(origins or GOOGLE_ORIGINS)
        self._origins = {}
        for name, url in origins.items():
            p = urlsplit(url)
            if p.path not in ("", "/") or p.query or p.fragment or p.username or p.password:
                raise ValueError("origin")
            loopback_http = (allow_loopback_http and p.scheme == "http"
                             and p.hostname == "127.0.0.1")
            if p.scheme != "https" and not loopback_http:
                raise ValueError("origin_not_https")
            self._origins[name] = (p.scheme, p.hostname, p.port)
        self.timeout = timeout
        self.max_response = max_response_bytes
        self.max_request = max_request_bytes
        ctx = ssl.create_default_context()
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        self._opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), _NoRedirect(),
            urllib.request.HTTPSHandler(context=ctx))

    def _url(self, target: str, path: str, query: dict | None) -> str:
        if target not in self._origins:
            raise GoogleError("bad_target")
        if not _PATH.fullmatch(path) or ".." in path or "//" in path:
            raise GoogleError("bad_path")
        scheme, host, port = self._origins[target]
        url = f"{scheme}://{host}" + (f":{port}" if port else "") + path
        if query:
            if not all(isinstance(k, str) and _QUERY_KEY.fullmatch(k) and isinstance(v, str)
                       for k, v in query.items()):
                raise GoogleError("bad_query")
            url += "?" + urlencode(query)
        if (urlsplit(url).scheme, urlsplit(url).hostname, urlsplit(url).port) != (scheme, host, port):
            raise GoogleError("origin_mismatch")
        return url

    def _send(self, method: str, url: str, data: bytes | None, ctype: str | None,
              bearer: str | None, *, max_request: int | None = None,
              timeout: int | None = None) -> dict:
        if data is not None and len(data) > (max_request or self.max_request):
            raise GoogleError("request_too_large")
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Accept", "application/json")
        if ctype:
            req.add_header("Content-Type", ctype)
        if bearer:
            REGISTRY.register(bearer)
            req.add_header("Authorization", f"Bearer {bearer}")
        try:
            with self._opener.open(req, timeout=timeout or self.timeout) as resp:
                raw = resp.read(self.max_response + 1)
                rtype = resp.headers.get("Content-Type", "")
        except GoogleError:
            raise
        except urllib.error.HTTPError as e:
            status = e.code
            try:
                body = e.read(4096)
            except OSError:
                body = b""
            e.close()
            raise GoogleError(_status_code(status), status, _google_code(body)) from None
        except (TimeoutError, ssl.SSLError, urllib.error.URLError, OSError) as e:
            reason = getattr(e, "reason", e)
            if isinstance(reason, ssl.SSLError) or isinstance(e, ssl.SSLError):
                raise GoogleError("tls_error") from None
            if isinstance(reason, TimeoutError) or isinstance(e, TimeoutError):
                raise GoogleError("timeout") from None
            raise GoogleError("connection_failed") from None
        if len(raw) > self.max_response:
            raise GoogleError("response_too_large")
        if not raw.strip():
            return {}   # p. ej. la revocación responde 200 sin cuerpo
        if "json" not in rtype.lower():
            raise GoogleError("not_json")
        try:
            obj = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError):
            raise GoogleError("invalid_json") from None
        if not isinstance(obj, dict):
            raise GoogleError("invalid_json")
        return obj

    def post_form(self, target: str, path: str, fields: dict[str, str]) -> dict:
        """POST application/x-www-form-urlencoded (canje y renovación de tokens, revocación).

        Los secretos van siempre en el cuerpo, nunca en la URL.
        """
        if not all(isinstance(k, str) and isinstance(v, str) for k, v in fields.items()):
            raise GoogleError("bad_fields")
        for k in ("code", "code_verifier", "refresh_token", "token", "client_secret"):
            if fields.get(k):
                REGISTRY.register(fields[k])
        data = urlencode(fields).encode("ascii")
        return self._send("POST", self._url(target, path, None), data,
                          "application/x-www-form-urlencoded", None)

    def get_json(self, target: str, path: str, *, bearer: str) -> dict:
        return self._send("GET", self._url(target, path, None), None, None, bearer)

    def post_media(self, target: str, path: str, data: bytes, ctype: str, *, bearer: str,
                   query: dict | None = None, max_request: int, timeout: int) -> dict:
        """POST con el cuerpo tal cual (subida "media" de Gmail, paso 5). El
        tamaño máximo y el tiempo los fija quien llama, para esta petición."""
        if type(data) is not bytes or ctype not in ("message/rfc822",):
            raise GoogleError("bad_media")
        return self._send("POST", self._url(target, path, query), data, ctype, bearer,
                          max_request=max_request, timeout=timeout)

    def post_json(self, target: str, path: str, body: dict, *, bearer: str,
                  query: dict | None = None) -> dict:
        data = json.dumps(body, ensure_ascii=True, separators=(",", ":")).encode("ascii")
        return self._send("POST", self._url(target, path, query), data,
                          "application/json", bearer)
