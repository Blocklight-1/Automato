"""Conector Gmail: crea BORRADORES (paso 3) y, solo si el usuario eligió un modo
de envío, ENVÍA (paso 3b) con users.messages.send.

Solo se llega a execute() después de todas las comprobaciones del anfitrión
(connectors/host.py): firma de aprobación, caducidad, contenido canónico, hash
y un solo uso. Aun así, este módulo vuelve a comprobar lo que va en las
cabeceras: es la última línea antes de Google.

SEGURIDAD:
* El correo lleva solo `To` y `Subject` (y las cabeceras MIME del cuerpo). Ni
  `From` (Gmail pone la cuenta conectada), ni `Cc`/`Bcc`, ni cabeceras que
  salgan del contenido.
* Solo hay dos peticiones a Gmail: crear borrador (DRAFTS_PATH) y enviar
  (SEND_PATH). Enviar solo ocurre con la operación gmail.send, que el anfitrión
  (connectors/host.py + connectors/send_limits.py) solo deja pasar si el modo
  de envío del usuario lo permite y dentro de sus límites.
* Reintentos: solo uno, y solo tras un 401 (token de acceso caducado: es
  seguro que no se creó ni se envió nada). Tras un tiempo agotado o un 5xx NO
  se reintenta: el borrador podría existir ya, o el correo haber salido, y se
  duplicaría.
* Resultado: un código. En la auditoría, solo el hash del id del borrador.
"""
from __future__ import annotations

import base64
import hashlib
import re
from email.message import EmailMessage
from email.policy import SMTP

from connectors.base import Backend
from connectors.gmail.google_http import GoogleError
from connectors.gmail.oauth import OAuthError
from core import validation as v

DRAFTS_PATH = "/gmail/v1/users/me/drafts"
SEND_PATH = "/gmail/v1/users/me/messages/send"
_DRAFT_ID = re.compile(r"[A-Za-z0-9_\-]{1,128}")
# Caracteres de control y separadores de línea Unicode: nunca en una cabecera.
_HEADER_FORBIDDEN = re.compile(r"[\x00-\x1f\x7f\x85  ]")
MAX_SUBJECT = 200
MAX_BODY = 20000

# Códigos de GoogleError que dejan el resultado INCIERTO (el borrador podría
# haberse creado): no se reintenta y se avisa de revisar Borradores.
_UNCERTAIN = {"timeout", "server_error", "connection_failed", "tls_error", "not_json",
              "invalid_json", "response_too_large"}


class UnsafeContent(Exception):
    pass


def build_mime(to: str, subject: str, body: str) -> bytes:
    """Correo en RFC 5322 con solo To, Subject y el cuerpo en texto plano UTF-8."""
    if not isinstance(to, str) or v.validate_email(to) != to:
        raise UnsafeContent("bad_to")
    if (not isinstance(subject, str) or not 1 <= len(subject) <= MAX_SUBJECT
            or _HEADER_FORBIDDEN.search(subject)):
        raise UnsafeContent("bad_subject")
    if not isinstance(body, str) or not 1 <= len(body) <= MAX_BODY or "\x00" in body:
        raise UnsafeContent("bad_body")
    msg = EmailMessage(policy=SMTP)
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body, charset="utf-8")
    return msg.as_bytes()


class GmailBackend(Backend):
    name = "gmail"
    operations = frozenset({"gmail.create_draft", "gmail.send"})

    def __init__(self, account=None, audit=None):
        self.account = account
        self.audit = audit or (lambda event, **f: None)

    def execute(self, operation: str, args: dict) -> tuple[bool, str]:
        if operation == "gmail.create_draft":
            path, kind = DRAFTS_PATH, "draft"
        elif operation == "gmail.send":
            path, kind = SEND_PATH, "send"
        else:
            return False, "operation_not_supported"
        if self.account is None:
            return False, "gmail_not_connected"
        try:
            raw = build_mime(args.get("to"), args.get("subject"), args.get("body"))
        except (UnsafeContent, v.ValidationError) as e:
            self.audit(f"gmail_{kind}_refused", code=getattr(e, "code", str(e)))
            return False, "gmail_unsafe_content"
        encoded = base64.urlsafe_b64encode(raw).decode("ascii")
        # drafts.create recibe {"message": {"raw"}}; messages.send, {"raw"}.
        payload = {"message": {"raw": encoded}} if kind == "draft" else {"raw": encoded}
        uncertain = "gmail_unavailable" if kind == "draft" else "gmail_send_uncertain"
        for attempt in (1, 2):
            try:
                token = self.account.access_token()
            except OAuthError as e:
                if e.code in ("reconnect_needed", "not_connected"):
                    return False, f"gmail_{e.code}"
                return False, "gmail_auth_failed"
            try:
                resp = self.account.client.post_json("gmail", path, payload, bearer=token)
            except GoogleError as e:
                if e.code == "unauthorized" and attempt == 1:
                    self.account.invalidate_access()
                    continue
                if e.code in _UNCERTAIN:
                    self.audit(f"gmail_{kind}_uncertain", code=e.code)
                    return False, uncertain
                return False, {"forbidden": "gmail_forbidden",
                               "rate_limited": "gmail_rate_limited"}.get(e.code, "gmail_error")
            item_id = resp.get("id")
            if not isinstance(item_id, str) or not _DRAFT_ID.fullmatch(item_id):
                # Respuesta 200 sin id reconocible: probablemente se creó o envió.
                self.audit(f"gmail_{kind}_uncertain", code="bad_response")
                return False, uncertain
            digest = hashlib.sha256(item_id.encode()).hexdigest()
            if kind == "draft":
                self.audit("gmail_draft_created", draft_sha256=digest, bytes=len(raw))
                return True, "draft_created"
            self.audit("gmail_sent", message_sha256=digest, bytes=len(raw))
            return True, "sent"
        return False, "gmail_auth_failed"
