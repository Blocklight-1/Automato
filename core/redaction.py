"""Eliminación de secretos antes de escribir registros o mostrar errores.

Dos mecanismos:
1. Registro de secretos conocidos: cada proceso registra los valores secretos
   que carga (claves, tokens) y se sustituyen literalmente.
2. Patrones de formatos habituales de credenciales, para secretos que el
   proceso no conoce (p. ej. una API key que aparezca dentro de un texto).

Límite honesto: un secreto desconocido con un formato no previsto no se
detectaría por patrón. Por eso, además, el registro de auditoría NUNCA guarda
el contenido de los mensajes (solo hashes y longitudes).
"""
from __future__ import annotations

import re
import threading

REDACTED = "[REDACTADO]"

_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_\-]{16,}"),                 # OpenAI y compatibles
    re.compile(r"nvapi-[A-Za-z0-9_\-]{16,}"),              # NVIDIA
    re.compile(r"ya29\.[A-Za-z0-9_\-\.]{16,}"),            # Google access token
    re.compile(r"1//[A-Za-z0-9_\-]{20,}"),                 # Google refresh token
    re.compile(r"GOCSPX-[A-Za-z0-9_\-]{10,}"),             # Google client secret
    re.compile(r"AIza[0-9A-Za-z_\-]{30,}"),                # Google API key
    re.compile(r"(?i)bearer\s+[A-Za-z0-9_\-\.=]{12,}"),
    re.compile(r"(?i)(?:api[_-]?key|token|secret|password|contraseña|passwd)"
               r"(\"?\s*[:=]\s*\"?)[^\s\",}]{6,}"),
    re.compile(r"eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"),  # JWT
]


class SecretRegistry:
    def __init__(self):
        self._secrets: set[str] = set()
        self._lock = threading.Lock()

    def register(self, value: str | bytes) -> None:
        if isinstance(value, bytes):
            candidates = {value.hex()}
            try:
                candidates.add(value.decode("utf-8"))
            except UnicodeDecodeError:
                pass
        else:
            candidates = {value}
        with self._lock:
            self._secrets.update(c for c in candidates if len(c) >= 6)

    def redact(self, text: str) -> str:
        with self._lock:
            secrets = sorted(self._secrets, key=len, reverse=True)
        for s in secrets:
            if s in text:
                text = text.replace(s, REDACTED)
        for pat in _PATTERNS:
            text = pat.sub(REDACTED, text)
        return text


REGISTRY = SecretRegistry()


def redact(text: str) -> str:
    return REGISTRY.redact(text)


def redact_obj(obj, max_str: int = 300):
    """Redacta recursivamente y acorta cadenas largas."""
    if isinstance(obj, str):
        out = REGISTRY.redact(obj)
        return out if len(out) <= max_str else out[:max_str] + "…"
    if isinstance(obj, dict):
        return {redact_obj(k, 80): redact_obj(x, max_str) for k, x in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [redact_obj(x, max_str) for x in obj[:50]]
    if obj is None or isinstance(obj, (bool, int)):
        return obj
    return redact_obj(str(obj), max_str)
