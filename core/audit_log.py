"""Registro de auditoría encadenado y autenticado.

Cada entrada (una línea JSON) contiene:
    seq   número consecutivo
    ts    fecha UTC
    event nombre del evento
    data  datos ya redactados (sin secretos ni contenido privado)
    prev  MAC de la entrada anterior
    mac   HMAC-SHA256(clave, entrada sin 'mac')

La clave HMAC vive en Windows Credential Manager. Además, tras cada escritura
se guarda un "ancla" (último seq y mac) también en Credential Manager, para
detectar que se han borrado las últimas líneas.

SEGURIDAD — qué protege y qué no:
* Detecta (tamper-evident) modificación, inserción, reordenación y borrado de
  entradas, y truncado del final.
* NO lo impide (no es tamper-proof): un proceso con la identidad del usuario o
  un administrador puede borrar el archivo y la clave. La carpeta tiene ACL
  restrictiva (solo usuario y SYSTEM) y el AI Worker no tiene acceso alguno.
* Nunca se registran secretos: todos los datos pasan por redact_obj().
  Los llamadores registran hashes y longitudes, no el contenido de mensajes.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import threading
from datetime import datetime, timezone
from pathlib import Path

from common.ipc import canonical_dumps
from core import secrets_store
from core.redaction import redact_obj

KEY_NAME = "audit-hmac-key"
GENESIS = "0" * 64


class AuditError(Exception):
    pass


class AuditLog:
    def __init__(self, path: Path, key: bytes, anchor_name: str | None):
        self.path = path
        self._key = key
        self._anchor = anchor_name
        self._lock = threading.Lock()
        # Si la cadena existente está dañada (o fue borrada), se conserva como
        # evidencia con otro nombre, se empieza una nueva y `damaged` guarda el
        # motivo para que el propietario lo registre y avise al usuario.
        self.damaged: str | None = None
        try:
            self._seq, self._prev = self._load_tail()
        except AuditError as e:
            self.damaged = str(e)
            if self.path.exists():
                stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
                self.path.rename(self.path.with_name(f"{self.path.stem}.damaged-{stamp}.jsonl"))
            if self._anchor:
                secrets_store.delete(self._anchor)
            self._seq, self._prev = 0, GENESIS

    @classmethod
    def open(cls, path: Path, chain: str, key_name: str = KEY_NAME) -> "AuditLog":
        key = secrets_store.get_or_create(key_name)
        return cls(path, key, f"audit-anchor/{key_name}/{chain}")

    def _mac(self, record: dict) -> str:
        return hmac.new(self._key, canonical_dumps(record), hashlib.sha256).hexdigest()

    def _load_tail(self) -> tuple[int, str]:
        anchor = self._anchor_value()
        if not self.path.exists():
            if anchor and anchor.get("seq", 0) > 0:
                raise AuditError("el archivo de auditoría ha desaparecido")
            return 0, GENESIS
        result = verify_file(self.path, self._key, anchor)
        if not result["ok"]:
            raise AuditError(f"cadena de auditoría inválida: {result['error']}")
        return result["count"], result["last_mac"]

    def _anchor_value(self):
        if not self._anchor:
            return None
        raw = secrets_store.get(self._anchor)
        return json.loads(raw.decode()) if raw else None

    def write(self, event: str, **data) -> None:
        with self._lock:
            record = {
                "seq": self._seq + 1,
                "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                "event": event,
                "data": redact_obj(data),
                "prev": self._prev,
            }
            record["mac"] = self._mac(record)
            line = json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n"
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(line)
                f.flush()
            self._seq = record["seq"]
            self._prev = record["mac"]
            if self._anchor:
                secrets_store.put(self._anchor, json.dumps(
                    {"seq": self._seq, "mac": self._prev}).encode())


def verify_file(path: Path, key: bytes, anchor: dict | None = None) -> dict:
    """Comprueba la cadena completa. Devuelve {"ok", "count", "last_mac", "error"}."""
    prev = GENESIS
    count = 0
    try:
        with open(path, encoding="utf-8") as f:
            for lineno, line in enumerate(f, 1):
                record = json.loads(line)
                mac = record.pop("mac", None)
                if record.get("seq") != count + 1:
                    return {"ok": False, "count": count, "last_mac": prev,
                            "error": f"secuencia rota en línea {lineno}"}
                if record.get("prev") != prev:
                    return {"ok": False, "count": count, "last_mac": prev,
                            "error": f"encadenamiento roto en línea {lineno}"}
                expected = hmac.new(key, canonical_dumps(record), hashlib.sha256).hexdigest()
                if not isinstance(mac, str) or not hmac.compare_digest(expected, mac):
                    return {"ok": False, "count": count, "last_mac": prev,
                            "error": f"MAC inválido en línea {lineno}"}
                prev = mac
                count += 1
    except (OSError, ValueError, AttributeError) as e:
        return {"ok": False, "count": count, "last_mac": prev,
                "error": f"archivo ilegible ({type(e).__name__})"}
    if anchor is not None and (anchor.get("seq") != count or anchor.get("mac") != prev):
        return {"ok": False, "count": count, "last_mac": prev,
                "error": "el ancla no coincide: faltan entradas al final o se ha sustituido el archivo"}
    return {"ok": True, "count": count, "last_mac": prev, "error": None}
