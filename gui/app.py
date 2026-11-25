"""Arranque de la interfaz gráfica: `pythonw -I main.py` sin argumentos.

* Una sola instancia a la vez (mutex con nombre de la sesión de Windows).
* Errores de arranque antes de tener Qt: cuadro de mensaje nativo de Windows.
* El Supervisor (procesos, clave de aprobación) vive en este mismo proceso;
  las operaciones lentas se hacen en hilos y vuelven a la ventana por señales.
"""
from __future__ import annotations

import ctypes
import sys
import threading
import traceback

from core import paths

MUTEX_NAME = "Local\\Automato.GUI"
ERROR_ALREADY_EXISTS = 183
MB_ICONERROR = 0x10
MB_ICONINFO = 0x40


def message_box(text: str, icon: int = MB_ICONERROR) -> None:
    ctypes.windll.user32.MessageBoxW(None, text, "Automato", icon)


def acquire_single_instance(name: str = MUTEX_NAME):
    """Devuelve el handle del mutex o None si ya hay otra interfaz abierta."""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = ctypes.c_void_p
    handle = k32.CreateMutexW(None, False, name)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        k32.CloseHandle(ctypes.c_void_p(handle))
        return None
    return handle


def _log_crash(exc_type, exc, tb) -> None:
    """Sin consola (pythonw), los errores se perderían: se guardan en logs."""
    try:
        logs = paths.production_data().logs_dir
        logs.mkdir(parents=True, exist_ok=True)
        with open(logs / "gui-errors.log", "a", encoding="utf-8") as fh:
            fh.write("".join(traceback.format_exception(exc_type, exc, tb)) + "\n")
    except OSError:
        pass


