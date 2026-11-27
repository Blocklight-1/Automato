"""Lectores de tablas CSV y XLSX (Fase 6, paso 2). Solo biblioteca estándar.

SEGURIDAD: el archivo es un dato HOSTIL. Este módulo se ejecuta dentro del
proceso lector aislado (tables/reader_host.py, AppContainer sin capacidades),
nunca en el Supervisor. Aun así, se defiende solo:

* Límites de tamaño, descompresión, filas, columnas, caracteres por celda y
  caracteres en total. Si se supera alguno, se rechaza el archivo ENTERO.
* XLSX: solo valores. Las fórmulas no se evalúan (se toma el último valor
  guardado); macros, enlaces externos, imágenes y el resto del paquete se
  ignoran. El XML se lee con expat SIN DTD ni entidades (XXE, "billion laughs").
* El .xls antiguo y los .xlsx cifrados (ambos son OLE) se rechazan.

El resultado son solo textos: {"format", "headers", "rows", "dates"}. "dates"
lista las celdas [fila, columna] (índices de "rows") numéricas con formato de
fecha u hora en Excel; su conversión se hace más adelante (paso 3).
"""
from __future__ import annotations

import csv
import io
import re
import zipfile
import zlib
from xml.parsers import expat

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_UNZIPPED_BYTES = 50 * 1024 * 1024
MAX_ZIP_ENTRIES = 2000
MAX_ROWS = 5000            # sin contar la cabecera
MAX_COLS = 50
MAX_CELL_CHARS = 2000
MAX_TOTAL_CHARS = 2_000_000
MAX_SHARED_STRINGS = 300_000

OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
ZIP_MAGIC = b"PK\x03\x04"


