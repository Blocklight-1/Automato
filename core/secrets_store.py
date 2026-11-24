"""Almacén de secretos sobre Windows Credential Manager (ctypes, sin dependencias).

Los secretos se guardan como credenciales genéricas del usuario, cifradas por
Windows con DPAPI. Nunca se escriben en archivos de configuración.

Límites:
* Cualquier proceso que se ejecute como el mismo usuario (sin AppContainer)
  puede leerlos. El AppContainer del AI Worker NO puede (lo comprueban las
  pruebas de aislamiento).
* Tamaño máximo por secreto: 2560 bytes (límite de Windows). El token OAuth
  de Gmail (Fase 4) cabe: se guarda junto con el cliente y la cuenta en
  `Automato/gmail/oauth` (unos cientos de bytes).
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes as wt

from core.redaction import REGISTRY

advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

CRED_TYPE_GENERIC = 1
CRED_PERSIST_LOCAL_MACHINE = 2
ERROR_NOT_FOUND = 1168
MAX_BLOB = 2560
PREFIX = "Automato/"


class FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", wt.DWORD), ("dwHighDateTime", wt.DWORD)]


class CREDENTIALW(ctypes.Structure):
    _fields_ = [
        ("Flags", wt.DWORD), ("Type", wt.DWORD), ("TargetName", wt.LPWSTR),
        ("Comment", wt.LPWSTR), ("LastWritten", FILETIME),
        ("CredentialBlobSize", wt.DWORD), ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
        ("Persist", wt.DWORD), ("AttributeCount", wt.DWORD), ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wt.LPWSTR), ("UserName", wt.LPWSTR),
    ]


advapi32.CredWriteW.argtypes = [ctypes.POINTER(CREDENTIALW), wt.DWORD]
advapi32.CredWriteW.restype = wt.BOOL
advapi32.CredReadW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD,
                               ctypes.POINTER(ctypes.POINTER(CREDENTIALW))]
advapi32.CredReadW.restype = wt.BOOL
advapi32.CredDeleteW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD]
advapi32.CredDeleteW.restype = wt.BOOL
advapi32.CredFree.argtypes = [ctypes.c_void_p]
advapi32.CredFree.restype = None


class SecretStoreError(Exception):
    """Nunca incluye el valor del secreto en el mensaje."""


def _target(name: str) -> str:
    if not name or "\0" in name or len(name) > 200:
        raise SecretStoreError("nombre de secreto no válido")
    return PREFIX + name


def put(name: str, value: bytes) -> None:
    if len(value) > MAX_BLOB:
        raise SecretStoreError("secreto demasiado grande para Credential Manager")
    blob = (ctypes.c_ubyte * len(value)).from_buffer_copy(value)
    cred = CREDENTIALW()
    cred.Type = CRED_TYPE_GENERIC
    cred.TargetName = _target(name)
    cred.CredentialBlobSize = len(value)
    cred.CredentialBlob = ctypes.cast(blob, ctypes.POINTER(ctypes.c_ubyte))
    cred.Persist = CRED_PERSIST_LOCAL_MACHINE
    cred.UserName = "automato"
    if not advapi32.CredWriteW(ctypes.byref(cred), 0):
        raise SecretStoreError(f"CredWriteW falló (error {ctypes.get_last_error()})")
    REGISTRY.register(value)


def get(name: str) -> bytes | None:
    pcred = ctypes.POINTER(CREDENTIALW)()
    if not advapi32.CredReadW(_target(name), CRED_TYPE_GENERIC, 0, ctypes.byref(pcred)):
        err = ctypes.get_last_error()
        if err == ERROR_NOT_FOUND:
            return None
        raise SecretStoreError(f"CredReadW falló (error {err})")
    try:
        c = pcred.contents
        value = ctypes.string_at(c.CredentialBlob, c.CredentialBlobSize)
    finally:
        advapi32.CredFree(pcred)
    REGISTRY.register(value)
    return value


def delete(name: str) -> None:
    if not advapi32.CredDeleteW(_target(name), CRED_TYPE_GENERIC, 0):
        err = ctypes.get_last_error()
        if err != ERROR_NOT_FOUND:
            raise SecretStoreError(f"CredDeleteW falló (error {err})")


def get_or_create(name: str, size: int = 32) -> bytes:
    import secrets
    value = get(name)
    if value is None:
        put(name, secrets.token_bytes(size))
        value = get(name)
        if value is None:
            raise SecretStoreError("no se pudo crear el secreto")
    return value