def _make_controller():
    from PySide6.QtCore import QObject, Signal

    class SystemController(QObject):
        """Arranca y consulta el Supervisor sin bloquear la ventana."""
        started = Signal(dict)
        status = Signal(dict)
        failed = Signal(str)
        task_done = Signal(str, dict)       # tipo de evento, cuerpo
        approval_done = Signal(str, dict)
        manual_done = Signal(str, dict)
        gmail_state = Signal(dict)          # respuesta del conector (Ajustes)
        gmail_refused = Signal(str)         # código: no se pudo iniciar la conexión

        def __init__(self, starter=None):
            super().__init__()
            if starter is None:
                from core.supervisor import start_production
                starter = start_production
            self._starter = starter
            self.sup = None
            self._busy = threading.Lock()
            # Cerrojo propio de Gmail: la conexión espera hasta ~310 s y no puede
            # bloquear el resto de la aplicación (_run/_busy).
            self._gmail_busy = threading.Lock()
            self._closing = False

        def _run(self, fn, wait: bool = False) -> None:
            """Ejecuta fn en un hilo. Sin `wait`, se ignora si ya hay otra
            operación en curso (p. ej., dos clics en Comprobar)."""
            if not wait and not self._busy.acquire(blocking=False):
                return
            def work():
                if wait:
                    self._busy.acquire()
                try:
                    fn()
                except Exception as exc:  # noqa: BLE001 - se muestra al usuario
                    if not self._closing:
                        self.failed.emit(str(exc) or exc.__class__.__name__)
                finally:
                    self._busy.release()
            threading.Thread(target=work, daemon=True).start()

        def _snapshot(self) -> dict:
            st = dict(self.sup.status())
            st["pending"] = len(self.sup.pending)
            return st

        def start(self) -> None:
            def go():
                sup = self._starter()
                if self._closing:
                    sup.stop()
                    return
                self.sup = sup
                self.started.emit(self._snapshot())
            self._run(go)

        def refresh(self) -> None:
            if self.sup is not None:
                self._run(lambda: self.status.emit(self._snapshot()))

        def restart(self) -> None:
            """Reinicia los procesos para que lean la configuración nueva."""
            def go():
                if self.sup is not None:
                    old, self.sup = self.sup, None
                    old.stop()
                sup = self._starter()
                if self._closing:
                    sup.stop()
                    return
                self.sup = sup
                self.started.emit(self._snapshot())
            self._run(go, wait=True)

        # ---------------------------------------------------- tareas
        def submit_task(self, text: str, wait: int, delivery: str = "gmail_draft") -> None:
            def go():
                from core.supervisor import SupervisorError
                if self.sup is None:
                    self.task_done.emit("task_refused", {"code": "worker_unavailable"})
                    return
                try:
                    mark = self.sup.mark()
                    self.sup.submit_task(text, delivery)
                    kind, body = self.sup.wait_any(
                        ("pending_added", "task_failed", "proposal_rejected", "task_refused"),
                        since=mark, timeout=wait)
                except SupervisorError:
                    kind, body = "timeout", {"code": "timeout"}
                except Exception as e:  # noqa: BLE001 - se muestra en la pantalla de tarea
                    kind, body = "error", {"code": e.__class__.__name__}
                self.task_done.emit(kind, dict(body))
            self._run(go, wait=True)

        def approve(self, proposal_id: str) -> None:
            def go():
                from core.supervisor import SupervisorError
                try:
                    mark = self.sup.mark()
                    self.sup.approve(proposal_id)
                    kind, body = self.sup.wait_any(("executed", "approval_refused"),
                                                   since=mark, timeout=60)
                except SupervisorError as e:
                    kind, body = "error", {"code": str(e) or "error"}
                except Exception as e:  # noqa: BLE001
                    kind, body = "error", {"code": e.__class__.__name__}
                body = dict(body)
                body.setdefault("proposal_id", proposal_id)
                self.approval_done.emit(kind, body)
            self._run(go, wait=True)

        def submit_manual(self, to: str, subject: str, body: str,
                          delivery: str = "gmail_draft") -> None:
            def go():
                from core.supervisor import SupervisorError
                if self.sup is None:
                    self.manual_done.emit("manual_rejected", {"code": "worker_unavailable"})
                    return
                try:
                    mark = self.sup.mark()
                    self.sup.submit_manual(to, subject, body, delivery)
                    kind, res = self.sup.wait_any(("pending_added", "manual_rejected"),
                                                  since=mark, timeout=20)
                except SupervisorError:
                    kind, res = "manual_rejected", {"code": "manual_timeout"}
                except Exception as e:  # noqa: BLE001
                    kind, res = "manual_rejected", {"code": e.__class__.__name__}
                self.manual_done.emit(kind, dict(res))
            self._run(go, wait=True)

        def reject(self, proposal_id: str) -> None:
            def go():
                if self.sup is not None:
                    self.sup.reject(proposal_id)
            self._run(go, wait=True)

        # ---------------------------------------------------- cuenta de Gmail
        def _gmail_run(self, fn, on_error) -> bool:
            """fn en un hilo con el cerrojo propio. Solo una operación a la vez."""
            if not self._gmail_busy.acquire(blocking=False):
                return False

            def work():
                try:
                    fn()
                except Exception:  # noqa: BLE001 - sin el texto del error (podría ser el secreto)
                    if not self._closing:
                        on_error()
                finally:
                    self._gmail_busy.release()
            threading.Thread(target=work, daemon=True).start()
            return True

        def gmail_status(self) -> None:
            sup = self.sup
            if sup is None:
                self.gmail_state.emit({"state": "unavailable"})
                return
            self._gmail_run(lambda: self.gmail_state.emit(dict(sup.gmail_status())),
                            lambda: self.gmail_state.emit({"state": "unavailable"}))

        def gmail_connect(self, client_id: str, secret: str) -> None:
            """Sigue connect() de connectors/gmail/cli.py. El secreto solo vive
            en los argumentos de esta llamada."""
            sup = self.sup
            if sup is None:
                self.gmail_refused.emit("internal_error")
                return

            def go():
                from core.supervisor import SupervisorError
                st = sup.gmail_status()
                if st.get("state") == "connected":
                    self.gmail_state.emit(dict(st))
                    return
                mark = sup.mark()
                try:
                    sup.gmail_connect(client_id, secret)
                except SupervisorError:
                    self.gmail_refused.emit("bad_client_id")
                    return
                try:
                    kind, body = sup.wait_any(
                        ("gmail_auth_opened", "gmail_auth_refused", "gmail_state"),
                        since=mark, timeout=30)
                    if kind == "gmail_auth_refused":
                        self.gmail_refused.emit(str(body.get("code") or "internal_error"))
                    elif kind == "gmail_state":
                        self.gmail_state.emit(dict(body))
                    else:
                        self.gmail_state.emit(dict(sup.wait_for("gmail_state", since=mark,
                                                                timeout=320)))
                except SupervisorError:
                    try:
                        sup.gmail_cancel()
                    except Exception:  # noqa: BLE001
                        pass
                    self.gmail_state.emit({"state": "disconnected", "code": "timeout"})
            if not self._gmail_run(go, lambda: self.gmail_refused.emit("internal_error")):
                self.gmail_refused.emit("busy")

        def gmail_cancel(self) -> None:
            """Directa, sin cerrojo: es lo que desbloquea una conexión en espera."""
            if self.sup is not None:
                try:
                    self.sup.gmail_cancel()
                except Exception:  # noqa: BLE001
                    pass

        def gmail_disconnect(self) -> None:
            sup = self.sup
            if sup is None:
                self.gmail_state.emit({"state": "unavailable"})
                return
            if not self._gmail_run(lambda: self.gmail_state.emit(dict(sup.gmail_disconnect())),
                                   lambda: self.gmail_state.emit({"state": "unavailable"})):
                self.gmail_refused.emit("busy")

        def pending_count(self) -> int:
            return len(self.sup.pending) if self.sup is not None else 0

        def lost(self) -> bool:
            return self.sup is not None and self.sup.bridge_lost

        def shutdown(self) -> None:
            self._closing = True
            if self.sup is not None:
                self.sup.stop()
                self.sup = None

    return SystemController


