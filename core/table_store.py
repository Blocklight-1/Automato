"""Tablas guardadas (Fase 6, paso 3). Vive en el Supervisor.

Decisiones del usuario (2026-11-27/28):
* Cifradas en disco con DPAPI (ligado al usuario de Windows), en una carpeta
  con la ACL solo para el usuario y SYSTEM.
* "Borrado real" (RGPD) por BORRADO CRIPTOGRÁFICO: cada tabla tiene su propia
  clave aleatoria (la "entropía" de DPAPI) en Credential Manager. Sin ella, ni
  el propio usuario puede descifrar los restos que queden en el disco (en un
  SSD, borrar un archivo no garantiza que sus bytes desaparezcan).
* Como máximo, MAX_TABLES tablas.
* Nada en claro: ni el nombre de la tabla. Cada tabla son dos archivos:
  <id>.meta (nombre, fecha, tamaño; para listar rápido) y <id>.data (celdas y
  asignación de columnas), ambos cifrados con la misma clave.

Límite: un programa que se ejecute como el mismo usuario de Windows puede leer
Credential Manager y llamar a DPAPI (limitación I3 de la Fase 5).
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import re
import secrets
import time
import unicodedata
from ctypes import wintypes as wt

from common.ipc import canonical_dumps
from core import paths, secrets_store, winsec
from core.i18n import t
from core.table_reader import validate_table
from core.table_rows import MappingError, validate_mapping

MAX_TABLES = 50
MAX_NAME = 100
KEY_PREFIX = "tables"
_ID = re.compile(r"[0-9a-f]{32}")

crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
CRYPTPROTECT_UI_FORBIDDEN = 0x1


class DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


crypt32.CryptProtectData.argtypes = [ctypes.POINTER(DATA_BLOB), wt.LPCWSTR,
                                     ctypes.POINTER(DATA_BLOB), ctypes.c_void_p,
                                     ctypes.c_void_p, wt.DWORD, ctypes.POINTER(DATA_BLOB)]
crypt32.CryptProtectData.restype = wt.BOOL
crypt32.CryptUnprotectData.argtypes = [ctypes.POINTER(DATA_BLOB), ctypes.c_void_p,
                                       ctypes.POINTER(DATA_BLOB), ctypes.c_void_p,
                                       ctypes.c_void_p, wt.DWORD, ctypes.POINTER(DATA_BLOB)]
crypt32.CryptUnprotectData.restype = wt.BOOL
kernel32.LocalFree.argtypes = [ctypes.c_void_p]
kernel32.LocalFree.restype = ctypes.c_void_p


class TableStoreError(Exception):
    """`code` estable; el mensaje es para el usuario y no lleva datos de la tabla."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _blob(data: bytes) -> tuple[DATA_BLOB, object]:
    buf = (ctypes.c_ubyte * max(len(data), 1)).from_buffer_copy(data or b"\0")
    return DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte))), buf


def _dpapi(data: bytes, entropy: bytes, protect: bool) -> bytes:
    inp, _k1 = _blob(data)
    ent, _k2 = _blob(entropy)
    out = DATA_BLOB()
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    desc = "Automato" if protect else None
    if not fn(ctypes.byref(inp), desc, ctypes.byref(ent), None, None,
              CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out)):
        raise TableStoreError("crypto_failed", t("No se ha podido descifrar la tabla."))
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))


def dpapi_protect(data: bytes, key: bytes) -> bytes:
    return _dpapi(data, key, protect=True)


def dpapi_unprotect(data: bytes, key: bytes) -> bytes:
    return _dpapi(data, key, protect=False)


def clean_name(name: str) -> str:
    if not isinstance(name, str):
        raise TableStoreError("bad_name", t("El nombre no es válido."))
    name = unicodedata.normalize("NFC", " ".join(name.split()))
    if not name or len(name) > MAX_NAME:
        raise TableStoreError("bad_name", t("El nombre debe tener entre 1 y {max} caracteres.", max=MAX_NAME))
    if any(unicodedata.category(ch) in ("Cc", "Cf", "Co", "Cs") for ch in name):
        raise TableStoreError("bad_name", t("El nombre tiene caracteres no permitidos."))
    return name


