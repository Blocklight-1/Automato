"""Cliente del proceso lector de tablas (Fase 6, paso 2). Vive en el Supervisor.

El Supervisor abre SOLO el archivo que eligió el usuario, comprueba su tamaño y
pasa los bytes al lector aislado (tables/reader_host.py) por un pipe anónimo.
La respuesta es de un proceso que pudo ser comprometido por el archivo: aquí se
revalida entera, con un esquema cerrado y los mismos límites, antes de usarla.
"""
from __future__ import annotations

import base64
import hashlib
import msvcrt
import os
import threading
from pathlib import Path

from common.ipc import Channel, ChannelClosed, ProtocolError
from core import paths, winsec
from core.i18n import N_
from core.i18n import t as tr
from tables.readers import (MAX_CELL_CHARS, MAX_COLS, MAX_FILE_BYTES, MAX_ROWS,
                            MAX_TOTAL_CHARS)

PRODUCTION_READER_APPCONTAINER = "Automato.TableReader"
READER_SCRIPT = paths.CODE_ROOT / "tables" / "reader_host.py"
READER_MEMORY = 384 * 1024 * 1024
TIMEOUT = 30.0
MAX_FROM_READER = 16 * 1024 * 1024
MAX_TO_READER = (MAX_FILE_BYTES * 4) // 3 + 64 * 1024
READER_IN = frozenset({"table", "error"})

# Códigos que el lector puede devolver, con el texto para el usuario. Un código
# desconocido se trata como "unreadable" (no se muestra nada que venga de fuera).
MESSAGES = {
    "file_too_big": N_("El archivo ocupa más de {mb} MB."),
    "empty": N_("El archivo está vacío."),
    "xls_or_encrypted": N_("Este archivo es un Excel antiguo (.xls) o está protegido con "
                           "contraseña. Ábrelo en Excel y guárdalo como .xlsx sin contraseña."),
    "unsupported_type": N_("Solo se admiten archivos .csv y .xlsx."),
    "bad_encoding": N_("No se reconoce la codificación del CSV. Guárdalo como "
                       "\"CSV UTF-8\" desde Excel."),
    "binary_content": N_("El archivo no es un CSV de texto."),
    "bad_csv": N_("El CSV está mal formado (revisa las comillas)."),
    "bad_zip": N_("El archivo .xlsx está dañado."),
    "bad_xml": N_("El archivo .xlsx está dañado."),
    "xml_dtd": N_("El archivo .xlsx tiene contenido no permitido."),
    "not_a_spreadsheet": N_("El archivo .xlsx no contiene ninguna hoja."),
    "no_headers": N_("La primera fila debe tener los nombres de las columnas."),
    "too_many_rows": N_("La tabla tiene más de {rows} filas."),
    "too_many_columns": N_("La tabla tiene más de {cols} columnas."),
    "cell_too_long": N_("Alguna celda tiene más de {chars} caracteres."),
    "too_big": N_("La tabla es demasiado grande."),
    "bad_request": N_("No se ha podido leer el archivo."),
    "unreadable": N_("No se ha podido leer el archivo."),
    "timeout": N_("El archivo ha tardado demasiado en leerse."),
    "reader_failed": N_("No se ha podido leer el archivo."),
    "not_a_file": N_("No se encuentra el archivo."),
}


class TableReadError(Exception):
    def __init__(self, code: str):
        code = code if code in MESSAGES else "unreadable"
        super().__init__(tr(MESSAGES[code], mb=MAX_FILE_BYTES // (1024 * 1024), rows=MAX_ROWS,
                            cols=MAX_COLS, chars=MAX_CELL_CHARS))
        self.code = code


_prepared: dict[str, winsec.AppContainer] = {}
_prepare_lock = threading.Lock()


def prepare(ac_name: str = PRODUCTION_READER_APPCONTAINER) -> winsec.AppContainer:
    """Crea el AppContainer del lector (sin capacidades) y le da lectura SOLO
    del runtime embebido, common/ y tables/. Una vez por proceso."""
    with _prepare_lock:
        if ac_name not in _prepared:
            container = winsec.ensure_appcontainer(ac_name)
            sid = container.sid
            winsec.grant_read(paths.RUNTIME_DIR, sid)
            winsec.grant_read(paths.CODE_ROOT, sid, recursive=False)
            winsec.grant_read(paths.CODE_ROOT / "common", sid)
            winsec.grant_read(paths.CODE_ROOT / "tables", sid)
            _prepared[ac_name] = container
        return _prepared[ac_name]


