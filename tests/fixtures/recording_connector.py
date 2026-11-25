"""DOBLE DE PRUEBA — conector que registra lo que ejecutaría.

Usa el anfitrión de conectores REAL (connectors/host.py, con todas sus
comprobaciones de aprobación); solo sustituye el backend de Gmail por uno que
anota en <data>/connector/recorded.jsonl cada operación que llega a ejecutarse.
Así las pruebas pueden demostrar qué se habría creado y qué no.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import json  # noqa: E402

from connectors import host  # noqa: E402
from connectors.base import Backend  # noqa: E402


class RecordingBackend(Backend):
    name = "recording"
    operations = frozenset({"gmail.create_draft", "gmail.send", "mail.open_compose"})

    def __init__(self, path: Path):
        self.path = path

    def execute(self, operation: str, args: dict) -> tuple[bool, str]:
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"operation": operation, "args": args}, ensure_ascii=False) + "\n")
        return True, "recorded"


def main() -> int:
    key = host.read_init()
    args = host.parse_args()
    backend = RecordingBackend(Path(args.data_root) / "connector" / "recorded.jsonl")
    return host.ConnectorHost(args, backend, key).run()


if __name__ == "__main__":
    sys.exit(main())