class TableStore:
    def __init__(self, data: paths.DataPaths, audit=None, key_prefix: str = KEY_PREFIX):
        self.dir = data.tables_dir
        self.audit = audit
        self.key_prefix = key_prefix

    # -------------------------------------------------------------- interno
    def _key_name(self, table_id: str) -> str:
        return f"{self.key_prefix}/{table_id}"

    def _check_id(self, table_id: str) -> str:
        if not (isinstance(table_id, str) and _ID.fullmatch(table_id)):
            raise TableStoreError("not_found", t("No se encuentra la tabla."))
        return table_id

    def _write(self, path, obj: dict, key: bytes) -> None:
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(_dpapi(canonical_dumps(obj), key, protect=True))
        tmp.replace(path)

    def _read(self, path, key: bytes) -> dict:
        try:
            raw = path.read_bytes()
        except OSError:
            raise TableStoreError("not_found", t("No se encuentra la tabla.")) from None
        try:
            return json.loads(_dpapi(raw, key, protect=False).decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise TableStoreError("damaged", t("La tabla está dañada.")) from None

    def _key(self, table_id: str) -> bytes:
        key = secrets_store.get(self._key_name(table_id))
        if key is None:
            raise TableStoreError("damaged", t("La tabla está dañada o se borró a medias."))
        return key

    def _ids(self) -> list[str]:
        if not self.dir.is_dir():
            return []
        return sorted({p.stem for p in self.dir.iterdir()
                       if p.suffix in (".meta", ".data") and _ID.fullmatch(p.stem)})

    @staticmethod
    def _mapping(mapping: dict, headers: list[str], allow_empty: bool = False) -> dict:
        if allow_empty and mapping == {}:
            return {}
        try:
            return validate_mapping(mapping, headers)
        except MappingError as e:
            raise TableStoreError(e.code, str(e)) from None

    # -------------------------------------------------------------- público
    def save(self, name: str, table: dict, mapping: dict | None = None) -> str:
        """Guarda una tabla ya leída (y revalidada) y devuelve su id."""
        name = clean_name(name)
        table = validate_table(table)
        mapping = self._mapping(mapping or {}, table["headers"], allow_empty=True)
        if len(self._ids()) >= MAX_TABLES:
            raise TableStoreError("too_many_tables",
                                  t("Ya tienes {max} tablas guardadas. Borra alguna antes.", max=MAX_TABLES))
        self.dir.mkdir(parents=True, exist_ok=True)
        winsec.restrict_to_owner(self.dir)
        table_id = secrets.token_hex(16)
        key = secrets.token_bytes(32)
        secrets_store.put(self._key_name(table_id), key)
        meta = {"v": 1, "name": name, "created": int(time.time()),
                "rows": len(table["rows"]), "cols": len(table["headers"])}
        try:
            self._write(self.dir / f"{table_id}.data",
                        {"v": 1, "table": table, "mapping": mapping}, key)
            self._write(self.dir / f"{table_id}.meta", meta, key)
        except Exception:
            self._erase(table_id)
            raise
        if self.audit:
            self.audit.write("table_saved", table_id=table_id, rows=meta["rows"], cols=meta["cols"],
                             sha256=hashlib.sha256(canonical_dumps(table)).hexdigest())
        return table_id

    def list(self) -> list[dict]:
        """Tablas guardadas, las más nuevas primero. Una dañada sale como tal
        (para poder borrarla), sin nombre."""
        out = []
        for table_id in self._ids():
            try:
                meta = self._read(self.dir / f"{table_id}.meta", self._key(table_id))
                out.append({"id": table_id, "name": str(meta["name"]),
                            "created": int(meta["created"]), "rows": int(meta["rows"]),
                            "cols": int(meta["cols"]), "damaged": False})
            except (TableStoreError, KeyError, TypeError, ValueError):
                out.append({"id": table_id, "name": "", "created": 0, "rows": 0, "cols": 0,
                            "damaged": True})
        return sorted(out, key=lambda m: (-m["created"], m["id"]))

    def load(self, table_id: str) -> dict:
        """{"table": {...}, "mapping": {...}}; la tabla se revalida al cargar."""
        table_id = self._check_id(table_id)
        obj = self._read(self.dir / f"{table_id}.data", self._key(table_id))
        try:
            table = validate_table(obj["table"])
            mapping = self._mapping(obj["mapping"], table["headers"], allow_empty=True)
        except Exception:
            raise TableStoreError("damaged", t("La tabla está dañada.")) from None
        return {"table": table, "mapping": mapping}

    def set_mapping(self, table_id: str, mapping: dict) -> None:
        table_id = self._check_id(table_id)
        key = self._key(table_id)
        obj = self.load(table_id)
        mapping = self._mapping(mapping, obj["table"]["headers"])
        self._write(self.dir / f"{table_id}.data",
                    {"v": 1, "table": obj["table"], "mapping": mapping}, key)
        if self.audit:
            self.audit.write("table_mapping_changed", table_id=table_id)

    def delete(self, table_id: str) -> None:
        """Borrado criptográfico: primero la clave, después los archivos."""
        table_id = self._check_id(table_id)
        if table_id not in self._ids() and secrets_store.get(self._key_name(table_id)) is None:
            raise TableStoreError("not_found", t("No se encuentra la tabla."))
        self._erase(table_id)
        if self.audit:
            self.audit.write("table_deleted", table_id=table_id)

    def _erase(self, table_id: str) -> None:
        secrets_store.delete(self._key_name(table_id))
        for suffix in (".meta", ".data", ".tmp"):
            try:
                (self.dir / f"{table_id}{suffix}").unlink()
            except FileNotFoundError:
                pass
