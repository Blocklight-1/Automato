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
from core.i18n import N_
from core.i18n import t as tr
from core.table_rows import validate_rows

OUTPUTS = {"send": "gmail.send", "draft": "gmail.create_draft"}
MAX_TEMPLATE_SUBJECT = 200
MAX_TEMPLATE_BODY = 20000
_HOLE = re.compile(r"\{\{|\}\}|\{([^{}\n]{1,64})\}")

TEMPLATE_MESSAGES = {
    "unknown_field": N_("La plantilla usa una columna que no existe: {field}."),
    "bad_braces": N_("Hay una llave suelta en la plantilla. Para escribir una llave, ponla doble: "
                  "{{ o }}."),
    "empty_template": N_("Escribe el asunto y el cuerpo del correo."),
    "template_too_long": N_("La plantilla es demasiado larga."),
}
ROW_MESSAGES = {
    "empty_field": N_("Una columna que usa la plantilla está vacía en esta fila."),
    "link_in_cell": N_("Una celda que usa la plantilla contiene un enlace (Ajustes lo bloquea)."),
    "missing_request": N_("Falta la petición para la IA."),
    "ai_row_limit": N_("Supera el máximo de filas que la IA redacta por lote (Ajustes)."),
    "ai_pending": N_("La IA aún no ha redactado esta fila."),
    "ai_failed": N_("La IA no ha podido redactar esta fila. Puedes reintentarlo."),
    "recipient_blocked": N_("El dominio del destinatario está bloqueado en Ajustes."),
    "recipient_not_allowed": N_("El dominio del destinatario no está en la lista permitida."),
    "too_long": N_("El correo resultante es demasiado largo."),
    "invalid_content": N_("El correo no pasa las comprobaciones de seguridad."),
}


class TemplateError(Exception):
    def __init__(self, code: str, field: str = ""):
        super().__init__(tr(TEMPLATE_MESSAGES[code], field=field))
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


def render(template: str, headers: list[str], row: list[str],
           allow_links: bool = False) -> str:
    """Rellena los huecos. Lanza KeyError("empty_field") si una celda usada está
    vacía y ValidationError("link_in_cell") si lleva un enlace y no se permiten.

    SEGURIDAD (revisión del paso 8): el correo se valida como escrito por el
    usuario, pero el texto de las celdas viene del archivo. Por defecto, una
    celda no puede meter enlaces aunque el usuario permita los suyos."""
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
        if not allow_links and v.find_links(value):
            raise v.ValidationError("link_in_cell")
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
    cell_links = policy.batches["allow_cell_links"]
    rows = []
    for checked in validate_rows(table, mapping, now=now):
        i = checked["row"]
        entry = {"row": i, "status": "error", "errors": list(checked["errors"]),
                 "warnings": list(checked["warnings"]), "send_at": checked["send_at"],
                 "operation": operation, "args": None, "sha256": None,
                 "to": checked["email"], "source": "template"}
        rows.append(entry)
        if entry["errors"]:
            continue
        try:
            args = {"to": checked["email"],
                    "subject": render(subject_tpl, headers, table["rows"][i], cell_links),
                    "body": render(body_tpl, headers, table["rows"][i], cell_links),
                    "origin": "user"}
        except KeyError:
            entry["errors"] = ["empty_field"]
            continue
        except v.ValidationError:
            entry["errors"] = ["link_in_cell"]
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


# ------------------------------------------------------------ la IA redacta (paso 5)
MAX_FOOTER = 2000
MAX_CONTEXT_COLUMNS = 10


