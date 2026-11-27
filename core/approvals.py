"""Aprobación humana vinculada al contenido.

Flujo:
1. El Bridge valida una propuesta y calcula el SHA-256 de su contenido canónico.
2. El Supervisor (donde vive la interfaz humana) muestra ese contenido. Cuando el
   usuario aprueba, el Supervisor recalcula el hash del contenido que ha mostrado
   y firma: HMAC(clave_aprobación, id | hash | caducidad).
3. El conector, antes de actuar, recalcula el hash de lo que va a ejecutar y
   verifica la firma, la caducidad y que el id no se ha usado antes.

SEGURIDAD:
* La clave de aprobación la genera el Supervisor al arrancar, vive solo en
  memoria y solo la reciben el Supervisor y el conector. Ni el Bridge ni el AI
  Worker la conocen: aunque el Bridge fuera comprometido, no podría fabricar
  aprobaciones ni cambiar el contenido después de aprobado.
* Una aprobación vale para UN contenido exacto, UNA vez y durante un tiempo
  limitado.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import time
from pathlib import Path

CONTEXT = b"automato-approval-v1"
ID_PATTERN = re.compile(r"[0-9a-f]{32}")
SHA_PATTERN = re.compile(r"[0-9a-f]{64}")
TOKEN_PATTERN = re.compile(r"[0-9a-f]{64}")


def _message(proposal_id: str, sha256: str, expires: int, auto: bool) -> bytes:
    # "auto" (Fase 4, paso 3b): la firma distingue la aprobación humana de la
    # automática de los modos sin aprobación. El conector comprueba que el modo
    # del usuario permite una aprobación automática para ese correo.
    kind = b"auto" if auto else b"human"
    return b"|".join([CONTEXT, proposal_id.encode(), sha256.encode(), str(expires).encode(),
                      kind])


def sign(key: bytes, proposal_id: str, sha256: str, expires: int, auto: bool = False) -> str:
    return hmac.new(key, _message(proposal_id, sha256, expires, auto),
                    hashlib.sha256).hexdigest()


def verify(key: bytes, proposal_id: str, sha256: str, expires: int, token: str,
           auto: bool = False) -> bool:
    expected = sign(key, proposal_id, sha256, expires, auto)
    return hmac.compare_digest(expected, token)


# ------------------------------------------------------------ lotes (Fase 6)
# El usuario aprueba UNA vez la lista del lote: para cada fila, el hash exacto
# del correo y la hora a partir de la cual puede salir. El Supervisor firma el
# hash de esa lista con la misma clave en memoria; el conector la verifica al
# registrar el lote y, en cada envío, comprueba que el correo coincide con su
# fila. Contexto distinto: una firma de lote nunca vale como firma de propuesta.
BATCH_CONTEXT = b"automato-batch-v1"


def manifest_hash(rows: list[dict]) -> str:
    """rows: [{"row", "sha256", "not_before", "reviewed"}], en orden."""
    from common.ipc import canonical_dumps
    return hashlib.sha256(canonical_dumps(rows)).hexdigest()


def sign_batch(key: bytes, batch_id: str, manifest_sha: str, expires: int) -> str:
    msg = b"|".join([BATCH_CONTEXT, batch_id.encode(), manifest_sha.encode(),
                     str(expires).encode()])
    return hmac.new(key, msg, hashlib.sha256).hexdigest()


def verify_batch(key: bytes, batch_id: str, manifest_sha: str, expires: int,
                 token: str) -> bool:
    return hmac.compare_digest(sign_batch(key, batch_id, manifest_sha, expires), token)


def row_use_id(batch_id: str, row: int) -> str:
    """Identificador anti-repetición de una fila (formato de ID_PATTERN)."""
    return hashlib.sha256(f"batch|{batch_id}|{row}".encode()).hexdigest()[:32]


class UsedApprovals:
    """Registro persistente de aprobaciones ya consumidas (anti-repetición).

    Se conserva hasta que caducan, así que reiniciar el conector no permite
    reutilizar una aprobación dentro de su ventana de validez.
    """

    def __init__(self, path: Path):
        self.path = path
        self._used: dict[str, int] = {}
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                self._used = {k: int(x) for k, x in data.items()
                              if ID_PATTERN.fullmatch(k)}
            except (ValueError, TypeError, AttributeError):
                # Archivo dañado: se falla de forma cerrada (el conector no
                # arranca) en lugar de olvidar qué aprobaciones ya se usaron.
                raise RuntimeError("used_approvals_corrupt") from None

    def is_used(self, proposal_id: str) -> bool:
        return self._used.get(proposal_id, -1) >= int(time.time())

    def consume(self, proposal_id: str, expires: int) -> bool:
        now = int(time.time())
        self._used = {k: e for k, e in self._used.items() if e >= now}
        if proposal_id in self._used:
            return False
        self._used[proposal_id] = expires
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._used), encoding="utf-8")
        tmp.replace(self.path)
        return True
