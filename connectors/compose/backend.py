"""Conector "abrir el correo preparado" (Fase 3, paso 5).

Recibe un contenido ya validado y aprobado (el anfitrión ha comprobado la
firma, la caducidad, el hash y que no se reutiliza), construye el enlace con
core.compose_links y lo abre con el programa predeterminado de Windows
(navegador o programa de correo). El usuario revisa y pulsa Enviar: Automato
no envía nada.

No registra el enlace ni el contenido. El texto queda en el historial del
navegador (decisión del usuario, 2026-11-24).
"""
from __future__ import annotations

import os

from connectors.base import Backend
from core import compose_links


class ComposeBackend(Backend):
    name = "compose"
    operations = frozenset({"mail.open_compose"})

    def __init__(self, opener=None):
        self.opener = opener or os.startfile

    def execute(self, operation: str, args: dict) -> tuple[bool, str]:
        if operation != "mail.open_compose" or args["via"] not in compose_links.VIAS:
            return False, "operation_not_supported"
        url = compose_links.build(args["via"], args["to"], args["subject"], args["body"])
        # Defensa en profundidad: destino fijo y tamaño máximo.
        if not url.startswith(compose_links.VIAS[args["via"]]) or \
                len(url) > compose_links.MAX_LINK:
            return False, "link_refused"
        self.opener(url)
        return True, "opened"


class CompositeBackend(Backend):
    """Reúne varios conectores en el mismo proceso anfitrión."""
    name = "composite"

    def __init__(self, *backends: Backend):
        self.backends = backends
        self.operations = frozenset(op for b in backends for op in b.operations)

    def execute(self, operation: str, args: dict) -> tuple[bool, str]:
        for b in self.backends:
            if operation in b.operations:
                return b.execute(operation, args)
        return False, "operation_not_supported"
