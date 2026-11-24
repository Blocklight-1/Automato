"""Primitivas de aislamiento de Windows mediante ctypes (sin dependencias).

SEGURIDAD — este módulo concentra el aislamiento real de Automato:

* AppContainer: el AI Worker se ejecuta con un token "lowbox". Por defecto no
  puede leer los archivos del usuario, ni el Credential Manager, ni abrir
  procesos del usuario, ni usar la red (no se le concede ninguna capability).
  Solo puede leer lo que se le concede explícitamente por ACL a su SID.
* Lista explícita de handles heredables (PROC_THREAD_ATTRIBUTE_HANDLE_LIST):
  el hijo recibe ÚNICAMENTE sus handles de stdin/stdout/stderr, aunque el
  proceso padre tenga otros handles heredables (p. ej. los del conector).
* Job Object: mata al hijo si el padre muere, impide crear procesos hijos,
  limita la memoria y bloquea el portapapeles y otros recursos de escritorio.

Si una llamada falla se lanza WinSecError con el código de Windows; nunca se
continúa en modo degradado.
"""
from __future__ import annotations

import ctypes
import os
import subprocess
from ctypes import wintypes as wt
from dataclasses import dataclass
from pathlib import Path

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
userenv = ctypes.WinDLL("userenv", use_last_error=True)

PSID = ctypes.c_void_p
HRESULT = ctypes.c_long

SYSTEM_SID = "S-1-5-18"

# Constantes de Win32
EXTENDED_STARTUPINFO_PRESENT = 0x00080000
CREATE_SUSPENDED = 0x00000004
CREATE_NO_WINDOW = 0x08000000
CREATE_UNICODE_ENVIRONMENT = 0x00000400
STARTF_USESTDHANDLES = 0x00000100
PROC_THREAD_ATTRIBUTE_HANDLE_LIST = 0x00020002
PROC_THREAD_ATTRIBUTE_SECURITY_CAPABILITIES = 0x00020009
ERROR_INSUFFICIENT_BUFFER = 122
HRESULT_ALREADY_EXISTS = ctypes.c_long(0x800700B7).value
WAIT_OBJECT_0 = 0
WAIT_TIMEOUT = 0x102
INFINITE = 0xFFFFFFFF
TOKEN_QUERY = 0x0008
TOKEN_USER_CLASS = 1

JobObjectBasicUIRestrictions = 4
JobObjectExtendedLimitInformation = 9
JOB_OBJECT_LIMIT_ACTIVE_PROCESS = 0x00000008
JOB_OBJECT_LIMIT_PROCESS_MEMORY = 0x00000100
JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION = 0x00000400
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
# Todas las restricciones de UI: handles USER ajenos, portapapeles (lectura y
# escritura), parámetros del sistema, pantalla, átomos globales, escritorios y
# cierre de sesión.
JOB_OBJECT_UILIMIT_ALL = 0x000000FF


class WinSecError(OSError):
    pass


def _check(ok, what: str):
    if not ok:
        err = ctypes.get_last_error()
        raise WinSecError(err, f"{what} falló (error {err})")
    return ok


class STARTUPINFOW(ctypes.Structure):
    _fields_ = [
        ("cb", wt.DWORD), ("lpReserved", wt.LPWSTR), ("lpDesktop", wt.LPWSTR),
        ("lpTitle", wt.LPWSTR), ("dwX", wt.DWORD), ("dwY", wt.DWORD),
        ("dwXSize", wt.DWORD), ("dwYSize", wt.DWORD), ("dwXCountChars", wt.DWORD),
        ("dwYCountChars", wt.DWORD), ("dwFillAttribute", wt.DWORD),
        ("dwFlags", wt.DWORD), ("wShowWindow", wt.WORD), ("cbReserved2", wt.WORD),
        ("lpReserved2", ctypes.c_void_p), ("hStdInput", wt.HANDLE),
        ("hStdOutput", wt.HANDLE), ("hStdError", wt.HANDLE),
    ]


class STARTUPINFOEXW(ctypes.Structure):
    _fields_ = [("StartupInfo", STARTUPINFOW), ("lpAttributeList", ctypes.c_void_p)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", wt.HANDLE), ("hThread", wt.HANDLE),
                ("dwProcessId", wt.DWORD), ("dwThreadId", wt.DWORD)]


class SECURITY_CAPABILITIES(ctypes.Structure):
    _fields_ = [("AppContainerSid", PSID), ("Capabilities", ctypes.c_void_p),
                ("CapabilityCount", wt.DWORD), ("Reserved", wt.DWORD)]