class TableError(Exception):
    """Archivo rechazado. `code` es estable y no lleva contenido del archivo."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


# ---------------------------------------------------------------- común
class _Builder:
    """Acumula filas con todos los límites. Los índices son 0 = cabecera."""

    def __init__(self):
        self.rows: list[list[str]] = []
        self.dates: set[tuple[int, int]] = set()
        self.total = 0

    def put(self, r: int, c: int, value: str, is_date: bool = False) -> None:
        if value == "":
            return
        if c >= MAX_COLS:
            raise TableError("too_many_columns")
        if r > MAX_ROWS:
            raise TableError("too_many_rows")
        if len(value) > MAX_CELL_CHARS:
            raise TableError("cell_too_long")
        self.total += len(value)
        if self.total > MAX_TOTAL_CHARS:
            raise TableError("too_big")
        while len(self.rows) <= r:
            self.rows.append([])
        row = self.rows[r]
        if len(row) <= c:
            row.extend([""] * (c + 1 - len(row)))
        row[c] = value
        # Una celda repetida en el XML sustituye a la anterior (también su fecha).
        if is_date and r > 0:
            self.dates.add((r - 1, c))
        else:
            self.dates.discard((r - 1, c))

    def result(self, fmt: str) -> dict:
        while self.rows and not any(self.rows[-1]):
            self.rows.pop()
        if not self.rows or not any(self.rows[0]):
            raise TableError("no_headers")
        width = max(len(r) for r in self.rows)
        rows = [r + [""] * (width - len(r)) for r in self.rows]
        dates = [[r, c] for r, c in sorted(self.dates) if r < len(rows) - 1]
        return {"format": fmt, "headers": rows[0], "rows": rows[1:], "dates": dates}


def read_table(raw: bytes, filename: str) -> dict:
    """Punto de entrada: decide el formato por el CONTENIDO (y la extensión)."""
    if not isinstance(raw, (bytes, bytearray)):
        raise TableError("unreadable")
    if len(raw) > MAX_FILE_BYTES:
        raise TableError("file_too_big")
    if not raw:
        raise TableError("empty")
    ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    if raw.startswith(OLE_MAGIC):
        raise TableError("xls_or_encrypted")
    if raw.startswith(ZIP_MAGIC):
        if ext not in ("xlsx", "xlsm"):
            raise TableError("unsupported_type")
        return read_xlsx(bytes(raw))
    if ext in ("csv", "txt"):
        return read_csv(bytes(raw))
    if ext in ("xls", "xlsx", "xlsm"):
        raise TableError("xls_or_encrypted" if ext == "xls" else "unreadable")
    raise TableError("unsupported_type")


# ---------------------------------------------------------------- CSV
def _decode(raw: bytes) -> str:
    if raw.startswith(b"\xef\xbb\xbf"):
        try:
            return raw[3:].decode("utf-8")
        except UnicodeDecodeError:
            raise TableError("bad_encoding") from None
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    try:
        return raw.decode("cp1252")   # estricto: los bytes sin definir fallan
    except UnicodeDecodeError:
        raise TableError("bad_encoding") from None


def _delimiter(text: str) -> str:
    first = text.split("\n", 1)[0]
    # Fuera de comillas, para no contar separadores dentro de un texto.
    outside = re.sub(r'"[^"]*"', "", first)
    return ";" if outside.count(";") >= outside.count(",") and ";" in outside else ","


def read_csv(raw: bytes) -> dict:
    text = _decode(raw)
    if "\x00" in text:
        raise TableError("binary_content")
    b = _Builder()
    old = csv.field_size_limit()
    csv.field_size_limit(MAX_CELL_CHARS + 1)
    try:
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=_delimiter(text),
                            strict=True)
        for r, row in enumerate(reader):
            if r > MAX_ROWS and any(row):
                raise TableError("too_many_rows")
            for c, cell in enumerate(row):
                b.put(r, c, cell.strip())
    except csv.Error:
        raise TableError("bad_csv") from None
    finally:
        csv.field_size_limit(old)
    return b.result("csv")


# ---------------------------------------------------------------- XLSX
def _parse_xml(data: bytes, start=None, end=None, chars=None) -> None:
    """expat sin DTD ni entidades. Los manejadores reciben nombres SIN espacio
    de nombres (la parte tras ':' o '}')."""
    p = expat.ParserCreate(namespace_separator="}")

    def forbid(*_a):
        raise TableError("xml_dtd")
    p.StartDoctypeDeclHandler = forbid
    p.EntityDeclHandler = forbid
    p.ExternalEntityRefHandler = forbid
    p.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    if start:
        p.StartElementHandler = lambda n, a: start(n.rsplit("}", 1)[-1], a)
    if end:
        p.EndElementHandler = lambda n: end(n.rsplit("}", 1)[-1])
    if chars:
        p.CharacterDataHandler = chars
    try:
        p.Parse(data, True)
    except expat.ExpatError:
        raise TableError("bad_xml") from None


class _Zip:
    def __init__(self, raw: bytes):
        try:
            self.z = zipfile.ZipFile(io.BytesIO(raw))
            infos = self.z.infolist()
        except (zipfile.BadZipFile, ValueError, OSError, EOFError, zlib.error,
                NotImplementedError, RuntimeError, zipfile.LargeZipFile):
            raise TableError("bad_zip") from None
        if len(infos) > MAX_ZIP_ENTRIES:
            raise TableError("bad_zip")
        if any(i.flag_bits & 0x1 for i in infos):
            raise TableError("xls_or_encrypted")
        self.names = {i.filename for i in infos}
        self.budget = MAX_UNZIPPED_BYTES

    def read(self, name: str, required: bool = True) -> bytes | None:
        if name not in self.names:
            if required:
                raise TableError("not_a_spreadsheet")
            return None
        try:
            with self.z.open(name) as f:
                data = f.read(self.budget + 1)
        except (zipfile.BadZipFile, NotImplementedError, ValueError, OSError,
                EOFError, RuntimeError, zipfile.LargeZipFile, zlib.error):
            raise TableError("bad_zip") from None
        # Bomba ZIP: se cuenta lo REALMENTE descomprimido, no lo declarado.
        self.budget -= len(data)
        if self.budget < 0:
            raise TableError("too_big")
        return data


def _first_sheet(z: _Zip) -> str:
    rid = None

    def wb(name, attrs):
        nonlocal rid
        if name == "sheet" and rid is None:
            rid = next((v for k, v in attrs.items() if k.rsplit("}", 1)[-1] == "id"), None)
    _parse_xml(z.read("xl/workbook.xml"), start=wb)
    target = None
    rels = z.read("xl/_rels/workbook.xml.rels", required=False)
    if rid and rels:
        def rel(name, attrs):
            nonlocal target
            if name == "Relationship" and attrs.get("Id") == rid:
                target = attrs.get("Target", "")
        _parse_xml(rels, start=rel)
    if target:
        target = target.lstrip("/")
        path = target if target.startswith("xl/") else "xl/" + target
        # Solo una hoja dentro de xl/worksheets: nada de rutas raras.
        if re.fullmatch(r"xl/worksheets/[A-Za-z0-9_.-]{1,64}\.xml", path) and path in z.names:
            return path
    if "xl/worksheets/sheet1.xml" in z.names:
        return "xl/worksheets/sheet1.xml"
    raise TableError("not_a_spreadsheet")


def _shared_strings(z: _Zip) -> list[str | None]:
    data = z.read("xl/sharedStrings.xml", required=False)
    out: list[str | None] = []
    if not data:
        return out
    st = {"in_si": False, "in_t": False, "skip": 0, "buf": [], "chars": 0}

    def start(name, _a):
        if name == "si":
            st["in_si"], st["buf"], st["chars"] = True, [], 0
        elif name in ("rPh", "phoneticPr"):
            st["skip"] += 1
        elif name == "t" and st["in_si"] and not st["skip"]:
            st["in_t"] = True

    def end(name):
        if name == "si":
            if len(out) >= MAX_SHARED_STRINGS:
                raise TableError("too_big")
            # Demasiado largo: None. Solo es un error si una celda lo usa.
            out.append(None if st["chars"] > MAX_CELL_CHARS else "".join(st["buf"]))
            st["in_si"] = False
        elif name in ("rPh", "phoneticPr"):
            st["skip"] -= 1
        elif name == "t":
            st["in_t"] = False

    def chars(text):
        if st["in_t"]:
            st["chars"] += len(text)
            if st["chars"] <= MAX_CELL_CHARS:
                st["buf"].append(text)
    _parse_xml(data, start, end, chars)
    return out


_BUILTIN_DATES = set(range(14, 23)) | {45, 46, 47}


def _date_styles(z: _Zip) -> set[int]:
    """Índices de estilo (atributo s de la celda) con formato de fecha u hora."""
    data = z.read("xl/styles.xml", required=False)
    if not data:
        return set()
    custom: dict[int, str] = {}
    xfs: list[int] = []
    st = {"in_cellxfs": False}

    def start(name, a):
        if name == "numFmt":
            try:
                custom[int(a.get("numFmtId", "-1"))] = a.get("formatCode", "")
            except ValueError:
                pass
        elif name == "cellXfs":
            st["in_cellxfs"] = True
        elif name == "xf" and st["in_cellxfs"]:
            try:
                xfs.append(int(a.get("numFmtId", "0")))
            except ValueError:
                xfs.append(0)

    def end(name):
        if name == "cellXfs":
            st["in_cellxfs"] = False
    _parse_xml(data, start, end)

    def is_date(fid: int) -> bool:
        if fid in _BUILTIN_DATES:
            return True
        code = custom.get(fid)
        if not code:
            return False
        code = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", code).lower()
        return bool(re.search(r"[dmyhs]", code))
    return {i for i, fid in enumerate(xfs) if is_date(fid)}


def _col_index(ref: str) -> int | None:
    m = re.fullmatch(r"([A-Za-z]{1,3})[0-9]{1,7}", ref)
    if not m:
        return None
    n = 0
    for ch in m.group(1).upper():
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def read_xlsx(raw: bytes) -> dict:
    z = _Zip(raw)
    if "xl/workbook.xml" not in z.names:
        raise TableError("not_a_spreadsheet")
    sheet = _first_sheet(z)
    shared = _shared_strings(z)
    dates = _date_styles(z)
    b = _Builder()
    st = {"r": -1, "c": -1, "t": "n", "s": 0, "val": None, "buf": [], "in": None,
          "in_is": False, "chars": 0}

    def start(name, a):
        if name == "row":
            try:
                st["r"] = int(a["r"]) - 1 if "r" in a else st["r"] + 1
            except ValueError:
                raise TableError("bad_xml") from None
            if st["r"] < 0:
                raise TableError("bad_xml")
            st["c"] = -1
        elif name == "c":
            ci = _col_index(a["r"]) if "r" in a else None
            st["c"] = ci if ci is not None else st["c"] + 1
            st["t"] = a.get("t", "n")
            try:
                st["s"] = int(a.get("s", "0"))
            except ValueError:
                st["s"] = 0
            st["val"], st["buf"], st["chars"] = None, [], 0
        elif name == "v":
            st["in"], st["buf"], st["chars"] = "v", [], 0
        elif name == "is":
            st["in_is"], st["buf"], st["chars"] = True, [], 0
        elif name == "t" and st["in_is"]:
            st["in"] = "t"

    def chars(text):
        if st["in"]:
            st["chars"] += len(text)
            if st["chars"] > MAX_CELL_CHARS:
                raise TableError("cell_too_long")
            st["buf"].append(text)

    def end(name):
        if name in ("v", "t") and st["in"]:
            st["in"] = None
            if name == "v":
                st["val"] = "".join(st["buf"])
        elif name == "is":
            st["in_is"] = False
            st["val"] = "".join(st["buf"])
        elif name == "c":
            cell_value(st["val"])

    def cell_value(v):
        if v is None or st["r"] < 0 or st["c"] < 0:
            return
        t, is_date = st["t"], False
        if t == "s":
            try:
                v = shared[int(v)]
            except (ValueError, IndexError):
                raise TableError("bad_xml") from None
            if v is None:
                raise TableError("cell_too_long")
        elif t == "b":
            v = "VERDADERO" if v.strip() == "1" else "FALSO"
        elif t in ("n", ""):
            is_date = st["s"] in dates
        # str, inlineStr y e (errores como #N/A): el texto tal cual.
        b.put(st["r"], st["c"], v.strip(), is_date)
    _parse_xml(z.read(sheet), start, end, chars)
    return b.result("xlsx")
