"""AI Worker: proceso que alojará el motor de IA.

Se ejecuta DENTRO de un AppContainer sin capabilities:
  * sin red (en la Fase 2 las llamadas al proveedor las hará el AI Gateway),
  * sin acceso a los archivos del usuario, al Credential Manager ni a otros
    procesos,
  * dentro de un Job Object que le impide crear procesos hijos.

Solo puede leer common/ y ai_engine/ (más el Python embebido) y solo puede
hablar con el Security Bridge a través de sus stdin/stdout.

Fase 1: todavía no hay ningún proveedor de IA. El Worker completa el
protocolo y responde a cada tarea con `no_provider_configured`. No simula
respuestas de IA.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from common.ipc import Channel, ChannelClosed, ProtocolError  # noqa: E402

MAX_IN = 64 * 1024
MAX_OUT = 64 * 1024
BRIDGE_IN = frozenset({"welcome", "task", "verdict"})


def open_channel() -> Channel:
    # stdout es el canal: cualquier print accidental iría a stderr.
    import os
    out_fd = os.dup(1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    return Channel(0, out_fd, max_in=MAX_IN, max_out=MAX_OUT, allowed_in=BRIDGE_IN)


def main() -> int:
    channel = open_channel()
    channel.send("hello", {"component": "ai_worker", "protocol": 1})
    try:
        msg_type, _ = channel.recv()
        if msg_type != "welcome":
            return 2
        while True:
            msg_type, body = channel.recv()
            if msg_type == "task":
                channel.send("task_failed", {"task_id": body.get("task_id", ""),
                                             "code": "no_provider_configured"})
    except ChannelClosed:
        return 0
    except ProtocolError:
        return 2


if __name__ == "__main__":
    sys.exit(main())
