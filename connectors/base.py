"""Interfaz común de los conectores."""
from __future__ import annotations


class Backend:
    """Un conector concreto (Gmail, ...).

    `operations` declara qué operaciones de core.permissions.OPERATIONS sabe
    ejecutar. execute() solo se llama con contenido ya validado y aprobado, y
    devuelve (éxito, código_de_resultado) sin incluir datos privados.
    """
    name = "base"
    operations: frozenset[str] = frozenset()

    def execute(self, operation: str, args: dict) -> tuple[bool, str]:
        raise NotImplementedError