class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_longlong),
        ("PerJobUserTimeLimit", ctypes.c_longlong),
        ("LimitFlags", wt.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wt.DWORD),
        ("Affinity", ctypes.c_size_t), ("PriorityClass", wt.DWORD),
        ("SchedulingClass", wt.DWORD),
    ]


class IO_COUNTERS(ctypes.Structure):
    _fields_ = [(n, ctypes.c_ulonglong) for n in (
        "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
        "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]


class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
        ("IoInfo", IO_COUNTERS), ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class JOBOBJECT_BASIC_UI_RESTRICTIONS(ctypes.Structure):
    _fields_ = [("UIRestrictionsClass", wt.DWORD)]


# --- Firmas de funciones (imprescindible en 64 bits para no truncar punteros)
userenv.CreateAppContainerProfile.argtypes = [
    wt.LPCWSTR, wt.LPCWSTR, wt.LPCWSTR, ctypes.c_void_p, wt.DWORD, ctypes.POINTER(PSID)]
userenv.CreateAppContainerProfile.restype = HRESULT
userenv.DeriveAppContainerSidFromAppContainerName.argtypes = [wt.LPCWSTR, ctypes.POINTER(PSID)]
userenv.DeriveAppContainerSidFromAppContainerName.restype = HRESULT
userenv.DeleteAppContainerProfile.argtypes = [wt.LPCWSTR]
userenv.DeleteAppContainerProfile.restype = HRESULT

advapi32.FreeSid.argtypes = [PSID]
advapi32.FreeSid.restype = ctypes.c_void_p
advapi32.ConvertSidToStringSidW.argtypes = [PSID, ctypes.POINTER(ctypes.c_void_p)]
advapi32.ConvertSidToStringSidW.restype = wt.BOOL
advapi32.OpenProcessToken.argtypes = [wt.HANDLE, wt.DWORD, ctypes.POINTER(wt.HANDLE)]
advapi32.OpenProcessToken.restype = wt.BOOL
advapi32.GetTokenInformation.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                         wt.DWORD, ctypes.POINTER(wt.DWORD)]
advapi32.GetTokenInformation.restype = wt.BOOL

kernel32.LocalFree.argtypes = [ctypes.c_void_p]
kernel32.LocalFree.restype = ctypes.c_void_p
kernel32.GetCurrentProcess.argtypes = []
kernel32.GetCurrentProcess.restype = wt.HANDLE
kernel32.CloseHandle.argtypes = [wt.HANDLE]
kernel32.CloseHandle.restype = wt.BOOL
kernel32.InitializeProcThreadAttributeList.argtypes = [
    ctypes.c_void_p, wt.DWORD, wt.DWORD, ctypes.POINTER(ctypes.c_size_t)]
kernel32.InitializeProcThreadAttributeList.restype = wt.BOOL
kernel32.UpdateProcThreadAttribute.argtypes = [
    ctypes.c_void_p, wt.DWORD, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t,
    ctypes.c_void_p, ctypes.c_void_p]
kernel32.UpdateProcThreadAttribute.restype = wt.BOOL
kernel32.DeleteProcThreadAttributeList.argtypes = [ctypes.c_void_p]
kernel32.DeleteProcThreadAttributeList.restype = None
kernel32.CreateProcessW.argtypes = [
    wt.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, wt.BOOL, wt.DWORD,
    ctypes.c_void_p, wt.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(PROCESS_INFORMATION)]
kernel32.CreateProcessW.restype = wt.BOOL
kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wt.LPCWSTR]
kernel32.CreateJobObjectW.restype = wt.HANDLE
kernel32.SetInformationJobObject.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD]
kernel32.SetInformationJobObject.restype = wt.BOOL
kernel32.AssignProcessToJobObject.argtypes = [wt.HANDLE, wt.HANDLE]
kernel32.AssignProcessToJobObject.restype = wt.BOOL
kernel32.ResumeThread.argtypes = [wt.HANDLE]
kernel32.ResumeThread.restype = wt.DWORD
kernel32.TerminateProcess.argtypes = [wt.HANDLE, wt.UINT]
kernel32.TerminateProcess.restype = wt.BOOL
kernel32.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
kernel32.WaitForSingleObject.restype = wt.DWORD
kernel32.GetExitCodeProcess.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD)]
kernel32.GetExitCodeProcess.restype = wt.BOOL