def load_file(path: Path) -> bytes:
    """Lee el archivo elegido por el usuario, con el límite de tamaño."""
    try:
        if not path.is_file():
            raise TableReadError("not_a_file")
        with open(path, "rb") as f:
            raw = f.read(MAX_FILE_BYTES + 1)
    except OSError:
        raise TableReadError("not_a_file") from None
    if len(raw) > MAX_FILE_BYTES:
        raise TableReadError("file_too_big")
    return raw


def validate_table(body: dict) -> dict:
    """Esquema cerrado de la respuesta del lector (que puede ser hostil)."""
    def bad():
        raise TableReadError("reader_failed")
    if set(body) != {"format", "headers", "rows", "dates"} or body["format"] not in ("csv", "xlsx"):
        bad()
    headers, rows, dates = body["headers"], body["rows"], body["dates"]
    if not (isinstance(headers, list) and 0 < len(headers) <= MAX_COLS):
        bad()
    if not (isinstance(rows, list) and len(rows) <= MAX_ROWS):
        bad()
    width, total = len(headers), 0
    for row in [headers, *rows]:
        if not (isinstance(row, list) and len(row) == width):
            bad()
        for cell in row:
            if not (isinstance(cell, str) and len(cell) <= MAX_CELL_CHARS):
                bad()
            total += len(cell)
    if total > MAX_TOTAL_CHARS or not any(headers):
        bad()
    if not (isinstance(dates, list) and len(dates) <= len(rows) * width):
        bad()
    for d in dates:
        if not (isinstance(d, list) and len(d) == 2 and all(type(i) is int for i in d)
                and 0 <= d[0] < len(rows) and 0 <= d[1] < width):
            bad()
    return {"format": body["format"], "headers": headers, "rows": rows, "dates": dates}


def _read_isolated(raw: bytes, filename: str, container: winsec.AppContainer,
                   timeout: float) -> dict:
    """Lee la tabla en el proceso aislado. Lanza TableReadError."""
    if len(raw) > MAX_FILE_BYTES:
        raise TableReadError("file_too_big")
    r_in, w_in = os.pipe()     # supervisor -> lector
    r_out, w_out = os.pipe()   # lector -> supervisor
    null = os.open(os.devnull, os.O_WRONLY)
    child = [msvcrt.get_osfhandle(fd) for fd in (r_in, w_out, null)]
    for h in child:
        winsec.make_inheritable(h)
    try:
        proc = winsec.launch_in_appcontainer(
            container, paths.RUNTIME_PYTHON, ["-I", "-B", str(READER_SCRIPT)],
            stdin=child[0], stdout=child[1], stderr=child[2],
            env=winsec.sanitized_env(minimal=True), cwd=paths.RUNTIME_DIR,
            memory_limit=READER_MEMORY)
    except OSError:
        for fd in (r_in, w_in, r_out, w_out, null):
            os.close(fd)
        raise TableReadError("reader_failed") from None
    finally:
        for h in child:
            try:
                os.set_handle_inheritable(h, False)
            except OSError:
                pass
    for fd in (r_in, w_out, null):
        os.close(fd)
    channel = Channel(r_out, w_in, max_in=MAX_FROM_READER, max_out=MAX_TO_READER,
                      allowed_in=READER_IN)
    result: dict = {}

    def talk():
        try:
            channel.send("read", {"name": filename[-260:],
                                  "data": base64.b64encode(raw).decode("ascii")})
            result["msg"] = channel.recv()
        except (ChannelClosed, ProtocolError, OSError):
            result["msg"] = None
    t = threading.Thread(target=talk, daemon=True)
    t.start()
    t.join(timeout)
    timed_out = t.is_alive()
    proc.close()          # termina el lector si sigue vivo y cierra su Job
    channel.close()       # desbloquea el hilo si seguía esperando
    t.join(2)
    if timed_out:
        raise TableReadError("timeout")
    msg = result.get("msg")
    if not msg:
        raise TableReadError("reader_failed")
    kind, body = msg
    if kind == "error":
        code = body.get("code") if set(body) == {"code"} else None
        raise TableReadError(code if isinstance(code, str) else "reader_failed")
    return validate_table(body)


def read_file(path: Path, *, audit=None, ac_name: str = PRODUCTION_READER_APPCONTAINER,
              timeout: float = TIMEOUT) -> dict:
    """Lee el archivo elegido por el usuario. Audita solo el hash, tamaños y el
    resultado (nunca el contenido ni el nombre del archivo)."""
    raw = b""
    try:
        raw = load_file(Path(path))
        table = _read_isolated(raw, Path(path).name, prepare(ac_name), timeout)
    except TableReadError as e:
        if audit:
            audit.write("table_rejected", code=e.code, size=len(raw))
        raise
    if audit:
        audit.write("table_read", format=table["format"], size=len(raw),
                    sha256=hashlib.sha256(raw).hexdigest(),
                    rows=len(table["rows"]), cols=len(table["headers"]))
    return table
