"""Lectura de la API key desde el portapapeles de Windows (solo para `provider`).

Motivo: en algunas consolas Ctrl+V no pega en una entrada oculta (getpass) y
genera un carácter de control invisible. Leer el portapapeles evita el
problema. Tras leerla, el portapapeles se VACÍA para que la clave no quede
disponible para otros programas.

Solo lo usa el comando del usuario; el AI Worker no tiene acceso al
portapapeles (bloqueado por su Job Object).
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes as wt

from core.i18n import t

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32.OpenClipboard.argtypes = [wt.HWND]
user32.OpenClipboard.restype = wt.BOOL
user32.GetClipboardData.argtypes = [wt.UINT]
user32.GetClipboardData.restype = wt.HANDLE
user32.EmptyClipboard.restype = wt.BOOL
user32.CloseClipboard.restype = wt.BOOL
kernel32.GlobalLock.argtypes = [wt.HGLOBAL]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [wt.HGLOBAL]
CF_UNICODETEXT = 13


class ClipboardError(Exception):
    pass


def take_text() -> str:
    """Devuelve el texto del portapapeles y lo vacía."""
    if not user32.OpenClipboard(None):
        raise ClipboardError(t("No se pudo abrir el portapapeles."))
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            raise ClipboardError(t("El portapapeles no contiene texto."))
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            raise ClipboardError(t("No se pudo leer el portapapeles."))
        try:
            text = ctypes.wstring_at(ptr)
        finally:
            kernel32.GlobalUnlock(handle)
        user32.EmptyClipboard()
        return text
    finally:
        user32.CloseClipboard()