def _sid_to_string(psid) -> str:
    out = ctypes.c_void_p()
    _check(advapi32.ConvertSidToStringSidW(psid, ctypes.byref(out)), "ConvertSidToStringSidW")
    try:
        return ctypes.wstring_at(out.value)
    finally:
        kernel32.LocalFree(out)


def current_user_sid() -> str:
    token = wt.HANDLE()
    _check(advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), TOKEN_QUERY,
                                     ctypes.byref(token)), "OpenProcessToken")
    try:
        size = wt.DWORD(0)
        advapi32.GetTokenInformation(token, TOKEN_USER_CLASS, None, 0, ctypes.byref(size))
        buf = ctypes.create_string_buffer(size.value)
        _check(advapi32.GetTokenInformation(token, TOKEN_USER_CLASS, buf, size,
                                            ctypes.byref(size)), "GetTokenInformation")
        psid = ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0]
        return _sid_to_string(psid)
    finally:
        kernel32.CloseHandle(token)


# ---------------------------------------------------------------- ACL (icacls)

def _icacls(*args: str) -> None:
    # CREATE_NO_WINDOW: desde la interfaz (pythonw, sin consola) cada llamada
    # abriría una ventana de consola visible.
    res = subprocess.run(["icacls", *args], capture_output=True, text=True,
                         encoding="mbcs", errors="replace", timeout=120,
                         stdin=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW)
    if res.returncode != 0:
        raise WinSecError(res.returncode, f"icacls falló: {res.stdout.strip()} {res.stderr.strip()}")


def restrict_to_owner(path: Path) -> None:
    """Deja el objeto accesible solo para el usuario actual y SYSTEM.

    Elimina la herencia (y con ella 'Usuarios', 'Usuarios autentificados', etc.).
    Limitación: un administrador puede tomar posesión y saltarse esta ACL.
    """
    user = current_user_sid()
    inherit = "(OI)(CI)" if path.is_dir() else ""
    _icacls(str(path), "/inheritance:r", "/grant:r",
            f"*{user}:{inherit}F", f"*{SYSTEM_SID}:{inherit}F")


def reset_acl_tree(path: Path) -> None:
    """Sustituye las ACL de todo el árbol por las heredadas de su carpeta padre."""
    _icacls(str(path), "/reset", "/T", "/Q")


def grant_read(path: Path, sid: str, recursive: bool = True) -> None:
    """Concede lectura/ejecución a un SID (p. ej. el de un AppContainer).

    recursive=False en un directorio concede solo listar ESE directorio, sin
    acceso a su contenido.
    """
    inherit = "(OI)(CI)" if (recursive and path.is_dir()) else ""
    _icacls(str(path), "/grant", f"*{sid}:{inherit}(RX)")


def revoke(path: Path, sid: str) -> None:
    _icacls(str(path), "/remove:g", f"*{sid}")


# ---------------------------------------------------------- Virtualización

def appdata_redirection(folder: Path) -> Path | None:
    """Detecta si las escrituras en `folder` (dentro de %LOCALAPPDATA%) se
    están redirigiendo a la caché privada de una aplicación empaquetada (MSIX).

    Ocurre, por ejemplo, al ejecutar Automato desde la terminal integrada de
    una app empaquetada: los archivos acaban en
    %LOCALAPPDATA%\\Packages\\<app>\\LocalCache\\Local\\..., solo los ve esa app
    y las ACL aplicadas no son las previstas. La comprobación es empírica
    (GetCurrentPackageFullName no lo detecta en procesos hijos sin identidad):
    se escribe un marcador y se busca en las cachés de paquetes.

    Devuelve la ruta redirigida si la hay, o None.
    """
    import secrets as _secrets
    local = Path(os.environ["LOCALAPPDATA"])
    try:
        relative = folder.resolve().relative_to(local.resolve())
    except ValueError:
        return None
    folder.mkdir(parents=True, exist_ok=True)
    marker = folder / f".redirect-check-{_secrets.token_hex(8)}"
    marker.write_bytes(b"")
    try:
        packages = local / "Packages"
        if packages.is_dir():
            for pkg in packages.iterdir():
                candidate = pkg / "LocalCache" / "Local" / relative / marker.name
                if candidate.exists():
                    return candidate.parent
        return None
    finally:
        marker.unlink(missing_ok=True)


# ---------------------------------------------------------------- AppContainer

@dataclass
class AppContainer:
    name: str
    sid: str


