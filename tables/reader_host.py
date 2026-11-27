"""Proceso lector de tablas (Fase 6, paso 2; decisión P1 del usuario, 2026-11-27).

Se ejecuta en un AppContainer SIN capacidades (sin red, sin archivos, sin
Credential Manager) y en un Job con límite de memoria y un solo proceso. Solo
puede leer common/ y tables/. Recibe UN mensaje "read" con los bytes del
archivo, contesta UN mensaje "table" o "error" y termina.

Si un archivo malicioso explotara un fallo del lector, se quedaría aquí dentro:
lejos de la clave que firma las aprobaciones (Supervisor) y de los secretos.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import base64  # noqa: E402
import binascii  # noqa: E402
import os  # noqa: E402

from common.ipc import Channel, ChannelClosed, ProtocolError  # noqa: E402
from tables.readers import MAX_FILE_BYTES, TableError, read_table  # noqa: E402

# Base64 del archivo más el nombre y el JSON.
MAX_IN = (MAX_FILE_BYTES * 4) // 3 + 64 * 1024
MAX_OUT = 16 * 1024 * 1024
HOST_IN = frozenset({"read"})


def handle(body: dict) -> tuple[str, dict]:
    name, data = body.get("name"), body.get("data")
    if not (isinstance(name, str) and len(name) <= 260 and isinstance(data, str)):
        return "error", {"code": "bad_request"}
    try:
        raw = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        return "error", {"code": "bad_request"}
    try:
        return "table", read_table(raw, name)
    except TableError as e:
        return "error", {"code": e.code}
    except MemoryError:
        return "error", {"code": "too_big"}
    except RecursionError:
        return "error", {"code": "unreadable"}
    except Exception:  # noqa: BLE001 - cualquier otro fallo: sin detalles del contenido
        return "error", {"code": "unreadable"}


def main() -> int:
    from common import safe_errors
    safe_errors.install()   # stderr sin mensajes de excepción (pueden llevar contenido)
    out_fd = os.dup(1)
    os.dup2(2, 1)           # stdout es el canal: cualquier print accidental va a stderr
    sys.stdout = sys.stderr
    channel = Channel(0, out_fd, max_in=MAX_IN, max_out=MAX_OUT, allowed_in=HOST_IN)
    try:
        _type, body = channel.recv()
    except (ChannelClosed, ProtocolError):
        return 1
    kind, reply = handle(body)
    try:
        channel.send(kind, reply)
    except ProtocolError:   # la respuesta supera MAX_OUT
        channel._seq_out -= 1  # noqa: SLF001 - send() ya lo había contado sin enviar nada
        channel.send("error", {"code": "too_big"})
    return 0


if __name__ == "__main__":
    sys.exit(main())
