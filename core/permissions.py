"""Operaciones permitidas y política del usuario.

SEGURIDAD:
* La lista de operaciones (OPERATIONS) está en el código. No existe ningún
  mensaje que permita a la IA añadir, activar o ampliar operaciones.
* La política (qué operaciones están activas, dominios permitidos, límites) la
  define el USUARIO en policy.json, en su carpeta de datos con ACL restrictiva
  que el AppContainer no puede leer ni escribir. La IA no participa.
* validate_proposal() es la única puerta para convertir una propuesta de la IA
  en una operación. La usan el Security Bridge y, de nuevo e independientemente,
  el conector (defensa en profundidad).

Fase 1: solo existe gmail.create_draft (crear BORRADOR).
Fase 4, paso 3b: existe gmail.send, pero solo se usa si el USUARIO elige en su
política un modo de envío distinto de "draft" (ver SEND_MODES). La IA no puede
elegir ni cambiar el modo.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

from common.ipc import canonical_dumps, strict_loads
from core import attachments as att
from core import compose_links
from core import validation as v

DEFAULTS_FILE = Path(__file__).resolve().parent.parent / "config" / "defaults.json"
MAX_POLICY_BYTES = 64 * 1024

_DOMAIN = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}")


@dataclass(frozen=True)
class OperationSpec:
    name: str
    connector: str
    args_schema: v.Obj
    description: str


ORIGINS = ("ai", "user")

# Modos de envío (decisión del usuario, 2026-11-25). Los elige el usuario en
# Ajustes; por defecto, "draft".
#   draft         borrador con aprobación (el usuario envía desde Gmail)
#   approve_send  aprobar = enviar
#   auto_manual   lo que escribe el usuario se envía sin aprobación; lo de la IA, con ella
#   auto_all      todo se envía sin aprobación (con aviso al activarlo)
SEND_MODES = ("draft", "approve_send", "auto_manual", "auto_all")
# Tope FIJO de envíos al día (Fase 6, decisión del usuario del 2026-11-27).
# La ayuda oficial de Gmail (support.google.com/mail/answer/22839, consultada el
# 2026-11-27) bloquea la cuenta personal si se envían más de 500 correos al día.
# Se deja un margen de 100 para lo que salga por otras vías (móvil, Gmail web).
# Automato nunca lo supera, aunque Ajustes diga más o "sin límite" (0).
GMAIL_DAILY_HARD_CAP = 400

SENDING_DEFAULTS = {"mode": "draft", "max_per_hour": 10, "max_per_day": 50,
                    "undo_seconds": 30, "paused": False}

# Datos del usuario para rellenar los marcadores de la IA (paso 4a). Opcionales
# y desactivados por defecto. Una cadena vacía = sin dato (no se rellena).
PROFILE_FIELDS = ("name", "company", "role")
PROFILE_DEFAULTS = {"fill_placeholders": False, "name": "", "company": "", "role": ""}

# Adjuntos (paso 5). Opcionales y desactivados por defecto. allow_zip: ZIP
# permitido; allow_auto_send: un correo con adjuntos puede salir solo en los
# modos automáticos (por defecto, espera siempre la aprobación).
ATTACHMENTS_DEFAULTS = {"enabled": False, "allow_zip": False, "allow_auto_send": False}

# Fase 6 (paso 4): ajustes de los envíos por lotes. Decisiones E1-E6 del usuario
# (2026-11-28): todas ajustables, con la opción recomendada por defecto.
BATCH_OVER_LIMIT = ("wait", "skip")
BATCH_DEFAULTS = {
    "send_in_draft_mode": False,       # E1: con el modo "solo borradores", el lote no envía
    "resume_without_approval": False,  # E2: al reabrir, lo pendiente se vuelve a aprobar
    "pause_after_failures": 3,         # E3: fallos seguidos que pausan el lote
    "over_limit": "wait",              # E4: las filas fuera del límite esperan (o se saltan)
    "start_margin_seconds": 30,        # E5: margen para cancelar antes del primer envío
    "keep_days": 0,                    # E6: días que se guarda el lote terminado (0 = nada)
    "ai_max_rows": 200,                # F1: filas que la IA redacta como máximo por lote
    # Revisión de seguridad del paso 8 (usuario, 2026-11-28), ajustables:
    "allow_cell_links": False,         # un enlace dentro de una celda deja la fila en error
    "drafts_use_daily_limit": False,   # los borradores de un lote no cuentan para el límite
}

OPERATIONS: dict[str, OperationSpec] = {
    "gmail.create_draft": OperationSpec(
        name="gmail.create_draft",
        connector="gmail",
        args_schema=v.Obj(required={
            "to": v.Str(min_len=3, max_len=254),
            "subject": v.Str(min_len=1, max_len=200),
            "body": v.Str(min_len=1, max_len=20000, multiline=True),
        }, optional={"origin": v.Str(min_len=2, max_len=4),
                     "attachments": att.ATTACHMENTS_SCHEMA}),
        description="Crear un borrador en Gmail (no se envía).",
    ),
    # Fase 4, paso 3b: ENVIAR. Mismo contenido que el borrador; solo se llega a
    # ella si el modo de envío del usuario no es "draft".
    "gmail.send": OperationSpec(
        name="gmail.send",
        connector="gmail",
        args_schema=v.Obj(required={
            "to": v.Str(min_len=3, max_len=254),
            "subject": v.Str(min_len=1, max_len=200),
            "body": v.Str(min_len=1, max_len=20000, multiline=True),
        }, optional={"origin": v.Str(min_len=2, max_len=4),
                     "attachments": att.ATTACHMENTS_SCHEMA}),
        description="Enviar el correo (solo si el usuario eligió un modo de envío).",
    ),
    # Fase 3, paso 5: abrir el correo ya preparado para que el usuario pulse
    # Enviar. La vía (dónde se abre) la fija el usuario, nunca la IA.
    "mail.open_compose": OperationSpec(
        name="mail.open_compose",
        connector="compose",
        args_schema=v.Obj(required={
            "to": v.Str(min_len=3, max_len=254),
            "subject": v.Str(min_len=1, max_len=200),
            "body": v.Str(min_len=1, max_len=20000, multiline=True),
            "via": v.Str(min_len=1, max_len=32),
        }, optional={"origin": v.Str(min_len=2, max_len=4)}),
        description="Abrir el correo preparado para que el usuario lo envíe.",
    ),
}

_DOMAIN_LIST = v.Array(item=v.Str(min_len=4, max_len=253, pattern=_DOMAIN), max_items=200)

POLICY_SCHEMA = v.Obj(required={
    "version": v.Int(min_value=1, max_value=1),
    "operations": v.Obj(optional={
        name: v.Obj(required={"enabled": v.Bool(), "max_per_day": v.Int(0, 500)})
        for name in OPERATIONS
    }),
    "recipients": v.Obj(required={"allowed_domains": _DOMAIN_LIST,
                                  "blocked_domains": _DOMAIN_LIST}),
    # allow_user_links: enlaces https en correos escritos por el usuario.
    # allow_ai_links: enlaces en correos de la IA, solo a allowed_domains.
    # Ambos opcionales y apagados por defecto (Ajustes, Fase 3, paso 6).
    "links": v.Obj(required={"allowed_domains": _DOMAIN_LIST},
                   optional={"allow_user_links": v.Bool(), "allow_ai_links": v.Bool()}),
    "approval_ttl_seconds": v.Int(min_value=30, max_value=1800),
    # Fase 4, paso 3b. Opcional: si falta, SENDING_DEFAULTS. 0 = sin límite.
    "limits": v.Obj(required={
        "max_pending": v.Int(1, 100),
        "max_proposals_per_task": v.Int(1, 10),
        "max_task_chars": v.Int(1, 20000),
    }),
}, optional={
    "sending": v.Obj(required={
        "mode": v.Str(min_len=4, max_len=16),
        "max_per_hour": v.Int(0, 1000),
        "max_per_day": v.Int(0, 10000),
        "undo_seconds": v.Int(0, 120),
        "paused": v.Bool(),
    }),
    # Paso 4a. Opcional: si falta, PROFILE_DEFAULTS.
    "profile": v.Obj(required={
        "fill_placeholders": v.Bool(),
        "name": v.Str(min_len=0, max_len=200),
        "company": v.Str(min_len=0, max_len=200),
        "role": v.Str(min_len=0, max_len=200),
    }),
    # Paso 5. Opcional: si falta, ATTACHMENTS_DEFAULTS.
    "attachments": v.Obj(required={
        "enabled": v.Bool(),
        "allow_zip": v.Bool(),
        "allow_auto_send": v.Bool(),
    }),
    # Fase 6. Opcional: si falta, BATCH_DEFAULTS.
    "batches": v.Obj(required={
        "send_in_draft_mode": v.Bool(),
        "resume_without_approval": v.Bool(),
        "pause_after_failures": v.Int(1, 50),
        "over_limit": v.Str(min_len=4, max_len=4),
        "start_margin_seconds": v.Int(0, 600),
        "keep_days": v.Int(0, 365),
    }, optional={"ai_max_rows": v.Int(1, 5000), "allow_cell_links": v.Bool(),
                 "drafts_use_daily_limit": v.Bool()}),
})


@dataclass(frozen=True)
class Policy:
    data: dict
    sha256: str

    def operation_enabled(self, name: str) -> bool:
        op = self.data["operations"].get(name)
        return bool(op and op["enabled"])

    def max_per_day(self, name: str) -> int:
        op = self.data["operations"].get(name)
        return op["max_per_day"] if op else 0

    @property
    def ttl(self) -> int:
        return self.data["approval_ttl_seconds"]

    @property
    def limits(self) -> dict:
        return self.data["limits"]

    @property
    def sending(self) -> dict:
        return {**SENDING_DEFAULTS, **self.data.get("sending", {})}

    @property
    def profile(self) -> dict:
        return {**PROFILE_DEFAULTS, **self.data.get("profile", {})}

    @property
    def attachments(self) -> dict:
        return {**ATTACHMENTS_DEFAULTS, **self.data.get("attachments", {})}

    @property
    def batches(self) -> dict:
        return {**BATCH_DEFAULTS, **self.data.get("batches", {})}


def parse_policy(raw: bytes) -> Policy:
    if len(raw) > MAX_POLICY_BYTES:
        raise v.ValidationError("policy_too_large")
    data = strict_loads(raw)
    v.check(POLICY_SCHEMA, data, "$policy")
    if "sending" in data and data["sending"]["mode"] not in SEND_MODES:
        raise v.ValidationError("bad_send_mode", "$policy.sending.mode")
    if "batches" in data and data["batches"]["over_limit"] not in BATCH_OVER_LIMIT:
        raise v.ValidationError("bad_over_limit", "$policy.batches.over_limit")
    for field in PROFILE_FIELDS:
        value = data.get("profile", {}).get(field, "")
        if value and v.validate_profile_value(value, f"$policy.profile.{field}") != value:
            raise v.ValidationError("not_normalized", f"$policy.profile.{field}")
    return Policy(data=data, sha256=hashlib.sha256(canonical_dumps(data)).hexdigest())


def load_policy(path: Path) -> Policy:
    """Carga la política del usuario; si no existe, usa la predeterminada."""
    source = path if path.exists() else DEFAULTS_FILE
    return parse_policy(source.read_bytes())


def write_default_policy(path: Path) -> None:
    if not path.exists():
        policy = parse_policy(DEFAULTS_FILE.read_bytes())
        path.write_text(json.dumps(policy.data, indent=2, ensure_ascii=False), encoding="utf-8")


def set_links(path: Path, *, allow_user_links: bool, allow_ai_links: bool,
              allowed_domains: list[str]) -> tuple[dict, dict]:
    """Cambia los ajustes de enlaces en la política del usuario. Devuelve
    (antes, después). Valida antes de escribir: nunca guarda algo inválido."""
    current = load_policy(path)
    data = json.loads(json.dumps(current.data))
    before = dict(data["links"])
    domains = sorted({d.strip().lower().rstrip(".") for d in allowed_domains if d.strip()})
    data["links"] = {"allowed_domains": domains, "allow_user_links": bool(allow_user_links),
                     "allow_ai_links": bool(allow_ai_links)}
    parse_policy(json.dumps(data).encode())
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return before, data["links"]


def set_sending(path: Path, **changes) -> tuple[dict, dict]:
    """Cambia el modo y los límites de envío. Devuelve (antes, después).
    Valida antes de escribir: nunca guarda algo inválido."""
    current = load_policy(path)
    data = json.loads(json.dumps(current.data))
    before = current.sending
    after = {**before}
    for k, val in changes.items():
        if k not in SENDING_DEFAULTS:
            raise v.ValidationError("unknown_sending_option")
        after[k] = val
    if after["mode"] not in SEND_MODES:
        raise v.ValidationError("bad_send_mode")
    data["sending"] = after
    parse_policy(json.dumps(data).encode())
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return before, after


def set_profile(path: Path, **changes) -> tuple[dict, dict]:
    """Cambia los datos del perfil. Devuelve (antes, después). Los valores se
    validan y normalizan; "" borra un dato. Nunca guarda algo inválido."""
    current = load_policy(path)
    data = json.loads(json.dumps(current.data))
    before = current.profile
    after = {**before}
    for k, val in changes.items():
        if k == "fill_placeholders":
            if type(val) is not bool:
                raise v.ValidationError("expected_bool", "$.profile.fill_placeholders")
            after[k] = val
        elif k in PROFILE_FIELDS:
            after[k] = "" if val in ("", None) or (isinstance(val, str) and not val.strip()) \
                else v.validate_profile_value(val, f"$.profile.{k}")
        else:
            raise v.ValidationError("unknown_profile_option")
    data["profile"] = after
    parse_policy(json.dumps(data).encode())
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return before, after


def set_attachments(path: Path, **changes) -> tuple[dict, dict]:
    """Cambia los ajustes de adjuntos. Devuelve (antes, después). Nunca guarda
    algo inválido."""
    current = load_policy(path)
    data = json.loads(json.dumps(current.data))
    before = current.attachments
    after = {**before}
    for k, val in changes.items():
        if k not in ATTACHMENTS_DEFAULTS:
            raise v.ValidationError("unknown_attachments_option")
        if type(val) is not bool:
            raise v.ValidationError("expected_bool", f"$.attachments.{k}")
        after[k] = val
    data["attachments"] = after
    parse_policy(json.dumps(data).encode())
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return before, after


def set_batches(path: Path, **changes) -> tuple[dict, dict]:
    """Cambia los ajustes de los lotes. Devuelve (antes, después). Nunca guarda
    algo inválido."""
    current = load_policy(path)
    data = json.loads(json.dumps(current.data))
    before = current.batches
    after = {**before}
    for k, val in changes.items():
        if k not in BATCH_DEFAULTS or type(val) is not type(BATCH_DEFAULTS[k]):
            raise v.ValidationError("unknown_batches_option")
        after[k] = val
    data["batches"] = after
    parse_policy(json.dumps(data).encode())
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return before, after


def add_missing_operations(path: Path) -> list[str]:
    """Añade a la política del usuario las operaciones nuevas de esta versión,
    con sus valores predeterminados. No toca las que ya tiene: si el usuario
    desactivó una, sigue desactivada. Devuelve las añadidas."""
    current = parse_policy(path.read_bytes())
    defaults = parse_policy(DEFAULTS_FILE.read_bytes())
    missing = [n for n in defaults.data["operations"] if n not in current.data["operations"]]
    if missing:
        data = json.loads(json.dumps(current.data))
        for n in missing:
            data["operations"][n] = dict(defaults.data["operations"][n])
        parse_policy(json.dumps(data).encode())  # nunca se guarda algo inválido
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return missing


def validate_proposal(operation, args, policy: Policy) -> tuple[dict, list[str]]:
    """Valida una propuesta y devuelve (contenido_canónico, avisos).

    El contenido canónico es exactamente lo que verá el usuario, lo que firmará
    su aprobación y lo que ejecutará el conector.
    Lanza ValidationError con un código estable si algo no es aceptable.
    """
    if type(operation) is not str or operation not in OPERATIONS:
        raise v.ValidationError("unknown_operation")
    if not policy.operation_enabled(operation):
        raise v.ValidationError("operation_disabled")
    spec = OPERATIONS[operation]
    if type(args) is not dict:
        raise v.ValidationError("expected_object", "$.args")
    normalized = {k: (v.normalize_text(x) if type(x) is str else x) for k, x in args.items()}
    v.check(spec.args_schema, normalized, "$.args")

    if operation in ("gmail.create_draft", "gmail.send", "mail.open_compose"):
        normalized["to"] = v.validate_email(normalized["to"])
        domain = normalized["to"].split("@")[1]
        rec = policy.data["recipients"]
        if v.domain_matches(domain, rec["blocked_domains"]):
            raise v.ValidationError("recipient_blocked", "$.args.to")
        if rec["allowed_domains"] and not v.domain_matches(domain, rec["allowed_domains"]):
            raise v.ValidationError("recipient_not_allowed", "$.args.to")
        if not normalized["subject"].strip() or not normalized["body"].strip():
            raise v.ValidationError("empty_text")
        # Origen: lo fija SIEMPRE el Bridge ("user" o "ai"); si falta, se aplica
        # la regla más estricta (la de la IA).
        origin = normalized.get("origin", "ai")
        if origin not in ORIGINS:
            raise v.ValidationError("bad_origin", "$.args.origin")
        links = policy.data["links"]
        any_https = origin == "user" and links.get("allow_user_links", False)
        allowed_links = links["allowed_domains"] if (
            origin == "ai" and links.get("allow_ai_links", False)) else []
        for fld in ("subject", "body"):
            v.check_no_code(normalized[fld], f"$.args.{fld}")
            v.check_links(normalized[fld], allowed_links, f"$.args.{fld}",
                          allow_any_https=any_https)
        if "attachments" in normalized:
            # Paso 5: solo metadatos (nombre, tamaño, tipo y huella); el archivo
            # lo comprueba el conector en su copia congelada.
            normalized["attachments"] = att.validate_list(normalized["attachments"],
                                                          policy.attachments)
        warnings = v.content_warnings(normalized["subject"] + "\n" + normalized["body"])
        if operation == "mail.open_compose":
            if normalized["via"] not in compose_links.VIAS:
                raise v.ValidationError("bad_via", "$.args.via")
            if not compose_links.fits(normalized["via"], normalized["to"],
                                      normalized["subject"], normalized["body"]):
                raise v.ValidationError("too_long_for_link", "$.args.body")
    else:  # pragma: no cover - no hay más operaciones
        raise v.ValidationError("unknown_operation")

    return {"operation": operation, "args": normalized}, warnings


def content_hash(canonical: dict) -> str:
    return hashlib.sha256(canonical_dumps(canonical)).hexdigest()