def ensure_appcontainer(name: str) -> AppContainer:
    """Crea (o reutiliza) un perfil AppContainer SIN capabilities."""
    psid = PSID()
    hr = userenv.CreateAppContainerProfile(
        name, name, "Automato: proceso aislado sin acceso a red ni a archivos del usuario",
        None, 0, ctypes.byref(psid))
    if hr == HRESULT_ALREADY_EXISTS:
        hr = userenv.DeriveAppContainerSidFromAppContainerName(name, ctypes.byref(psid))
    if hr != 0:
        raise WinSecError(hr, f"No se pudo crear/obtener el AppContainer (HRESULT {hr & 0xFFFFFFFF:#x})")
    try:
        return AppContainer(name=name, sid=_sid_to_string(psid))
    finally:
        advapi32.FreeSid(psid)


def delete_appcontainer(name: str) -> None:
    userenv.DeleteAppContainerProfile(name)


# ---------------------------------------------------------------- Job objects

class Job:
    """Job Object con KILL_ON_JOB_CLOSE: si se cierra su handle (o muere el
    proceso que lo posee), todos los procesos del job terminan."""

    def __init__(self, *, active_process_limit: int | None = None,
                 process_memory_limit: int | None = None,
                 ui_restrictions: bool = False):
        self.handle = kernel32.CreateJobObjectW(None, None)
        _check(self.handle, "CreateJobObjectW")
        info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        flags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION
        if active_process_limit is not None:
            flags |= JOB_OBJECT_LIMIT_ACTIVE_PROCESS
            info.BasicLimitInformation.ActiveProcessLimit = active_process_limit
        if process_memory_limit is not None:
            flags |= JOB_OBJECT_LIMIT_PROCESS_MEMORY
            info.ProcessMemoryLimit = process_memory_limit
        info.BasicLimitInformation.LimitFlags = flags
        _check(kernel32.SetInformationJobObject(
            self.handle, JobObjectExtendedLimitInformation, ctypes.byref(info),
            ctypes.sizeof(info)), "SetInformationJobObject(limits)")
        if ui_restrictions:
            ui = JOBOBJECT_BASIC_UI_RESTRICTIONS(JOB_OBJECT_UILIMIT_ALL)
            _check(kernel32.SetInformationJobObject(
                self.handle, JobObjectBasicUIRestrictions, ctypes.byref(ui),
                ctypes.sizeof(ui)), "SetInformationJobObject(UI)")

    def assign(self, process_handle) -> None:
        _check(kernel32.AssignProcessToJobObject(self.handle, wt.HANDLE(int(process_handle))),
               "AssignProcessToJobObject")

    def close(self) -> None:
        if self.handle:
            kernel32.CloseHandle(self.handle)
            self.handle = None


# ---------------------------------------------------------------- Procesos

@dataclass
class SandboxedProcess:
    pid: int
    handle: int
    job: Job

    def wait(self, timeout: float | None = None) -> int | None:
        ms = INFINITE if timeout is None else int(timeout * 1000)
        if kernel32.WaitForSingleObject(self.handle, ms) == WAIT_TIMEOUT:
            return None
        code = wt.DWORD()
        kernel32.GetExitCodeProcess(self.handle, ctypes.byref(code))
        return code.value

    def is_alive(self) -> bool:
        return kernel32.WaitForSingleObject(self.handle, 0) == WAIT_TIMEOUT

    def terminate(self) -> None:
        if self.handle and self.is_alive():
            kernel32.TerminateProcess(self.handle, 1)
            kernel32.WaitForSingleObject(self.handle, 5000)

    def close(self) -> None:
        self.terminate()
        if self.handle:
            kernel32.CloseHandle(self.handle)
            self.handle = 0
        self.job.close()


def _env_block(env: dict[str, str]):
    text = "".join(f"{k}={v}\0" for k, v in sorted(env.items())) + "\0"
    return ctypes.create_unicode_buffer(text, len(text))


def make_inheritable(handle: int) -> int:
    os.set_handle_inheritable(handle, True)
    return handle


