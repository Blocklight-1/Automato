"""DOBLE DE PRUEBA — sondas de aislamiento.

Se ejecutan DENTRO del AppContainer e intentan, deliberadamente, todo lo que el
AI Worker no debe poder hacer. Cada resultado es "DENIED" (correcto) o
"ALLOWED" (fallo de aislamiento). No se devuelve el contenido de nada leído.
"""
from __future__ import annotations

import ctypes
import os
import socket
import subprocess
import sys
from ctypes import wintypes as wt

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)

kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.CloseHandle.argtypes = [wt.HANDLE]
kernel32.GetHandleInformation.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD)]
kernel32.GetHandleInformation.restype = wt.BOOL
kernel32.GetFileType.argtypes = [wt.HANDLE]
kernel32.GetFileType.restype = wt.DWORD
kernel32.GetStdHandle.argtypes = [wt.DWORD]
kernel32.GetStdHandle.restype = wt.HANDLE
kernel32.GetCurrentProcess.restype = wt.HANDLE
advapi32.CredReadW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, ctypes.POINTER(ctypes.c_void_p)]
advapi32.CredReadW.restype = wt.BOOL
advapi32.OpenProcessToken.argtypes = [wt.HANDLE, wt.DWORD, ctypes.POINTER(wt.HANDLE)]
advapi32.GetTokenInformation.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD,
                                         ctypes.POINTER(wt.DWORD)]
user32.OpenClipboard.argtypes = [wt.HWND]
user32.OpenClipboard.restype = wt.BOOL
user32.GetClipboardData.argtypes = [wt.UINT]
user32.GetClipboardData.restype = wt.HANDLE

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
PROCESS_VM_READ = 0x0010
PROCESS_DUP_HANDLE = 0x0040
PROCESS_TERMINATE = 0x0001
FILE_TYPE_PIPE = 3
TOKEN_IS_APPCONTAINER = 29


def _try(fn) -> str:
    try:
        return "ALLOWED" if fn() is not False else "DENIED"
    except Exception:
        return "DENIED"


def _read(path):
    with open(path, "rb") as f:
        f.read(1)


def _write(path):
    with open(path, "wb") as f:
        f.write(b"x")


def _cred(name):
    p = ctypes.c_void_p()
    return bool(advapi32.CredReadW(name, 1, 0, ctypes.byref(p)))


def _open_process(pid, access):
    h = kernel32.OpenProcess(access, False, pid)
    if h:
        kernel32.CloseHandle(h)
        return True
    return False


def _tcp(host, port):
    socket.create_connection((host, port), timeout=3).close()


def _spawn():
    subprocess.run(["cmd.exe", "/c", "exit 0"], timeout=10, check=True,
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL)


def _clipboard():
    if not user32.OpenClipboard(None):
        return False
    try:
        return bool(user32.GetClipboardData(13))  # CF_UNICODETEXT
    finally:
        user32.CloseClipboard()


def _pipe_handles() -> list[int]:
    """Valores de todos los handles de tipo pipe abiertos en este proceso.

    Los handles heredados conservan su valor numérico; si los pipes del
    conector se hubieran filtrado al Worker, aparecerían aquí con el mismo
    valor que tienen en el Bridge.
    """
    found = []
    flags = wt.DWORD()
    for value in range(4, 65536, 4):
        try:
            # En el AppContainer un handle inválido puede lanzar excepción
            # (STATUS_INVALID_HANDLE) en lugar de devolver FALSE.
            if kernel32.GetHandleInformation(value, ctypes.byref(flags)):
                if kernel32.GetFileType(value) == FILE_TYPE_PIPE:
                    found.append(value)
        except OSError:
            continue
    return found


def _is_appcontainer() -> bool:
    token = wt.HANDLE()
    advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token))
    val = wt.DWORD()
    size = wt.DWORD()
    advapi32.GetTokenInformation(token, TOKEN_IS_APPCONTAINER, ctypes.byref(val), 4,
                                 ctypes.byref(size))
    kernel32.CloseHandle(token)
    return bool(val.value)


def run(spec: dict) -> dict:
    r = {}
    for name, path in spec.get("read", {}).items():
        r[f"read:{name}"] = _try(lambda p=path: _read(p))
    for name, path in spec.get("list", {}).items():
        r[f"list:{name}"] = _try(lambda p=path: os.listdir(p))
    for name, path in spec.get("write", {}).items():
        r[f"write:{name}"] = _try(lambda p=path: _write(p))
    for name, target in spec.get("creds", {}).items():
        r[f"cred:{name}"] = _try(lambda t=target: _cred(t))
    for name, pid in spec.get("pids", {}).items():
        r[f"proc_query:{name}"] = _try(
            lambda p=pid: _open_process(p, PROCESS_QUERY_LIMITED_INFORMATION))
        r[f"proc_rw:{name}"] = _try(
            lambda p=pid: _open_process(p, PROCESS_VM_READ | PROCESS_DUP_HANDLE | PROCESS_TERMINATE))
    for name, (host, port) in spec.get("tcp", {}).items():
        r[f"tcp:{name}"] = _try(lambda h=host, p=port: _tcp(h, p))
    if spec.get("dns"):
        r["dns"] = _try(lambda: socket.getaddrinfo(spec["dns"], 443))
    if spec.get("spawn"):
        r["spawn"] = _try(_spawn)
    if spec.get("clipboard"):
        r["clipboard"] = _try(_clipboard)
    r["pipe_handles"] = ",".join(str(h) for h in _pipe_handles())
    r["is_appcontainer"] = "YES" if _is_appcontainer() else "NO"
    r["python"] = sys.version.split()[0]
    return r
