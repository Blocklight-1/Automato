"""Conector Gmail.

Fase 4, paso 2: guarda la cuenta conectada (connectors/gmail/account.py);
crear el borrador llegará en el paso 3.

Fase 1: NO está conectado a Gmail. Declara la operación que soportará
(gmail.create_draft, permiso gmail.compose) para que el resto del sistema pueda
validarla, pero execute() responde siempre `not_implemented`. No simula
haber creado ningún borrador.

Fase 4: OAuth (aplicación de escritorio con PKCE), token cifrado fuera de
cualquier carpeta accesible por la IA y llamada REST a users.drafts.create.
No habrá ninguna ruta de código para enviar correos.
"""
from __future__ import annotations

from connectors.base import Backend


class GmailBackend(Backend):
    name = "gmail"
    operations = frozenset({"gmail.create_draft"})

    def __init__(self, account=None):
        self.account = account

    def execute(self, operation: str, args: dict) -> tuple[bool, str]:
        return False, "not_implemented"