def launch_in_appcontainer(container: AppContainer, executable: Path, args: list[str], *,
                           stdin: int, stdout: int, stderr: int, env: dict[str, str],
                           cwd: Path, memory_limit: int = 512 * 1024 * 1024) -> SandboxedProcess:
    """Lanza un proceso dentro del AppContainer, suspendido, lo mete en un Job
    restrictivo y lo reanuda.

    stdin/stdout/stderr son handles de Windows ya heredables. Son los ÚNICOS
    handles que el hijo hereda.
    """
    psid = PSID()
    hr = userenv.DeriveAppContainerSidFromAppContainerName(container.name, ctypes.byref(psid))
    if hr != 0:
        raise WinSecError(hr, "DeriveAppContainerSidFromAppContainerName falló")
    attr_buf = None
    pi = PROCESS_INFORMATION()
    try:
        size = ctypes.c_size_t(0)
        kernel32.InitializeProcThreadAttributeList(None, 2, 0, ctypes.byref(size))
        attr_buf = ctypes.create_string_buffer(size.value)
        _check(kernel32.InitializeProcThreadAttributeList(attr_buf, 2, 0, ctypes.byref(size)),
               "InitializeProcThreadAttributeList")

        caps = SECURITY_CAPABILITIES(psid, None, 0, 0)  # 0 capabilities: sin red
        _check(kernel32.UpdateProcThreadAttribute(
            attr_buf, 0, PROC_THREAD_ATTRIBUTE_SECURITY_CAPABILITIES, ctypes.byref(caps),
            ctypes.sizeof(caps), None, None), "UpdateProcThreadAttribute(caps)")

        unique = list(dict.fromkeys([stdin, stdout, stderr]))
        handles = (wt.HANDLE * len(unique))(*unique)
        _check(kernel32.UpdateProcThreadAttribute(
            attr_buf, 0, PROC_THREAD_ATTRIBUTE_HANDLE_LIST, handles,
            ctypes.sizeof(handles), None, None), "UpdateProcThreadAttribute(handles)")

        si = STARTUPINFOEXW()
        si.StartupInfo.cb = ctypes.sizeof(STARTUPINFOEXW)
        si.StartupInfo.dwFlags = STARTF_USESTDHANDLES
        si.StartupInfo.hStdInput = stdin
        si.StartupInfo.hStdOutput = stdout
        si.StartupInfo.hStdError = stderr
        si.lpAttributeList = ctypes.cast(attr_buf, ctypes.c_void_p)

        cmdline = ctypes.create_unicode_buffer(subprocess.list2cmdline([str(executable), *args]))
        envb = _env_block(env)
        flags = (EXTENDED_STARTUPINFO_PRESENT | CREATE_SUSPENDED | CREATE_NO_WINDOW
                 | CREATE_UNICODE_ENVIRONMENT)
        _check(kernel32.CreateProcessW(
            str(executable), cmdline, None, None, True, flags, envb, str(cwd),
            ctypes.byref(si), ctypes.byref(pi)), "CreateProcessW(AppContainer)")
    finally:
        if attr_buf is not None:
            kernel32.DeleteProcThreadAttributeList(attr_buf)
        advapi32.FreeSid(psid)

    try:
        # Un solo proceso activo => el Worker no puede lanzar procesos hijos.
        job = Job(active_process_limit=1, process_memory_limit=memory_limit, ui_restrictions=True)
        job.assign(pi.hProcess)
    except Exception:
        kernel32.TerminateProcess(pi.hProcess, 1)
        kernel32.CloseHandle(pi.hThread)
        kernel32.CloseHandle(pi.hProcess)
        raise
    if kernel32.ResumeThread(pi.hThread) == 0xFFFFFFFF:
        kernel32.TerminateProcess(pi.hProcess, 1)
        raise WinSecError(ctypes.get_last_error(), "ResumeThread falló")
    kernel32.CloseHandle(pi.hThread)
    return SandboxedProcess(pid=pi.dwProcessId, handle=pi.hProcess, job=job)


# Las variables de entorno de Windows no distinguen mayúsculas: cada nombre
# debe aparecer una sola vez (los duplicados hacen fallar CreateProcessW).
SAFE_ENV_KEYS = ("SystemRoot", "SystemDrive", "windir", "COMPUTERNAME",
                 "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "PATHEXT", "TEMP",
                 "TMP", "USERNAME", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "PATH",
                 "HOMEDRIVE", "HOMEPATH")


def sanitized_env(extra: dict[str, str] | None = None, minimal: bool = False) -> dict[str, str]:
    """Entorno por lista blanca: las variables del usuario (que pueden contener
    API keys, p. ej. OPENAI_API_KEY) NO pasan a los procesos hijos."""
    # LOCALAPPDATA es obligatoria para lanzar un AppContainer (sin ella
    # CreateProcessW falla con el error 203); Windows la redirige a la carpeta
    # privada del contenedor (...\Packages\<nombre>\AC).
    keys = ("SystemRoot", "windir", "LOCALAPPDATA") if minimal else SAFE_ENV_KEYS
    env = {k: os.environ[k] for k in keys if k in os.environ}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONUTF8"] = "1"
    if extra:
        env.update(extra)
    return env
