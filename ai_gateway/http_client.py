"""Cliente HTTP endurecido para hablar con proveedores de IA (solo stdlib).

SEGURIDAD:
* Fijado al origen configurado: cada petición debe ir al mismo esquema, host y
  puerto que la dirección base del proveedor. Cualquier otra URL se rechaza.
* No sigue redirecciones (un proveedor comprometido no puede desviarnos a otro
  sitio, ni hacernos reenviar la API key).
* Ignora los proxies del sistema y del entorno (HTTP_PROXY, etc.).
* Verificación TLS obligatoria con el almacén de certificados por defecto.
* Tiempo máximo y tamaño máximo de respuesta; el exceso se corta sin leerlo.
* Los errores devuelven códigos estables, nunca el cuerpo de la respuesta (que
  podría contener la clave reflejada) ni cabeceras.
"""
from __future__ import annotations

import json
import ssl
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from core.redaction import REGISTRY


class ProviderError(Exception):
    def __init__(self, code: str, status: int | None = None, detail: dict | None = None):
        super().__init__(code)
        self.code = code
        self.status = status
        # Solo metadatos seguros (códigos y longitudes), nunca contenido.
        self.detail = detail or {}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ProviderError("redirect_refused", code)


def _status_code(status: int) -> str:
    return {400: "bad_request", 401: "unauthorized", 403: "forbidden", 404: "not_found",
            408: "timeout", 413: "request_too_large", 422: "unprocessable",
            429: "rate_limited"}.get(status, "server_error" if status >= 500 else "http_error")


# Regla del usuario: la IA no habla jamás con la API de Gmail ni con el inicio de
# sesión de Google (solo los usa el conector). Se comprueba al validar la
# configuración y otra vez aquí, por si el archivo se editó a mano.
MAIL_ACCOUNT_HOSTS = frozenset({
    "gmail.googleapis.com", "oauth2.googleapis.com", "accounts.google.com",
    "www.googleapis.com", "oauth2.google.com", "mail.google.com",
})

AUTH_STYLES = ("bearer", "x-api-key")
# Cabeceras fijas que un dialecto puede añadir (nunca las elige el proveedor ni la IA).
ALLOWED_EXTRA_HEADERS = frozenset({"anthropic-version"})


class PinnedClient:
    def __init__(self, base_url: str, *, api_key: str | None, timeout: int,
                 max_response_bytes: int, auth: str = "bearer",
                 extra_headers: dict | None = None):
        if auth not in AUTH_STYLES:
            raise ValueError("auth")
        extra_headers = dict(extra_headers or {})
        if set(extra_headers) - ALLOWED_EXTRA_HEADERS:
            raise ValueError("extra_headers")
        self.base = urlsplit(base_url)
        if (self.base.hostname or "").lower().rstrip(".") in MAIL_ACCOUNT_HOSTS:
            raise ValueError("mail_host_not_allowed")
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_bytes = max_response_bytes
        self._auth = auth
        self._extra = extra_headers
        self._key = api_key
        if api_key:
            REGISTRY.register(api_key)
        handlers = [urllib.request.ProxyHandler({}), _NoRedirect()]
        if self.base.scheme == "https":
            ctx = ssl.create_default_context()
            ctx.minimum_version = ssl.TLSVersion.TLSv1_2
            handlers.append(urllib.request.HTTPSHandler(context=ctx))
        self._opener = urllib.request.build_opener(*handlers)

    def _url(self, path: str) -> str:
        if not path.startswith("/") or ".." in path or "//" in path or "?" in path:
            raise ProviderError("bad_path")
        url = self.base_url + path
        p = urlsplit(url)
        if (p.scheme, p.hostname, p.port) != (self.base.scheme, self.base.hostname, self.base.port):
            raise ProviderError("origin_mismatch")
        return url

    def request(self, method: str, path: str, body: dict | None = None) -> dict:
        if method not in ("GET", "POST"):
            raise ProviderError("bad_method")
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self._url(path), data=data, method=method)
        req.add_header("Accept", "application/json")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        for name, value in self._extra.items():
            req.add_header(name, value)
        if self._key:
            if self._auth == "x-api-key":
                req.add_header("x-api-key", self._key)
            else:
                req.add_header("Authorization", f"Bearer {self._key}")
        try:
            with self._opener.open(req, timeout=self.timeout) as resp:
                raw = resp.read(self.max_bytes + 1)
                ctype = resp.headers.get("Content-Type", "")
        except ProviderError:
            raise
        except urllib.error.HTTPError as e:
            status = e.code
            e.close()
            raise ProviderError(_status_code(status), status) from None
        except (TimeoutError, ssl.SSLError, urllib.error.URLError, OSError) as e:
            reason = getattr(e, "reason", e)
            if isinstance(reason, ssl.SSLError) or isinstance(e, ssl.SSLError):
                raise ProviderError("tls_error") from None
            if isinstance(reason, TimeoutError) or isinstance(e, TimeoutError):
                raise ProviderError("timeout") from None
            raise ProviderError("connection_failed") from None
        if len(raw) > self.max_bytes:
            raise ProviderError("response_too_large")
        if "json" not in ctype.lower():
            raise ProviderError("not_json")
        try:
            obj = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError):
            raise ProviderError("invalid_json") from None
        if not isinstance(obj, dict):
            raise ProviderError("invalid_json")
        return obj
