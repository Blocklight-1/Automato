"""Asignación de columnas y validación de filas de una tabla (Fase 6, paso 3).

Funciones puras, sin E/S. Las celdas vienen de un archivo HOSTIL (ya revalidado
por core/table_reader.validate_table): aquí solo se interpretan.

Decisiones del usuario (2026-11-28):
* Solo la columna del correo es obligatoria. Las demás se pueden usar como
  {columna} en la plantilla.
* Hora de envío: si la columna está asignada, cada fila necesita fecha Y hora.
  Una fecha sin hora o una hora sin fecha marcan la fila como errónea: no se
  supone nada. Formatos: fecha de Excel, dd/mm/aaaa hh:mm y aaaa-mm-dd hh:mm.
  El formato estadounidense (mm/dd) no se admite: es ambiguo con el español.
* Las filas con errores se muestran con su motivo y no se procesan.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timedelta

from core.i18n import N_, t
from core.i18n import t as tr
from core.validation import ValidationError, validate_email

ROLES = ("email", "name", "send_at", "request")
REQUIRED_ROLES = ("email",)
MAX_DAYS_AHEAD = 366   # una hora más lejana suele ser una errata (2062 por 2026)

ALIASES = {
    "email": {"correo", "email", "e-mail", "mail", "correo electronico", "e mail",
              "direccion de correo", "direccion", "destinatario",
              "email address", "e mail address", "recipient", "to"},
    "name": {"nombre", "name", "contacto", "nombre y apellidos", "cliente",
             "full name", "contact", "customer", "client"},
    "send_at": {"hora", "fecha", "fecha y hora", "fecha/hora", "hora de envio",
                "fecha de envio", "envio", "send at", "date", "time", "datetime",
                "send time", "send date", "send date and time", "date and time",
                "date time", "date/time", "sending time"},
    "request": {"peticion", "solicitud", "instrucciones", "request", "prompt",
                "que pedir", "encargo", "ask", "instructions", "task",
                "what to ask"},
}

# Textos para el usuario, por código.
ROW_MESSAGES = {
    "missing_email": N_("Falta el correo."),
    "bad_email": N_("El correo no es válido."),
    "idn_not_allowed": N_("El correo usa un dominio internacional (no se admite)."),
    "missing_send_at": N_("Falta la fecha y hora de envío."),
    "missing_time": N_("Falta la hora de envío (solo hay fecha)."),
    "missing_date": N_("Falta la fecha de envío (solo hay hora)."),
    "bad_send_at": N_("La fecha y hora no se entiende. Usa dd/mm/aaaa hh:mm."),
    "send_at_past": N_("La fecha y hora de envío ya ha pasado."),
    "send_at_too_far": N_("La fecha de envío está a más de {days} días."),
    "missing_request": N_("Falta la petición para la IA."),
    "duplicate_email": N_("Este correo aparece en otra fila."),
}


def row_message(code: str) -> str:
    """Texto traducido del motivo de una fila (el código debe estar en ROW_MESSAGES)."""
    return tr(ROW_MESSAGES[code], days=MAX_DAYS_AHEAD)


class MappingError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _norm(header: str) -> str:
    text = unicodedata.normalize("NFKD", header).encode("ascii", "ignore").decode().lower()
    return " ".join(re.sub(r"[_:*]+", " ", text).split())


def suggest_mapping(headers: list[str]) -> dict[str, int]:
    """Propuesta a partir de las cabeceras. El usuario la confirma o la cambia."""
    out: dict[str, int] = {}
    for role in ROLES:
        for i, h in enumerate(headers):
            if i not in out.values() and _norm(h) in ALIASES[role]:
                out[role] = i
                break
    return out


def validate_mapping(mapping: dict, headers: list[str]) -> dict[str, int]:
    if not isinstance(mapping, dict) or set(mapping) - set(ROLES):
        raise MappingError("bad_mapping", t("La asignación de columnas no es válida."))
    cols = list(mapping.values())
    if any(type(c) is not int or not 0 <= c < len(headers) for c in cols) \
            or len(set(cols)) != len(cols):
        raise MappingError("bad_mapping", t("La asignación de columnas no es válida."))
    for role in REQUIRED_ROLES:
        if role not in mapping:
            raise MappingError("missing_email_column", t("Elige la columna del correo."))
    return dict(mapping)


_DMY = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4})(?:[ T]+(\d{1,2}):(\d{2})(?::(\d{2}))?)?")
_YMD = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T]+(\d{1,2}):(\d{2})(?::(\d{2}))?)?")
_TIME = re.compile(r"(\d{1,2}):(\d{2})(?::(\d{2}))?")
_SERIAL = re.compile(r"\d{1,6}(?:\.\d{1,17})?(?:[eE][-+]?\d{1,3})?")
EXCEL_EPOCH = datetime(1899, 12, 30)


def parse_send_at(text: str, is_excel_date: bool) -> datetime:
    """Hora local (sin zona). Lanza MappingError con el código de la fila."""
    text = text.strip()
    if not text:
        raise MappingError("missing_send_at", "")
    if is_excel_date and _SERIAL.fullmatch(text):
        serial = float(text)
        days, frac = int(serial), serial - int(serial)
        if days == 0:
            raise MappingError("missing_date", "")
        if frac == 0:
            raise MappingError("missing_time", "")
        # Redondeo al segundo: Excel guarda 10:00 como 0.41666666...
        return EXCEL_EPOCH + timedelta(days=days, seconds=round(frac * 86400))
    m = _DMY.fullmatch(text)
    if m:
        d, mo, y, h, mi, s = m.groups()
    else:
        m = _YMD.fullmatch(text)
        if m:
            y, mo, d, h, mi, s = m.groups()
        elif _TIME.fullmatch(text):
            raise MappingError("missing_date", "")
        else:
            raise MappingError("bad_send_at", "")
    if h is None:
        raise MappingError("missing_time", "")
    try:
        return datetime(int(y), int(mo), int(d), int(h), int(mi), int(s or 0))
    except ValueError:
        raise MappingError("bad_send_at", "") from None


def validate_rows(table: dict, mapping: dict, *, now: datetime | None = None,
                  require_request: bool = False) -> list[dict]:
    """Una entrada por fila: {"row", "ok", "errors", "warnings", "email", "send_at"}.
    send_at es "aaaa-mm-ddThh:mm:ss" (hora local) o None."""
    mapping = validate_mapping(mapping, table["headers"])
    now = now or datetime.now()
    dates = {tuple(d) for d in table["dates"]}
    out, seen = [], {}
    for i, row in enumerate(table["rows"]):
        errors, warnings, email, send_at = [], [], None, None
        raw = row[mapping["email"]].strip()
        if not raw:
            errors.append("missing_email")
        else:
            try:
                email = validate_email(raw)
            except ValidationError as e:
                errors.append("idn_not_allowed" if e.code == "idn_not_allowed" else "bad_email")
        if "send_at" in mapping:
            c = mapping["send_at"]
            try:
                when = parse_send_at(row[c], (i, c) in dates)
                if when <= now:
                    errors.append("send_at_past")
                elif when > now + timedelta(days=MAX_DAYS_AHEAD):
                    errors.append("send_at_too_far")
                else:
                    send_at = when.isoformat(timespec="seconds")
            except MappingError as e:
                errors.append(e.code)
        if require_request and ("request" not in mapping or not row[mapping["request"]].strip()):
            errors.append("missing_request")
        if email:
            key = email.lower()
            if key in seen:
                warnings.append("duplicate_email")
                out[seen[key]]["warnings"].append("duplicate_email")
            else:
                seen[key] = i
        out.append({"row": i, "ok": not errors, "errors": errors, "warnings": warnings,
                    "email": email, "send_at": send_at})
    for r in out:
        r["warnings"] = sorted(set(r["warnings"]))
    return out
