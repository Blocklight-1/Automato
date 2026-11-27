"""Preparación de un lote (Fase 6, paso 4a). Vive en el Supervisor. Sin E/S.

Un lote son las filas válidas de una tabla guardada convertidas en correos con
una plantilla del usuario: asunto y cuerpo con huecos {Columna}.

SEGURIDAD:
* Las celdas vienen de un archivo HOSTIL: cada correo pasa por la MISMA
  validación que usará el conector (permissions.validate_proposal: destinatario,
  dominios bloqueados, filtros de código y enlaces, avisos de invisibles...).
* El destinatario sale SIEMPRE de la columna del correo de la fila; nunca de la
  plantilla ni (en el paso 5) de la IA.
* Las filas con avisos de los filtros quedan "para revisar": solo entran en el
  lote si el usuario las aprueba una a una (decisión 6 del plan).
* Lo que se firma es la lista: fila, hash exacto del correo y hora mínima.
"""
from __future__ import annotations

import re
import secrets
from datetime import datetime

from core import permissions
from core import validation as v
from core.table_rows import validate_rows

OUTPUTS = {"send": "gmail.send", "draft": "gmail.create_draft"}
MAX_TEMPLATE_SUBJECT = 200
MAX_TEMPLATE_BODY = 20000
_HOLE = re.compile(r"\{\{|\}\}|\{([^{}\n]{1,64})\}")

TEMPLATE_MESSAGES = {
    "unknown_field": "La plantilla usa una columna que no existe: {field}.",
    "bad_braces": "Hay una llave suelta en la plantilla. Para escribir una llave, ponla doble: "
                  "{{ o }}.",
    "empty_template": "Escribe el asunto y el cuerpo del correo.",
    "template_too_long": "La plantilla es demasiado larga.",
}
ROW_MESSAGES = {
    "empty_field": "Una columna que usa la plantilla está vacía en esta fila.",
    "recipient_blocked": "El dominio del destinatario está bloqueado en Ajustes.",
    "recipient_not_allowed": "El dominio del destinatario no está en la lista permitida.",
    "too_long": "El correo resultante es demasiado largo.",
    "invalid_content": "El correo no pasa las comprobaciones de seguridad.",
}


class TemplateError(Exception):
    def __init__(self, code: str, field: str = ""):
        super().__init__(TEMPLATE_MESSAGES[code].format(field=field))
        self.code = code
        self.field = field


def _key(name: str) -> str:
    return " ".join(name.split()).casefold()


def check_template(template: str, headers: list[str]) -> list[str]:
    """Columnas que usa la plantilla. Lanza TemplateError si alguna no existe o
    hay llaves sueltas."""
    known = {_key(h) for h in headers if h.strip()}
    used, rest = [], _HOLE.sub(lambda m: "", template)
    if "{" in rest or "}" in rest:
        raise TemplateError("bad_braces")
    for m in _HOLE.finditer(template):
        if m.group(1) is None:
            continue
        if _key(m.group(1)) not in known:
            raise TemplateError("unknown_field", m.group(1).strip()[:64])
        used.append(_key(m.group(1)))
    return used


def render(template: str, headers: list[str], row: list[str]) -> str:
    """Rellena los huecos. Lanza KeyError("empty_field") si una celda usada está vacía."""
    values = {}
    for h, cell in zip(headers, row):
        values.setdefault(_key(h), cell)

    def repl(m):
        if m.group(0) == "{{":
            return "{"
        if m.group(0) == "}}":
            return "}"
        value = values.get(_key(m.group(1)), "").strip()
        if not value:
            raise KeyError("empty_field")
        return value
    return _HOLE.sub(repl, template)


def prepare(table: dict, mapping: dict, subject_tpl: str, body_tpl: str, output: str,
            policy: permissions.Policy, *, attachments: list[dict] | None = None,
            now: datetime | None = None) -> dict:
    """Convierte la tabla en un lote SIN aprobar. Cada fila queda en uno de estos
    estados: "ready", "review" (tiene avisos) o "error" (con sus códigos)."""
    if output not in OUTPUTS:
        raise ValueError("output")
    if not subject_tpl.strip() or not body_tpl.strip():
        raise TemplateError("empty_template")
    if len(subject_tpl) > MAX_TEMPLATE_SUBJECT or len(body_tpl) > MAX_TEMPLATE_BODY:
        raise TemplateError("template_too_long")
    headers = table["headers"]
    check_template(subject_tpl, headers)
    check_template(body_tpl, headers)
    operation = OUTPUTS[output]
    rows = []
    for checked in validate_rows(table, mapping, now=now):
        i = checked["row"]
        entry = {"row": i, "status": "error", "errors": list(checked["errors"]),
                 "warnings": list(checked["warnings"]), "send_at": checked["send_at"],
                 "operation": operation, "args": None, "sha256": None}
        rows.append(entry)
        if entry["errors"]:
            continue
        try:
            args = {"to": checked["email"],
                    "subject": render(subject_tpl, headers, table["rows"][i]),
                    "body": render(body_tpl, headers, table["rows"][i]),
                    "origin": "user"}
        except KeyError:
            entry["errors"] = ["empty_field"]
            continue
        if attachments:
            args["attachments"] = list(attachments)
        try:
            canonical, warnings = permissions.validate_proposal(operation, args, policy)
        except v.ValidationError as e:
            code = e.code if e.code in ROW_MESSAGES else (
                "too_long" if e.code in ("too_long", "string_too_long") else "invalid_content")
            entry["errors"] = [code]
            continue
        entry["args"] = canonical["args"]
        entry["sha256"] = permissions.content_hash(canonical)
        entry["warnings"] += [w for w in warnings if w not in entry["warnings"]]
        # Solo los avisos de los filtros obligan a revisar; un correo repetido, no.
        entry["status"] = "review" if warnings else "ready"
    return {"batch_id": secrets.token_hex(16), "operation": operation, "rows": rows}


def manifest(batch: dict, include: set[int], reviewed: set[int], *, now: float,
             margin: int) -> list[dict]:
    """Filas que el usuario aprueba. Las de "review" solo si las revisó una a una.
    not_before: la hora de la fila, o ahora + margen (E5) si no tiene hora."""
    out = []
    first = int(now) + margin
    for r in batch["rows"]:
        if r["row"] not in include or r["status"] == "error":
            continue
        if r["status"] == "review" and r["row"] not in reviewed:
            continue
        when = first
        if r["send_at"]:
            when = max(first, int(datetime.fromisoformat(r["send_at"]).timestamp()))
        out.append({"row": r["row"], "sha256": r["sha256"], "not_before": when,
                    "reviewed": r["status"] == "review"})
    return out


def approval_expiry(rows: list[dict]) -> int:
    """La firma del lote vale hasta un día después de la última fila."""
    return max(r["not_before"] for r in rows) + 86400