def prepare_ai(table: dict, mapping: dict, output: str, policy: permissions.Policy, *,
               context_cols: list[int] | None = None, footer: str = "",
               attachments: list[dict] | None = None, now: datetime | None = None) -> dict:
    """Lote cuyas filas redactará la IA. Cada fila válida queda "ai_pending" con su
    petición y SOLO las columnas de contexto que eligió el usuario (F2): la IA
    nunca ve la dirección ni el resto de la fila."""
    if output not in OUTPUTS:
        raise ValueError("output")
    if "request" not in mapping:
        raise TemplateError("empty_template")
    headers = table["headers"]
    cols = list(dict.fromkeys(context_cols or []))
    if len(cols) > MAX_CONTEXT_COLUMNS or any(
            type(c) is not int or not 0 <= c < len(headers) or c == mapping["email"]
            for c in cols):
        raise ValueError("context_cols")
    if len(footer) > MAX_FOOTER:
        raise TemplateError("template_too_long")
    limit = policy.batches["ai_max_rows"]
    rows, accepted = [], 0
    for checked in validate_rows(table, mapping, now=now, require_request=True):
        i = checked["row"]
        cells = table["rows"][i]
        entry = {"row": i, "status": "error", "errors": list(checked["errors"]),
                 "warnings": list(checked["warnings"]), "send_at": checked["send_at"],
                 "operation": OUTPUTS[output], "args": None, "sha256": None,
                 "to": checked["email"], "source": "ai"}
        rows.append(entry)
        if entry["errors"]:
            continue
        if accepted >= limit:
            entry["errors"] = ["ai_row_limit"]
            continue
        accepted += 1
        entry["status"], entry["errors"] = "ai_pending", ["ai_pending"]
        entry["request"] = cells[mapping["request"]].strip()
        entry["context"] = [{"name": headers[c].strip()[:64] or f"Columna {c + 1}",
                             "value": cells[c].strip()[:500]} for c in cols]
    return {"batch_id": secrets.token_hex(16), "operation": OUTPUTS[output], "rows": rows,
            "footer": footer.strip(), "attachments": list(attachments or [])}


def _finalize(batch: dict, entry: dict, args: dict, policy: permissions.Policy) -> None:
    if batch.get("attachments"):
        args["attachments"] = list(batch["attachments"])
    try:
        canonical, warnings = permissions.validate_proposal(entry["operation"], args, policy)
    except v.ValidationError as e:
        entry.update(status="error", args=None, sha256=None,
                     errors=[e.code if e.code in ROW_MESSAGES else "invalid_content"])
        return
    entry["args"] = canonical["args"]
    entry["sha256"] = permissions.content_hash(canonical)
    entry["errors"] = []
    entry["warnings"] = [w for w in entry["warnings"] if w == "duplicate_email"] + warnings
    entry["status"] = "review" if warnings else "ready"


def apply_ai_draft(batch: dict, row: int, drafted: dict, policy: permissions.Policy) -> None:
    """Texto de la IA, ya validado por el Bridge. El destinatario NO se toma de la
    respuesta: es el de la fila. Se añade el pie del usuario (F5) y se valida
    otra vez con la operación del lote (enviar o borrador)."""
    entry = next(r for r in batch["rows"] if r["row"] == row)
    if entry["status"] not in ("ai_pending", "ai_failed"):
        return
    if not (isinstance(drafted, dict) and drafted.get("to") == entry["to"]):
        entry.update(status="ai_failed", errors=["ai_failed"])
        return
    body = drafted.get("body", "")
    if batch.get("footer"):
        body = body.rstrip() + "\n\n" + batch["footer"]
    _finalize(batch, entry, {"to": entry["to"], "subject": drafted.get("subject", ""),
                             "body": body, "origin": "ai"}, policy)


def apply_ai_failure(batch: dict, row: int, code: str) -> None:
    entry = next(r for r in batch["rows"] if r["row"] == row)
    if entry["status"] in ("ai_pending", "ai_failed"):
        entry.update(status="ai_failed", errors=["ai_failed"], ai_code=str(code)[:64])


def edit_row(batch: dict, row: int, subject: str, body: str,
             policy: permissions.Policy) -> None:
    """F4: el usuario corrige el texto antes de aprobar. Pasa a ser texto suyo
    (origen "user") y se valida de nuevo entero."""
    entry = next(r for r in batch["rows"] if r["row"] == row)
    if entry["status"] not in ("ready", "review", "ai_failed") or not entry.get("to"):
        raise ValueError("row_not_editable")
    entry["edited"] = True
    _finalize(batch, entry, {"to": entry["to"], "subject": subject, "body": body,
                             "origin": "user"}, policy)


def manifest(batch: dict, include: set[int], reviewed: set[int], *, now: float,
             margin: int) -> list[dict]:
    """Filas que el usuario aprueba. Las de "review" solo si las revisó una a una.
    not_before: la hora de la fila, o ahora + margen (E5) si no tiene hora."""
    out = []
    first = int(now) + margin
    for r in batch["rows"]:
        if r["row"] not in include or r["status"] not in ("ready", "review"):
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

