"""Enlaces para abrir un correo ya preparado (Fase 3, paso 5).

El usuario pulsa Enviar en su correo; Automato no envía nada. Lo usan la
validación (core.permissions: el enlace debe caber) y el conector (que lo
construye él mismo a partir del contenido aprobado y lo abre).

Estado de la documentación (comprobado el 2026-11-24):
* mailto: es un estándar oficial (RFC 6068).
* Gmail web (mail.google.com/mail/?view=cm) y Outlook web
  (outlook.office.com/mail/deeplink/compose) NO están documentados por Google
  ni por Microsoft. Funcionan y se usan mucho, pero podrían cambiar sin aviso.
  La interfaz lo indica. Decisión del usuario: Gmail web por defecto.
* Longitud: sin cifra oficial. En Windows, más de ~2 048-2 083 caracteres se
  pueden cortar sin aviso. Por eso MAX_LINK = 2000 y, si no cabe, no se abre.

SEGURIDAD: todos los valores se codifican por completo (quote con safe=""),
así que ningún texto puede añadir parámetros ni cambiar el destino. El
esquema y el servidor son fijos.
"""
from __future__ import annotations

from urllib.parse import quote

from core.i18n import N_

MAX_LINK = 2000

VIAS = {
    "gmail_web": "https://mail.google.com/mail/?view=cm&fs=1",
    "outlook_web": "https://outlook.office.com/mail/deeplink/compose?",
    "mailto": "mailto:",
}

LABELS = {
    "gmail_web": N_("Gmail en el navegador"),
    "outlook_web": N_("Outlook en el navegador"),
    "mailto": N_("tu programa de correo"),
}

UNDOCUMENTED = frozenset({"gmail_web", "outlook_web"})


def _q(text: str) -> str:
    return quote(text, safe="")


def _addr(to: str) -> str:
    # La dirección ya viene validada (validate_email); "@" se deja legible.
    return quote(to, safe="@")


def build(via: str, to: str, subject: str, body: str) -> str:
    if via not in VIAS:
        raise ValueError("via")
    if via == "mailto":
        # RFC 6068: saltos de línea como CRLF codificado.
        crlf = body.replace("\r\n", "\n").replace("\n", "\r\n")
        return f"mailto:{_addr(to)}?subject={_q(subject)}&body={_q(crlf)}"
    if via == "gmail_web":
        return f"{VIAS[via]}&to={_addr(to)}&su={_q(subject)}&body={_q(body)}"
    return f"{VIAS[via]}to={_addr(to)}&subject={_q(subject)}&body={_q(body)}"


def fits(via: str, to: str, subject: str, body: str) -> bool:
    return len(build(via, to, subject, body)) <= MAX_LINK
