"""Protocolo de comunicación entre procesos de Automato.

Este módulo lo usan TODOS los procesos, incluido el AI Worker aislado. Por eso
vive en common/ (el único paquete, junto con ai_engine/, que el AppContainer
puede leer) y solo depende de la biblioteca estándar.

Formato de trama:  [4 bytes longitud big-endian][JSON UTF-8]
Sobre (envelope):  {"v": 1, "seq": <int>, "type": <str>, "body": <object>}

SEGURIDAD:
* La longitud se comprueba ANTES de leer el contenido: un emisor no puede
  forzarnos a reservar memoria arbitraria.
* JSON estricto: UTF-8 válido, sin claves duplicadas, sin NaN/Infinity, sin
  números en coma flotante, enteros acotados y profundidad máxima.
* El sobre debe tener exactamente las 4 claves; cualquier otra se rechaza.
* `seq` debe ser exactamente el siguiente esperado: detecta mensajes repetidos,
  reordenados o inyectados.
* Cualquier violación lanza ProtocolError; quien la recibe debe cerrar el canal.

Los canales son pipes anónimos heredados: no existe ningún nombre ni endpoint
que otro proceso pueda abrir, así que no hace falta autenticar al otro extremo
(solo quien recibió el handle al nacer puede usarlo).
"""
from __future__ import annotations

import json
import os
import threading

PROTOCOL_VERSION = 1
MAX_DEPTH = 8
MAX_INT_DIGITS = 15
ENVELOPE_KEYS = frozenset({"v", "seq", "type", "body"})


class ProtocolError(Exception):
    """Violación del protocolo. `code` es un identificador estable y seguro
    de registrar (nunca contiene datos del mensaje)."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class ChannelClosed(Exception):
    pass


def _no_duplicates(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ProtocolError("duplicate_key")
        obj[key] = value
    return obj


def _reject_constant(_name):
    raise ProtocolError("non_finite_number")


def _reject_float(_text):
    raise ProtocolError("float_not_allowed")


def _bounded_int(text: str) -> int:
    if len(text.lstrip("-")) > MAX_INT_DIGITS:
        raise ProtocolError("int_too_large")
    return int(text)


def _depth(obj, level: int = 1) -> int:
    if level > MAX_DEPTH:
        raise ProtocolError("too_deep")
    if isinstance(obj, dict):
        for v in obj.values():
            _depth(v, level + 1)
    elif isinstance(obj, list):
        for v in obj:
            _depth(v, level + 1)
    return level


def strict_loads(data: bytes):
    try:
        text = data.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        raise ProtocolError("invalid_utf8") from None
    try:
        obj = json.loads(text, object_pairs_hook=_no_duplicates,
                         parse_constant=_reject_constant, parse_float=_reject_float,
                         parse_int=_bounded_int)
    except ProtocolError:
        raise
    except RecursionError:
        raise ProtocolError("too_deep") from None
    except (ValueError, TypeError):
        raise ProtocolError("invalid_json") from None
    _depth(obj)
    try:
        # Fase 5 (3): "\ud800" escapado es JSON válido pero no UTF-8. Si pasara,
        # canonical_dumps (envío, hashes) fallaría más tarde con UnicodeEncodeError.
        canonical_dumps(obj)
    except (UnicodeEncodeError, ValueError):
        raise ProtocolError("invalid_unicode") from None
    return obj


def canonical_dumps(obj) -> bytes:
    """Serialización canónica (orden de claves fijo). Se usa para los hashes
    que vinculan una aprobación humana a un contenido exacto."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


class Channel:
    """Canal bidireccional sobre dos descriptores (lectura y escritura).

    send() es seguro entre hilos. recv() debe llamarse desde un único hilo.
    """

    def __init__(self, read_fd: int, write_fd: int, *, max_in: int, max_out: int,
                 allowed_in: frozenset[str] | None = None):
        self._r = read_fd
        self._w = write_fd
        self.max_in = max_in
        self.max_out = max_out
        self.allowed_in = allowed_in
        self._seq_in = 0
        self._seq_out = 0
        self._lock = threading.Lock()
        self.closed = False

    # -- envío
    def send(self, msg_type: str, body: dict) -> None:
        with self._lock:
            self._seq_out += 1
            payload = canonical_dumps({"v": PROTOCOL_VERSION, "seq": self._seq_out,
                                       "type": msg_type, "body": body})
            if len(payload) > self.max_out:
                raise ProtocolError("outgoing_too_large")
            self.send_raw(len(payload).to_bytes(4, "big") + payload)

    def send_raw(self, data: bytes) -> None:
        """Escribe bytes tal cual. Solo los dobles de prueba maliciosos lo usan
        directamente para fabricar tramas inválidas."""
        view = memoryview(data)
        try:
            while view:
                n = os.write(self._w, view)
                view = view[n:]
        except OSError:
            self.closed = True
            raise ChannelClosed() from None

    # -- recepción
    def _read_exact(self, n: int) -> bytes:
        chunks = []
        remaining = n
        while remaining:
            try:
                chunk = os.read(self._r, min(remaining, 65536))
            except OSError:
                chunk = b""
            if not chunk:
                self.closed = True
                if remaining == n and not chunks:
                    raise ChannelClosed()
                raise ProtocolError("truncated_frame")
            chunks.append(chunk)
            remaining -= len(chunk)
        return b"".join(chunks)

    def recv(self) -> tuple[str, dict]:
        header = self._read_exact(4)
        length = int.from_bytes(header, "big")
        if length == 0:
            raise ProtocolError("empty_frame")
        if length > self.max_in:
            # No se lee el contenido: el canal queda inservible y debe cerrarse.
            raise ProtocolError("frame_too_large")
        msg = strict_loads(self._read_exact(length))
        if not isinstance(msg, dict) or set(msg.keys()) != ENVELOPE_KEYS:
            raise ProtocolError("bad_envelope")
        if msg["v"] != PROTOCOL_VERSION or type(msg["v"]) is not int:
            raise ProtocolError("bad_version")
        if type(msg["seq"]) is not int or msg["seq"] != self._seq_in + 1:
            raise ProtocolError("bad_sequence")
        if not isinstance(msg["type"], str) or not isinstance(msg["body"], dict):
            raise ProtocolError("bad_envelope")
        if self.allowed_in is not None and msg["type"] not in self.allowed_in:
            raise ProtocolError("unexpected_type")
        self._seq_in += 1
        return msg["type"], msg["body"]

    def close(self) -> None:
        self.closed = True
        for fd in (self._r, self._w):
            try:
                os.close(fd)
            except OSError:
                pass
