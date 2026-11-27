"""Errores sin contenido para los registros de stderr (Fase 5, paso 5).

Un traceback normal incluye el MENSAJE de la excepción, y un mensaje puede
llevar un correo, una dirección o un texto (p. ej., un KeyError o un
ValueError con el valor). Aquí solo se escribe el tipo, el código estable si lo
hay (ProtocolError, ValidationError...) y dónde ocurrió: archivo:línea:función.

Lo usan todos los procesos, incluido el Worker (solo puede leer common/).
"""
from __future__ import annotations

import re
import sys
import threading
import traceback
from pathlib import Path

PREFIX = "[automato] "
_CODE = re.compile(r"[a-z0-9_:.\-]{1,64}")
# Lo único que el Bridge copia del stderr del Worker (que es hostil).
SAFE_LINE = re.compile(r"\[automato\] [A-Za-z_][A-Za-z0-9_.]{0,80}( \([a-z0-9_:.\-]{1,64}\))?"
                       r"( en [A-Za-z0-9_.:<> \-]{1,600})?")


def describe(exc_type, exc, tb) -> str:
    code = getattr(exc, "code", None)
    code = f" ({code})" if isinstance(code, str) and _CODE.fullmatch(code) else ""
    frames = traceback.extract_tb(tb)[-6:]
    where = " <- ".join(f"{Path(f.filename).name}:{f.lineno}:{f.name}" for f in reversed(frames))
    return f"{PREFIX}{exc_type.__name__}{code}" + (f" en {where}" if where else "") + "\n"


def install(stream=None) -> None:
    """Sustituye los volcados de excepciones no capturadas (proceso e hilos)."""
    def write(text: str) -> None:
        out = stream or sys.stderr
        try:
            out.write(text)
            out.flush()
        except (OSError, ValueError, AttributeError):
            pass

    sys.excepthook = lambda t, e, tb: write(describe(t, e, tb))
    threading.excepthook = lambda a: write(describe(a.exc_type, a.exc_value, a.exc_traceback))