def task_info(service) -> tuple[str | None, int]:
    """Proveedor activo listo para redactar y espera máxima de una tarea."""
    from ai_gateway import providers_config as pc
    try:
        snap = service.snapshot()
    except Exception:  # noqa: BLE001 - configuración ilegible: sin IA
        return None, 0
    for v in snap["providers"]:
        if v.active and v.model and v.key_saved:
            return f"{v.name}, {v.model}", pc.task_wait_seconds(v.effective)
    return None, 0


def build(argv: list[str], starter=None, provider_service=None):
    """Crea aplicación, ventana y controlador (lo usan run() y las pruebas)."""
    from gui import qt_loader
    qt_loader.load()
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    from gui import theme
    from gui.main_window import MainWindow
    from gui.settings import Settings

    app = QApplication.instance() or QApplication(argv)
    qt_loader.lock_plugin_paths()
    if theme.LOGO.is_file():
        from PySide6.QtGui import QIcon
        app.setWindowIcon(QIcon(str(theme.LOGO)))
    app.setApplicationName("Automato")
    tokens = theme.apply(app)
    if provider_service is None:
        from gui.providers_service import ProviderService
        provider_service = ProviderService()
    settings = Settings(provider_service.data, provider_service.audit_key)

    def verify_audit():
        from core.audit_check import verify_all
        return verify_all(provider_service.data)
    win = MainWindow(tokens, provider_service, task_info=lambda: task_info(provider_service),
                     settings=settings, verify_audit=verify_audit)
    ctl = _make_controller()(starter)
    ctl.started.connect(win.show_status)
    ctl.status.connect(win.show_status)
    ctl.failed.connect(win.show_error)
    win.refresh_requested.connect(lambda: (win.show_checking(), ctl.refresh()))

    def retry() -> None:
        win.show_starting()
        ctl.restart()
        watchdog.start()
    win.retry_requested.connect(retry)
    app.styleHints().colorSchemeChanged.connect(
        lambda _s: win.apply_tokens(theme.apply(app)))
    def on_config_changed(_message: str) -> None:
        # El Gateway lee la configuración al arrancar: hay que reiniciarlo.
        n = ctl.pending_count()
        if n:
            from gui.providers_page import ask
            if not ask(win, "Reiniciar Automato",
                       f"Hay {n} propuesta(s) esperando tu decisión y se descartarán al "
                       "reiniciar. El cambio ya está guardado; se aplicará la próxima vez "
                       "que abras Automato si no reinicias ahora.", "Reiniciar ahora"):
                return
        win.show_starting()
        ctl.restart()
    if win.providers_page is not None:
        win.providers_page.changed.connect(on_config_changed)
    if win.settings_page is not None:
        win.settings_page.links_changed.connect(on_config_changed)
    if win.settings_page is not None:
        sp = win.settings_page
        sp.gmail_status_requested.connect(ctl.gmail_status)
        sp.gmail_connect_requested.connect(ctl.gmail_connect)
        sp.gmail_cancel_requested.connect(ctl.gmail_cancel)
        sp.gmail_disconnect_requested.connect(ctl.gmail_disconnect)
        ctl.gmail_state.connect(sp.on_gmail_state)
        ctl.gmail_refused.connect(sp.on_gmail_refused)
    if win.task_page is not None:
        tp = win.task_page
        tp.submit.connect(lambda text: ctl.submit_task(
            text, task_info(provider_service)[1], settings.delivery()))
        tp.approve.connect(ctl.approve)
        tp.reject.connect(ctl.reject)
        ctl.task_done.connect(tp.on_task_done)
        ctl.approval_done.connect(tp.on_approval_done)
    if win.manual_page is not None:
        mp = win.manual_page
        mp.manual_submit.connect(
            lambda to, subject, body: ctl.submit_manual(to, subject, body, settings.delivery()))
        mp.approve.connect(ctl.approve)
        mp.reject.connect(ctl.reject)
        ctl.manual_done.connect(mp.on_task_done)
        ctl.approval_done.connect(mp.on_approval_done)
    watchdog = QTimer(win)
    watchdog.setInterval(2000)
    watchdog.timeout.connect(lambda: ctl.lost() and (watchdog.stop(), win.show_lost()))
    watchdog.start()
    app.aboutToQuit.connect(ctl.shutdown)
    return app, win, ctl


def run(argv: list[str]) -> int:
    sys.excepthook = _log_crash
    mutex = acquire_single_instance()
    if mutex is None:
        message_box("Automato ya está abierto.", MB_ICONINFO)
        return 0
    # Identidad propia en la barra de tareas (si no, Windows agrupa la ventana
    # bajo el icono de Python).
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Automato.Escritorio")
    except (AttributeError, OSError):
        pass
    from gui.qt_loader import QtUnavailable
    try:
        app, win, ctl = build(argv)
    except QtUnavailable as exc:
        message_box(str(exc))
        return 1
    win.show()
    ctl.start()
    return app.exec()
