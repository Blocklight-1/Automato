"""Verificación de las cadenas de auditoría (comando --verify-audit y Ajustes).

Detecta manipulaciones (no las impide): cada cadena se comprueba con su clave
HMAC y con el ancla guardada en Credential Manager.
"""
from __future__ import annotations

import json

from core import paths, secrets_store
from core.audit_log import KEY_NAME, verify_file

CHAINS = ("supervisor", "bridge", "connector", "gateway", "config")


def verify_all(data: paths.DataPaths, key_name: str = KEY_NAME) -> list[dict] | None:
    """Devuelve una fila por cadena: {chain, status: ok|fail|missing, count, error}.
    None si aún no existe la clave (Automato nunca se ha ejecutado)."""
    key = secrets_store.get(key_name)
    if key is None:
        return None
    rows = []
    for chain in CHAINS:
        path = data.audit_dir / f"{chain}.jsonl"
        if not path.exists():
            rows.append({"chain": chain, "status": "missing", "count": 0, "error": ""})
            continue
        raw = secrets_store.get(f"audit-anchor/{key_name}/{chain}")
        anchor = json.loads(raw) if raw else None
        res = verify_file(path, key, anchor)
        rows.append({"chain": chain, "status": "ok" if res["ok"] else "fail",
                     "count": res["count"], "error": res["error"] or ""})
    return rows
