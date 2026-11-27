"""Proceso corto que lista los modelos de un proveedor (lo lanza la interfaz).

La interfaz vive en el proceso del Supervisor, que guarda la clave de
aprobación. Para que ese proceso no abra conexiones ni cargue la API key, la
lista de modelos se pide aquí, en un proceso aparte que termina al responder
(decisión del usuario, 2026-11-24).

Salida: una línea JSON por stdout, {"ok": true, "models": [...]} o
{"ok": false, "error": "..."}. Nunca incluye la clave.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import argparse  # noqa: E402
import contextlib  # noqa: E402
import io  # noqa: E402
import json  # noqa: E402

from ai_gateway import providers_config as pc  # noqa: E402
from ai_gateway.cli import CliError, ProviderCli  # noqa: E402
from core import paths  # noqa: E402


def main(argv: list[str]) -> int:
    from common import safe_errors
    safe_errors.install()   # Fase 5: stderr sin mensajes de excepción (pueden llevar contenido)
    ap = argparse.ArgumentParser()
    ap.add_argument("provider")
    ap.add_argument("--data-root")
    ap.add_argument("--audit-key")
    args = ap.parse_args(argv)
    if not pc.PROVIDER_ID.fullmatch(args.provider):
        out = {"ok": False, "error": "Identificador de proveedor no válido."}
    else:
        data = paths.DataPaths(Path(args.data_root)) if args.data_root else \
            paths.production_data()
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                ids = ProviderCli(data, audit_key=args.audit_key).models(args.provider)
            out = {"ok": True, "models": ids}
        except CliError as e:
            out = {"ok": False, "error": str(e)}
        except Exception as e:  # noqa: BLE001 - se informa del tipo, sin detalles
            out = {"ok": False, "error": f"Error inesperado ({e.__class__.__name__})."}
    sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
