"""Preferencias de la interfaz.

Paso 5: solo la vía para abrir el correo aprobado, con el valor por defecto
que eligió el usuario (Gmail en el navegador). El paso 6 (Ajustes) las hará
configurables y guardadas.
"""
from __future__ import annotations

DEFAULT_DELIVERY = "gmail_web"


def delivery() -> str:
    return DEFAULT_DELIVERY
