"""Estado de los lotes en disco (Fase 6, paso 4b). Vive en el Supervisor.

Un lote contiene direcciones y textos: se guarda como las tablas (DPAPI, una
clave propia en Credential Manager y borrado criptográfico al borrarlo).
Dos archivos por lote, ambos cifrados con su clave:
* <id>.data  lo aprobado (correos, lista firmada y, si E2 está activo, la
             firma persistente). No cambia.
* <id>.state estado de cada fila (pequeño; se reescribe en cada cambio).

Una fila que estaba "sending" al cerrarse Automato se carga como "uncertain":
pudo salir o no, y nunca se reintenta sola (no hay correos duplicados).
"""
from __future__ import annotations

import json
import re
import secrets
import time

from common.ipc import canonical_dumps
from core import paths, secrets_store, winsec
from core.i18n import t
from core.table_store import TableStoreError, dpapi_protect, dpapi_unprotect

KEY_PREFIX = "batches"
_ID = re.compile(r"[0-9a-f]{32}")


class BatchStore:
    def __init__(self, data: paths.DataPaths, key_prefix: str = KEY_PREFIX):
        self.dir = data.batches_dir
        self.key_prefix = key_prefix

    def _key_name(self, batch_id: str) -> str:
        return f"{self.key_prefix}/{batch_id}"

    def _path(self, batch_id: str, suffix: str):
        if not (isinstance(batch_id, str) and _ID.fullmatch(batch_id)):
            raise TableStoreError("not_found", t("No se encuentra el lote."))
        return self.dir / f"{batch_id}{suffix}"

    def _key(self, batch_id: str) -> bytes:
        key = secrets_store.get(self._key_name(batch_id))
        if key is None:
            raise TableStoreError("damaged", t("El lote está dañado o se borró a medias."))
        return key

    def _write(self, path, obj: dict, key: bytes) -> None:
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(dpapi_protect(canonical_dumps(obj), key))
        tmp.replace(path)

    def _read(self, path, key: bytes) -> dict:
        try:
            raw = path.read_bytes()
        except OSError:
            raise TableStoreError("not_found", t("No se encuentra el lote.")) from None
        try:
            obj = json.loads(dpapi_unprotect(raw, key).decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise TableStoreError("damaged", t("El lote está dañado.")) from None
        if not isinstance(obj, dict):
            raise TableStoreError("damaged", t("El lote está dañado."))
        return obj

    # -------------------------------------------------------------- público
    def create(self, batch_id: str, data: dict, state: dict) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        winsec.restrict_to_owner(self.dir)
        self._path(batch_id, ".data")
        key = secrets.token_bytes(32)
        secrets_store.put(self._key_name(batch_id), key)
        try:
            self._write(self._path(batch_id, ".data"), {"v": 1, **data}, key)
            self._write(self._path(batch_id, ".state"), {"v": 1, **state}, key)
        except Exception:
            self.erase(batch_id)
            raise

    def save_state(self, batch_id: str, state: dict) -> None:
        self._write(self._path(batch_id, ".state"), {"v": 1, **state}, self._key(batch_id))

    def load(self, batch_id: str) -> tuple[dict, dict]:
        key = self._key(batch_id)
        return (self._read(self._path(batch_id, ".data"), key),
                self._read(self._path(batch_id, ".state"), key))

    def ids(self) -> list[str]:
        if not self.dir.is_dir():
            return []
        return sorted({p.name[:32] for p in self.dir.iterdir()
                       if _ID.fullmatch(p.name[:32]) and p.name[32:] in (".data", ".state")})

    def erase(self, batch_id: str) -> None:
        """Borrado criptográfico: primero la clave, después los archivos."""
        secrets_store.delete(self._key_name(batch_id))
        for suffix in (".data", ".state", ".data.tmp", ".state.tmp"):
            try:
                self._path(batch_id, suffix).unlink()
            except FileNotFoundError:
                pass

    def purge_finished(self, keep_days: int, now: float | None = None) -> list[str]:
        """E6: borra los lotes terminados hace más de keep_days días (0 = todos)."""
        now = now or time.time()
        erased = []
        for batch_id in self.ids():
            try:
                _data, state = self.load(batch_id)
            except TableStoreError:
                continue   # dañado: se lista como tal; lo borra el usuario
            finished = state.get("finished_at")
            if isinstance(finished, int) and now - finished >= keep_days * 86400:
                self.erase(batch_id)
                erased.append(batch_id)
        return erased
