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
from common import safe_errors
from core import paths
from core.i18n import t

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
            # Fase 5: sin el mensaje de la excepción, que puede llevar contenido.
            fh.write(safe_errors.describe(exc_type, exc, tb))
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
        undo_done = Signal(str, bool)       # proposal_id, True si se canceló a tiempo
        attachment_staged = Signal(str, str, dict)   # pantalla, ruta, metadatos
        attachment_failed = Signal(str, str, str)    # pantalla, ruta, código
        # Fase 6 (paso 6b): lotes.
        batch_prepared = Signal(object)     # lote preparado (sin aprobar)
        batch_progress = Signal(int, int)   # filas redactadas por la IA, total
        batch_drafted = Signal(object)      # {"ready", "failed"}
        batch_approved = Signal(str)        # batch_id
        batch_failed = Signal(str)          # mensaje para el usuario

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
            # Envíos aprobados o programados que aún no tienen resultado (cierre).
            self._flight_lock = threading.Lock()
            self._flight: set[str] = set()
            # Lotes: cerrojo propio (la IA puede tardar minutos en redactar).
            self._batch_busy = threading.Lock()

        def _flight_add(self, pid: str) -> None:
            with self._flight_lock:
                self._flight.add(pid)

        def _flight_done(self, pid: str) -> None:
            with self._flight_lock:
                self._flight.discard(pid)

        def in_flight(self) -> list[str]:
            with self._flight_lock:
                return list(self._flight)

        def scheduled(self) -> list[str]:
            sup = self.sup
            return list(sup.scheduled_auto_sends()) if sup is not None else []

        def cancel_scheduled(self, pid: str) -> bool:
            """Cancela un envío programado (cierre de la ventana)."""
            sup = self.sup
            return bool(sup is not None and sup.cancel_auto_send(pid))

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
        def _attach_decision(self, body: dict, mark: int):
            """Para `gmail.send`: espera la decisión del Supervisor (aprobar a mano,
            envío programado o retenido) y la adjunta como `send_decision`.
            Devuelve (ok, segundos si está programado). Si la decisión no llega,
            rechaza la propuesta: así nunca se muestra "Aprobar" mientras podría
            salir sola."""
            from core.supervisor import SupervisorError
            if body.get("operation") != "gmail.send":
                return True, None
            pid = body.get("proposal_id")
            try:
                kind, d = self.sup.wait_send_decision(pid, since=mark, timeout=10)
            except SupervisorError:
                try:
                    self.sup.reject(pid)
                except Exception:  # noqa: BLE001 - se informa igualmente del fallo
                    pass
                return False, None
            body["send_decision"] = {"kind": kind, "code": d.get("code"),
                                     "seconds": d.get("seconds")}
            if kind == "auto_send_scheduled":
                self._flight_add(pid)
                return True, int(d.get("seconds") or 0)
            return True, None

        def _watch_scheduled(self, pid: str, mark: int, seconds: int) -> None:
            """Hilo propio (no el cerrojo _busy: no puede bloquear Deshacer) que
            espera el resultado de un envío programado."""
            sup = self.sup

            def work():
                from core.supervisor import SupervisorError
                try:
                    kind, body = sup.wait_result(pid, since=mark, timeout=seconds + 90)
                except SupervisorError:
                    kind, body = "error", {"code": "result_unknown"}
                except Exception as e:  # noqa: BLE001
                    kind, body = "error", {"code": e.__class__.__name__}
                out = dict(body)
                out.setdefault("proposal_id", pid)
                self._flight_done(pid)
                if not self._closing:
                    self.approval_done.emit(kind, out)
            threading.Thread(target=work, daemon=True).start()

        def undo_auto_send(self, proposal_id: str) -> None:
            """"Deshacer": en un hilo propio, sin esperar al cerrojo _busy."""
            sup = self.sup

            def work():
                try:
                    ok = bool(sup is not None and sup.cancel_auto_send(proposal_id))
                except Exception:  # noqa: BLE001 - ante la duda, se trata como "tarde"
                    ok = False
                if not self._closing:
                    self.undo_done.emit(proposal_id, ok)
            threading.Thread(target=work, daemon=True).start()

        # ---------------------------------------------------- adjuntos
        def stage_attachment(self, path: str, tag: str) -> None:
            """Comprueba y congela el archivo que eligió el usuario, en un hilo propio
            (leer hasta 25 MB no puede bloquear la ventana ni el cerrojo _busy)."""
            sup = self.sup

            def work():
                from core import attachments as att
                if sup is None:
                    self.attachment_failed.emit(tag, path, "attachment_unavailable")
                    return
                try:
                    meta = sup.stage_attachment(path)
                except att.AttachmentError as e:
                    code = e.code
                except Exception:  # noqa: BLE001 - sin el texto (podría llevar la ruta)
                    code = "attachment_failed"
                else:
                    if not self._closing:
                        self.attachment_staged.emit(tag, path, dict(meta))
                    return
                if not self._closing:
                    self.attachment_failed.emit(tag, path, code)
            threading.Thread(target=work, daemon=True).start()

        def discard_attachment(self, sha256: str) -> None:
            sup = self.sup

            def work():
                try:
                    if sup is not None:
                        sup.discard_attachment(sha256)
                except Exception:  # noqa: BLE001 - la copia caduca sola
                    pass
            threading.Thread(target=work, daemon=True).start()

        def submit_task(self, text: str, wait: int, delivery: str = "gmail_draft",
                        attachments: list | None = None) -> None:
            def go():
                from core.supervisor import SupervisorError
                if self.sup is None:
                    self.task_done.emit("task_refused", {"code": "worker_unavailable"})
                    return
                try:
                    mark = self.sup.mark()
                    self.sup.submit_task(text, delivery, *([attachments] if attachments else []))
                    kind, body = self.sup.wait_any(
                        ("pending_added", "task_failed", "proposal_rejected", "task_refused"),
                        since=mark, timeout=wait)
                    body, sched = dict(body), None
                    if kind == "pending_added":
                        ok, sched = self._attach_decision(body, mark)
                        if not ok:
                            kind, body = "task_failed", {"code": "send_decision_timeout"}
                except SupervisorError:
                    kind, body, sched = "timeout", {"code": "timeout"}, None
                except Exception as e:  # noqa: BLE001 - se muestra en la pantalla de tarea
                    kind, body, sched = "error", {"code": e.__class__.__name__}, None
                self.task_done.emit(kind, dict(body))
                if sched is not None:      # después de emitir: la página ya conoce el pid
                    self._watch_scheduled(body["proposal_id"], mark, sched)
            self._run(go, wait=True)

        def approve(self, proposal_id: str) -> None:
            def go():
                from core.supervisor import SupervisorError
                self._flight_add(proposal_id)
                try:
                    mark = self.sup.mark()
                    try:
                        self.sup.approve(proposal_id)
                    except SupervisorError as e:      # no se entregó nada
                        kind, body = "error", {"code": str(e) or "error"}
                    else:
                        try:
                            kind, body = self.sup.wait_result(proposal_id, since=mark,
                                                              timeout=60)
                        except SupervisorError:       # entregado, sin respuesta
                            kind, body = "error", {"code": "result_unknown"}
                except Exception as e:  # noqa: BLE001
                    kind, body = "error", {"code": e.__class__.__name__}
                finally:
                    self._flight_done(proposal_id)
                body = dict(body)
                body.setdefault("proposal_id", proposal_id)
                self.approval_done.emit(kind, body)
            self._run(go, wait=True)

        def submit_manual(self, to: str, subject: str, body: str,
                          delivery: str = "gmail_draft", attachments: list | None = None) -> None:
            def go():
                from core.supervisor import SupervisorError
                if self.sup is None:
                    self.manual_done.emit("manual_rejected", {"code": "worker_unavailable"})
                    return
                try:
                    mark = self.sup.mark()
                    self.sup.submit_manual(to, subject, body, delivery,
                                           *([attachments] if attachments else []))
                    kind, res = self.sup.wait_any(("pending_added", "manual_rejected"),
                                                  since=mark, timeout=20)
                    res, sched = dict(res), None
                    if kind == "pending_added":
                        ok, sched = self._attach_decision(res, mark)
                        if not ok:
                            kind, res = "manual_rejected", {"code": "send_decision_timeout"}
                except SupervisorError:
                    kind, res, sched = "manual_rejected", {"code": "manual_timeout"}, None
                except Exception as e:  # noqa: BLE001
                    kind, res, sched = "manual_rejected", {"code": e.__class__.__name__}, None
                self.manual_done.emit(kind, dict(res))
                if sched is not None:
                    self._watch_scheduled(res["proposal_id"], mark, sched)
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

        # -- lotes (Fase 6, paso 6b) --------------------------------------
        def _batch_run(self, fn) -> None:
            if not self._batch_busy.acquire(blocking=False):
                self.batch_failed.emit(t("Ya hay una operación de lotes en curso."))
                return

            def work():
                try:
                    if self.sup is None:
                        raise RuntimeError(t("Automato aún no está en marcha."))
                    fn(self.sup)
                except Exception as exc:  # noqa: BLE001 - se muestra al usuario
                    if not self._closing:
                        self.batch_failed.emit(str(exc) or exc.__class__.__name__)
                finally:
                    self._batch_busy.release()
            threading.Thread(target=work, daemon=True).start()

        def prepare_batch(self, params: dict) -> None:
            def go(sup):
                if params["mode"] == "ai":
                    prepared = sup.prepare_ai_batch(
                        params["table"], params["mapping"], params["output"],
                        context_cols=params.get("context_cols"), footer=params.get("footer", ""))
                else:
                    prepared = sup.prepare_batch(params["table"], params["mapping"],
                                                 params["subject"], params["body"],
                                                 params["output"])
                prepared["name"] = str(params.get("name") or t("Lote"))[:100]
                self.batch_prepared.emit(prepared)
            self._batch_run(go)

        def draft_batch(self, prepared: dict, rows=None) -> None:
            def go(sup):
                done = sup.draft_ai_rows(prepared, rows,
                                         progress=lambda n, t: self.batch_progress.emit(n, t))
                self.batch_drafted.emit(done)
            self._batch_run(go)

        def stop_drafting(self) -> None:
            sup = self.sup
            if sup is not None:
                sup.cancel_ai_drafting()

        def edit_batch_row(self, prepared: dict, row: int, subject: str, body: str) -> None:
            """Rápido y sin procesos: se valida en el hilo de la ventana."""
            if self.sup is None:
                raise RuntimeError(t("Automato aún no está en marcha."))
            self.sup.edit_batch_row(prepared, row, subject, body)

        def approve_batch(self, prepared: dict, include: set, reviewed: set) -> None:
            def go(sup):
                runner = sup.approve_batch(prepared, set(include), set(reviewed))
                self.batch_approved.emit(runner.batch_id)
            self._batch_run(go)

        # Seguimiento (6c): rápido y sin procesos nuevos; se llama desde la ventana.
        def batches_overview(self) -> list:
            return self.sup.batches_overview() if self.sup is not None else []

        def batch_action(self, action: str, batch_id: str) -> None:
            if self.sup is None:
                raise RuntimeError(t("Automato aún no está en marcha."))
            {"pause": self.sup.pause_batch, "resume": self.sup.resume_batch,
             "cancel": self.sup.cancel_batch, "forget": self.sup.forget_batch,
             "reapprove": self.sup.reapprove_batch}[action](batch_id)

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
            if not ask(win, t("Reiniciar Automato"),
                       t("Hay {n} propuesta(s) esperando tu decisión y se descartarán al "
                         "reiniciar. El cambio ya está guardado; se aplicará la próxima vez "
                         "que abras Automato si no reinicias ahora.", n=n),
                       t("Reiniciar ahora")):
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
            text, task_info(provider_service)[1], settings.delivery(), tp.attachments()))
        tp.attach_stage.connect(lambda path: ctl.stage_attachment(path, tp.TAG))
        tp.attach_discard.connect(ctl.discard_attachment)
        ctl.attachment_staged.connect(tp.on_attachment_staged)
        ctl.attachment_failed.connect(tp.on_attachment_failed)
        tp.approve.connect(ctl.approve)
        tp.reject.connect(ctl.reject)
        tp.undo.connect(ctl.undo_auto_send)
        ctl.task_done.connect(tp.on_task_done)
        ctl.approval_done.connect(tp.on_approval_done)
        ctl.undo_done.connect(tp.on_undo_done)
    if win.manual_page is not None:
        mp = win.manual_page
        mp.manual_submit.connect(
            lambda to, subject, body: ctl.submit_manual(
                to, subject, body, settings.delivery(), mp.attachments()))
        mp.attach_stage.connect(lambda path: ctl.stage_attachment(path, mp.TAG))
        mp.attach_discard.connect(ctl.discard_attachment)
        ctl.attachment_staged.connect(mp.on_attachment_staged)
        ctl.attachment_failed.connect(mp.on_attachment_failed)
        mp.approve.connect(ctl.approve)
        mp.reject.connect(ctl.reject)
        mp.undo.connect(ctl.undo_auto_send)
        ctl.manual_done.connect(mp.on_task_done)
        ctl.approval_done.connect(mp.on_approval_done)
        ctl.undo_done.connect(mp.on_undo_done)
    if win.batches_page is not None:
        bp = win.batches_page
        bp.gmail_status_requested.connect(ctl.gmail_status)
        ctl.gmail_state.connect(bp.on_gmail_state)
        bp.prepare_requested.connect(ctl.prepare_batch)
        bp.draft_requested.connect(ctl.draft_batch)
        bp.stop_requested.connect(ctl.stop_drafting)
        bp.approve_requested.connect(ctl.approve_batch)
        bp.edit_row = ctl.edit_batch_row
        bp.tracking.overview = ctl.batches_overview
        bp.tracking.action = ctl.batch_action
        ctl.batch_prepared.connect(bp.on_prepared)
        ctl.batch_progress.connect(bp.on_progress)
        ctl.batch_drafted.connect(bp.on_drafted)
        ctl.batch_approved.connect(bp.on_approved)
        ctl.batch_failed.connect(bp.on_failed)
    win.set_close_hooks(ctl.scheduled, ctl.cancel_scheduled, ctl.in_flight)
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
        message_box(t("Automato ya está abierto."), MB_ICONINFO)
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
    # Aviso de responsabilidad (Fase 6): antes de arrancar los procesos.
    from gui.legal import ensure_terms
    if win._settings is not None and not ensure_terms(win._settings):
        return 0
    win.show()
    ctl.start()
    return app.exec()
