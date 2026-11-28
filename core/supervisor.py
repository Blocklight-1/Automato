"""Supervisor: arranca y vigila los procesos y representa al usuario.

Es el proceso donde vivirá la interfaz gráfica (Fase 3). Responsabilidades:
* Preparar carpetas con ACL restrictiva y el AppContainer del Worker.
* Crear los pipes anónimos Bridge<->Conector y lanzar Bridge y Conector dentro
  de un Job Object (si el Supervisor muere, mueren todos).
* Generar la clave de aprobación (solo en memoria) y entregarla al conector.
* Firmar las aprobaciones humanas. En la Fase 1 no hay interfaz: las pruebas
  llaman a approve() en nombre del usuario. En la Fase 3 la llamará la
  interfaz después de mostrar el contenido y recibir la confirmación expresa.

SEGURIDAD: el AI Worker no es hijo directo del Supervisor ni comparte ningún
canal con él ni con el conector; lo lanza el Bridge dentro del AppContainer.
"""
from __future__ import annotations

import msvcrt
import os
import secrets
import subprocess
import sys
import threading
import time
from pathlib import Path

from common.ipc import Channel, ChannelClosed, ProtocolError, canonical_dumps
from connectors.gmail import oauth
from connectors.send_limits import send_rule
from core import approvals, paths, permissions, winsec
from core import attachments as att
from core import batch as batches
from core.batch_runner import BatchRunner
from core.batch_store import BatchStore
from core.audit_log import KEY_NAME, AuditLog
from core.i18n import t
from core.redaction import REGISTRY

CREATE_NO_WINDOW = 0x08000000
CONTROL_OUT_TYPES = frozenset({
    "ready", "worker_state", "task_accepted", "task_refused", "task_failed",
    "pending_added", "proposal_rejected", "approval_refused", "executed", "rejected",
    "pending_expired", "status", "connector_state", "gateway_state", "error",
    "manual_rejected", "batch_draft_ready", "batch_draft_failed"})
# Mensajes que el conector puede enviar al Supervisor (Fase 4: cuenta de Gmail).
CONNECTOR_OUT_TYPES = frozenset({"gmail_auth_url", "gmail_state", "batch_registered",
                                 "batch_result"})
# Lo que decide el Supervisor para cada propuesta `gmail.send` (paso 4d).
MANUAL_HASH_TTL = 900   # s: más que la caducidad de una propuesta pendiente
SEND_DECISIONS = ("auto_send_scheduled", "auto_send_held", "send_needs_approval")
# Fin de una propuesta: ejecutada, aprobación rechazada, rechazada o caducada.
RESULT_TYPES = ("executed", "approval_refused", "rejected", "pending_expired")


class SupervisorError(Exception):
    pass


class Supervisor:
    def __init__(self, data: paths.DataPaths, *, ac_name: str = paths.PRODUCTION_APPCONTAINER,
                 audit_key: str = KEY_NAME, worker_script: Path | None = None,
                 connector_script: Path | None = None,
                 extra_sandbox_dirs: tuple[Path, ...] = (),
                 breaker_max: int = 3, breaker_window: float = 600.0,
                 url_opener=None):
        self.data = data
        # Abre la página de Google en el navegador (os.startfile; las pruebas lo sustituyen).
        self.url_opener = url_opener or os.startfile
        self.conn_ctl: Channel | None = None
        self._gmail_client_id: str | None = None
        # Envíos automáticos programados (modos sin aprobación): id -> temporizador.
        self._auto: dict[str, threading.Timer] = {}
        # Fase 5 (2a): huellas de los correos manuales que envió ESTE Supervisor.
        # En el modo auto_manual solo sale sin aprobación lo que está aquí: no
        # basta con que el Bridge diga origin="user".
        self._manual_hashes: dict[str, float] = {}
        self.ac_name = ac_name
        self.audit_key = audit_key
        self.worker_script = worker_script or paths.CODE_ROOT / "ai_engine" / "worker.py"
        self.connector_script = connector_script or paths.CODE_ROOT / "connectors" / "host.py"
        self.gateway_script = paths.CODE_ROOT / "ai_gateway" / "gateway.py"
        self.gateway: subprocess.Popen | None = None
        self.extra_sandbox_dirs = extra_sandbox_dirs
        self.breaker = (breaker_max, breaker_window)
        self.pending: dict[str, dict] = {}
        self.history: list[tuple[str, dict]] = []
        self._cond = threading.Condition()
        self._lock = self._cond
        self.bridge_lost = False
        self._stopping = False
        self.bridge: subprocess.Popen | None = None
        self.connector: subprocess.Popen | None = None
        self.control: Channel | None = None
        self.job: winsec.Job | None = None
        self.container: winsec.AppContainer | None = None
        self._approval_key = b""
        self._logs: list = []
        # Paso 5: copias congeladas de los adjuntos y cuándo se eligieron (las
        # que aún no van en ninguna propuesta se conservan un rato).
        self.attachments = att.Store(data.attachments_dir)
        self._staged: dict[str, float] = {}
        # Fase 6: lotes aprobados en marcha (solo con Automato abierto).
        self.batch_runners: dict[str, BatchRunner] = {}
        self.batch_store = BatchStore(data)
        self._batch_key: bytes | None = None

    # ------------------------------------------------------------ preparación
    def prepare(self) -> None:
        redirected = winsec.appdata_redirection(self.data.root)
        if redirected:
            # Fallo cerrado: con AppData virtualizada, las ACL y los registros
            # no estarían donde se espera y otras sesiones no los verían.
            raise SupervisorError(t(
                "Automato se está ejecutando dentro de una aplicación empaquetada que "
                "redirige AppData a {redirected}. Ejecútelo desde una terminal normal "
                "de Windows (PowerShell o Terminal), no desde la terminal de otra app.",
                redirected=redirected))
        for d in self.data.all_dirs():
            d.mkdir(parents=True, exist_ok=True)
        winsec.restrict_to_owner(self.data.root)
        # Paso 5: copias de adjuntos de una ejecución anterior, ya inservibles.
        self.attachments.purge()
        permissions.write_default_policy(self.data.policy_file)
        # Operaciones nuevas de esta versión (p. ej. mail.open_compose).
        self._policy_added = permissions.add_missing_operations(self.data.policy_file)
        if not paths.RUNTIME_PYTHON.exists():
            raise SupervisorError(t(
                "Falta el Python embebido en {path}. "
                "Instálelo con: python -I tools\\setup_runtime.py", path=paths.RUNTIME_DIR))
        self.container = winsec.ensure_appcontainer(self.ac_name)
        sid = self.container.sid
        # Mínimo necesario para que el Worker arranque: el runtime embebido,
        # listar la raíz del código (sin leer su contenido) y leer common/ y
        # ai_engine/. Nada más: ni core/, ni connectors/, ni datos.
        winsec.grant_read(paths.RUNTIME_DIR, sid)
        winsec.grant_read(paths.CODE_ROOT, sid, recursive=False)
        winsec.grant_read(paths.CODE_ROOT / "common", sid)
        winsec.grant_read(paths.CODE_ROOT / "ai_engine", sid)
        for d in self.extra_sandbox_dirs:
            winsec.grant_read(d, sid)

    # ------------------------------------------------------------ arranque
    def _spawn(self, script: Path, args: list[str], handles: list[int], *,
               stdout, name: str) -> subprocess.Popen:
        log = open(self.data.logs_dir / f"{name}-stderr.log", "ab")
        self._logs.append(log)
        si = subprocess.STARTUPINFO()
        si.lpAttributeList = {"handle_list": handles}
        proc = subprocess.Popen(
            [sys.executable, "-I", "-B", str(script), *args],
            stdin=subprocess.PIPE, stdout=stdout, stderr=log, close_fds=True,
            startupinfo=si, env=winsec.sanitized_env(), creationflags=CREATE_NO_WINDOW,
            cwd=str(paths.CODE_ROOT))
        self.job.assign(proc._handle)  # noqa: SLF001 - handle de proceso de Popen
        self.audit.write("process_started", component=name, pid=proc.pid)
        return proc

    def start(self, timeout: float = 30.0) -> None:
        self.prepare()
        self.audit = AuditLog.open(self.data.audit_dir / "supervisor.jsonl", "supervisor",
                                   self.audit_key)
        if self.audit.damaged:
            self.audit.write("audit_chain_broken", reason=self.audit.damaged)
        self.audit.write("supervisor_started", pid=os.getpid(), appcontainer=self.ac_name)
        for op in getattr(self, "_policy_added", []):
            self.audit.write("policy_operation_added", operation=op)
        self._approval_key = secrets.token_bytes(32)
        REGISTRY.register(self._approval_key)
        self.job = winsec.Job()

        b2c_r, b2c_w = os.pipe()  # bridge escribe, conector lee
        c2b_r, c2b_w = os.pipe()  # conector escribe, bridge lee
        b2g_r, b2g_w = os.pipe()  # bridge escribe, gateway lee
        g2b_r, g2b_w = os.pipe()  # gateway escribe, bridge lee
        fds = {"b2c_r": b2c_r, "b2c_w": b2c_w, "c2b_r": c2b_r, "c2b_w": c2b_w,
               "b2g_r": b2g_r, "b2g_w": b2g_w, "g2b_r": g2b_r, "g2b_w": g2b_w}
        h = {name: msvcrt.get_osfhandle(fd) for name, fd in fds.items()}
        for handle in h.values():
            winsec.make_inheritable(handle)
        # Diagnóstico (no secreto): valores de los handles del conector y del
        # Gateway que hereda el Bridge. Las pruebas comprueban que no aparecen
        # en el Worker.
        self.diagnostics = {"bridge_connector_handles": [h["c2b_r"], h["b2c_w"]],
                            "bridge_gateway_handles": [h["g2b_r"], h["b2g_w"]]}
        try:
            common = ["--data-root", str(self.data.root), "--audit-key", self.audit_key]
            self.gateway = self._spawn(
                self.gateway_script,
                [*common, "--bridge-read", str(h["b2g_r"]), "--bridge-write", str(h["g2b_w"])],
                [h["b2g_r"], h["g2b_w"]], stdout=subprocess.DEVNULL, name="gateway")
            self.gateway.stdin.close()
            self.connector = self._spawn(
                self.connector_script,
                [*common, "--bridge-read", str(h["b2c_r"]), "--bridge-write", str(h["c2b_w"])],
                [h["b2c_r"], h["c2b_w"]], stdout=subprocess.PIPE, name="connector")
            # stdin/stdout del conector: primero la clave de aprobación y luego
            # el canal de control de la cuenta de Gmail (solo Supervisor<->Conector).
            self.conn_ctl = Channel(os.dup(self.connector.stdout.fileno()),
                                    os.dup(self.connector.stdin.fileno()),
                                    max_in=8192, max_out=1024 * 1024,
                                    allowed_in=CONNECTOR_OUT_TYPES)
            self.connector.stdout.close()
            self.connector.stdin.close()
            init = {"approval_key": self._approval_key.hex()}
            self._batch_key = self._load_batch_key()
            if self._batch_key:
                init["batch_key"] = self._batch_key.hex()
            self.conn_ctl.send("init", init)
            threading.Thread(target=self._read_connector, daemon=True).start()

            self.bridge = self._spawn(
                paths.CODE_ROOT / "core" / "security_bridge.py",
                [*common, "--conn-read", str(h["c2b_r"]), "--conn-write", str(h["b2c_w"]),
                 "--gw-read", str(h["g2b_r"]), "--gw-write", str(h["b2g_w"]),
                 "--worker-script", str(self.worker_script), "--ac-name", self.ac_name,
                 "--breaker-max", str(self.breaker[0]),
                 "--breaker-window", str(self.breaker[1])],
                [h["c2b_r"], h["b2c_w"], h["g2b_r"], h["b2g_w"]],
                stdout=subprocess.PIPE, name="bridge")
        finally:
            for fd in fds.values():
                os.close(fd)

        self.control = Channel(os.dup(self.bridge.stdout.fileno()),
                               os.dup(self.bridge.stdin.fileno()),
                               max_in=256 * 1024, max_out=256 * 1024,
                               allowed_in=CONTROL_OUT_TYPES)
        self.bridge.stdout.close()
        self.bridge.stdin.close()
        threading.Thread(target=self._read_control, daemon=True).start()
        self.wait_for("ready", timeout=timeout)
        self.control.send("start", {})
        self.restore_batches()

    def _read_control(self) -> None:
        while True:
            try:
                msg_type, body = self.control.recv()
            except (ChannelClosed, ProtocolError) as e:
                code = getattr(e, "code", "closed")
                if not self._stopping:
                    self.audit.write("bridge_lost", code=code)
                with self._cond:
                    self.bridge_lost = True
                    self._cond.notify_all()
                return
            with self._cond:
                if msg_type == "pending_added":
                    self.pending[body["proposal_id"]] = body
                elif msg_type in ("executed", "pending_expired", "rejected"):
                    self.pending.pop(body.get("proposal_id"), None)
                self.history.append((msg_type, body))
                self._cond.notify_all()
            if msg_type in ("executed", "pending_expired", "rejected"):
                self._cleanup_attachments()
            if msg_type == "pending_added":
                self._maybe_auto_send(body)

    # ------------------------------------------------------------ envío automático
    def _maybe_auto_send(self, p: dict) -> None:
        """Modos sin aprobación (paso 3b): programa el envío tras el margen para
        deshacer. El conector vuelve a comprobar todas las reglas.

        Para cada `gmail.send` publica exactamente uno de SEND_DECISIONS."""
        if p.get("operation") != "gmail.send":
            return
        try:
            policy = permissions.load_policy(self.data.policy_file)
            sending = policy.sending
        except Exception as e:  # noqa: BLE001 - política ilegible: nada automático
            self.audit.write("auto_send_skipped", code=type(e).__name__)
            with self._cond:
                self.history.append(("auto_send_held", {"proposal_id": p.get("proposal_id"),
                                                        "code": "auto_send_skipped"}))
                self._cond.notify_all()
            return
        pid = p["proposal_id"]
        if sending["mode"] not in ("auto_manual", "auto_all"):
            # Paso 4d: la decisión se anuncia siempre, para que la interfaz no
            # tenga que adivinar el modo (y no muestre "Aprobar" si sale solo).
            with self._cond:
                self.history.append(("send_needs_approval", {"proposal_id": pid}))
                self._cond.notify_all()
            return
        code = send_rule(sending, p["args"].get("origin", "ai"), p.get("warnings", []), True,
                         attachments=bool(p["args"].get("attachments")),
                         auto_attachments=policy.attachments["allow_auto_send"])
        if not code and sending["mode"] == "auto_manual":
            sha = permissions.content_hash({"operation": p["operation"], "args": p["args"]})
            with self._cond:
                known = self._manual_hashes.pop(sha, None) is not None
            if not known:
                code = "manual_not_from_user"
        delay = sending["undo_seconds"]
        if not code and p["expires"] - time.time() < delay + 10:
            code = "approval_ttl_too_short"
        if code:
            # Queda pendiente de aprobación humana (p. ej., lleva avisos).
            self.audit.write("auto_send_held", proposal_id=pid, code=code)
            with self._cond:
                self.history.append(("auto_send_held", {"proposal_id": pid, "code": code}))
                self._cond.notify_all()
            return
        timer = threading.Timer(delay, self._auto_fire, args=(pid,))
        timer.daemon = True
        with self._cond:
            self._auto[pid] = timer
            self.history.append(("auto_send_scheduled", {"proposal_id": pid, "seconds": delay}))
            self._cond.notify_all()
        self.audit.write("auto_send_scheduled", proposal_id=pid, seconds=delay)
        timer.start()

    def _auto_fire(self, pid: str) -> None:
        with self._cond:
            timer = self._auto.pop(pid, None)
        if timer is None:
            return  # cancelado mientras tanto
        try:
            self.approve(pid, auto=True)
        except (SupervisorError, ChannelClosed, ProtocolError) as e:
            self.audit.write("auto_send_failed", proposal_id=pid, code=type(e).__name__)

    def cancel_auto_send(self, proposal_id: str) -> bool:
        """"Deshacer": cancela un envío automático programado. True si llegó a tiempo."""
        with self._cond:
            timer = self._auto.pop(proposal_id, None)
        if timer is None:
            return False
        timer.cancel()
        self.audit.write("auto_send_cancelled", proposal_id=proposal_id)
        self.reject(proposal_id)
        return True

    def _read_connector(self) -> None:
        while True:
            try:
                msg_type, body = self.conn_ctl.recv()
            except (ChannelClosed, ProtocolError) as e:
                if not self._stopping:
                    self.audit.write("connector_control_lost", code=getattr(e, "code", "closed"))
                return
            if msg_type == "gmail_auth_url":
                self._open_auth_url(body.get("url"))
                continue
            if msg_type in ("batch_registered", "batch_result"):
                runner = self.batch_runners.get(body.get("batch_id"))
                if runner is not None:
                    if msg_type == "batch_registered":
                        runner.on_registered(body)
                    else:
                        runner.on_result(body)
            with self._cond:
                self.history.append((msg_type, body))
                self._cond.notify_all()

    def _open_auth_url(self, url) -> None:
        """Comprueba la página de Google que pide abrir el conector y la abre."""
        try:
            if not self._gmail_client_id:
                raise oauth.OAuthError("no_connect_requested")
            oauth.check_auth_url(url, self._gmail_client_id)
        except oauth.OAuthError as e:
            self.audit.write("gmail_auth_url_refused", code=e.code)
            self.conn_ctl.send("gmail_cancel", {})
            with self._cond:
                self.history.append(("gmail_auth_refused", {"code": e.code}))
                self._cond.notify_all()
            return
        self.audit.write("gmail_auth_url_opened")
        try:
            self.url_opener(url)
        except OSError:
            self.audit.write("gmail_auth_url_open_failed")
        with self._cond:
            self.history.append(("gmail_auth_opened", {}))
            self._cond.notify_all()

    # ------------------------------------------------------------ API
    def mark(self) -> int:
        """Posición actual del historial de eventos (para esperar solo eventos nuevos)."""
        with self._cond:
            return len(self.history)

    def wait_for(self, msg_type: str, timeout: float = 20.0, predicate=None,
                 since: int = 0) -> dict:
        """Espera el primer evento `msg_type` (que cumpla `predicate`) desde la
        posición `since` del historial."""
        deadline = time.monotonic() + timeout
        idx = since
        with self._cond:
            while True:
                while idx < len(self.history):
                    kind, body = self.history[idx]
                    idx += 1
                    if kind == msg_type and (predicate is None or predicate(body)):
                        return body
                if self.bridge_lost:
                    raise SupervisorError(t("el Bridge se ha detenido"))
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise SupervisorError(t("tiempo agotado esperando '{msg_type}'", msg_type=msg_type))
                self._cond.wait(remaining)

    def wait_any(self, types: tuple[str, ...], since: int = 0,
                 timeout: float = 20.0, predicate=None) -> tuple[str, dict]:
        """Espera el primero de varios tipos de evento desde `since`."""
        deadline = time.monotonic() + timeout
        idx = since
        with self._cond:
            while True:
                while idx < len(self.history):
                    kind, body = self.history[idx]
                    idx += 1
                    if kind in types and (predicate is None or predicate(body)):
                        return kind, body
                if self.bridge_lost:
                    raise SupervisorError(t("el Bridge se ha detenido"))
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise SupervisorError(t("tiempo agotado esperando {types}", types=types))
                self._cond.wait(remaining)

    def _wait_pid(self, types: tuple[str, ...], proposal_id: str, since: int,
                  timeout: float) -> tuple[str, dict]:
        deadline = time.monotonic() + timeout
        idx = since
        with self._cond:
            while True:
                while idx < len(self.history):
                    kind, body = self.history[idx]
                    idx += 1
                    if kind in types and body.get("proposal_id") == proposal_id:
                        return kind, body
                if self.bridge_lost:
                    raise SupervisorError(t("el Bridge se ha detenido"))
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise SupervisorError(t("tiempo agotado esperando {types}", types=types))
                self._cond.wait(remaining)

    def wait_result(self, proposal_id: str, since: int = 0,
                    timeout: float = 60.0) -> tuple[str, dict]:
        """Primer evento de RESULT_TYPES de esa propuesta desde `since`."""
        return self._wait_pid(RESULT_TYPES, proposal_id, since, timeout)

    def scheduled_auto_sends(self) -> list[str]:
        """Propuestas con un envío automático programado (aún se pueden deshacer)."""
        with self._cond:
            return list(self._auto)

    def wait_send_decision(self, proposal_id: str, since: int = 0,
                           timeout: float = 10.0) -> tuple[str, dict]:
        """Decisión del envío automático para una propuesta `gmail.send`: uno de
        SEND_DECISIONS. Sin respuesta a tiempo, SupervisorError: la interfaz
        rechaza entonces la propuesta (reject() también cancela un temporizador)."""
        return self._wait_pid(SEND_DECISIONS, proposal_id, since, timeout)

    # -- adjuntos (paso 5) ----------------------------------------------
    STAGED_KEEP_SECONDS = 3600

    def stage_attachment(self, source: Path) -> dict:
        """El USUARIO eligió un archivo: se comprueba y se congela una copia.
        Devuelve los metadatos (nombre, tamaño, tipo, huella) que viajan en la
        propuesta. Lanza att.AttachmentError con un código si no se admite."""
        policy = permissions.load_policy(self.data.policy_file).attachments
        if not policy["enabled"]:
            raise att.AttachmentError("attachments_disabled")
        meta = self.attachments.stage(Path(source), allow_zip=policy["allow_zip"])
        with self._cond:
            self._staged[meta["sha256"]] = time.monotonic()
        self.audit.write("attachment_staged", sha256=meta["sha256"], size=meta["size"],
                         type=meta["type"])
        return meta

    def discard_attachment(self, sha256: str) -> None:
        """El usuario quitó un adjunto antes de enviarlo."""
        with self._cond:
            self._staged.pop(sha256, None)
        self._cleanup_attachments()

    def _cleanup_attachments(self) -> None:
        """Borra las copias que ya no usa ninguna propuesta pendiente."""
        now = time.monotonic()
        with self._cond:
            keep = {a["sha256"] for p in self.pending.values()
                    for a in p.get("args", {}).get("attachments", [])}
            for sha, t in list(self._staged.items()):
                if now - t > self.STAGED_KEEP_SECONDS:
                    del self._staged[sha]
            keep |= set(self._staged)
        self.attachments.purge(keep)

    def submit_task(self, text: str, delivery: str = "gmail_draft",
                    attachments: list[dict] | None = None) -> None:
        body = {"text": text, "delivery": delivery}
        if attachments:
            body["attachments"] = list(attachments)
            self._mark_used(attachments)
        self.control.send("submit_task", body)

    def submit_manual(self, to: str, subject: str, body: str,
                      delivery: str = "gmail_draft",
                      attachments: list[dict] | None = None) -> None:
        """Correo escrito por el usuario: el Bridge lo valida igual que una
        propuesta de la IA y lo deja pendiente de la misma aprobación."""
        self.audit.write("manual_submitted", chars=len(subject) + len(body),
                         attachments=len(attachments or []))
        args = {"to": to, "subject": subject, "body": body}
        if attachments:
            args["attachments"] = list(attachments)
            self._mark_used(attachments)
        self._remember_manual(args)
        self.control.send("submit_manual", {"operation": "gmail.create_draft",
                                            "args": args, "delivery": delivery})

    def _remember_manual(self, args: dict) -> None:
        """Guarda la huella del envío que saldría de este correo manual (las
        mismas validaciones que hace el Bridge). Si no valida, no se guarda: el
        Bridge lo rechazará igualmente."""
        try:
            policy = permissions.load_policy(self.data.policy_file)
            draft, _ = permissions.validate_proposal("gmail.create_draft",
                                                     {**args, "origin": "user"}, policy)
            sent, _ = permissions.validate_proposal("gmail.send", draft["args"], policy)
        except Exception:  # noqa: BLE001 - sin huella no hay envío automático
            return
        now = time.monotonic()
        with self._cond:
            self._manual_hashes = {h: t for h, t in self._manual_hashes.items()
                                   if now - t < MANUAL_HASH_TTL}
            self._manual_hashes[permissions.content_hash(sent)] = now

    def _mark_used(self, attachments: list[dict]) -> None:
        # Se renueva el plazo: la propuesta puede tardar en llegar (la IA redacta).
        with self._cond:
            for a in attachments:
                if isinstance(a, dict) and isinstance(a.get("sha256"), str):
                    self._staged[a["sha256"]] = time.monotonic()

    def approve(self, proposal_id: str, auto: bool = False) -> None:
        """Firma la aprobación del usuario para el contenido que se le mostró.

        auto=True solo lo usa el envío automático (_auto_fire): la firma lo
        indica y el conector comprueba que el modo del usuario lo permite.

        El hash se recalcula aquí sobre el contenido recibido (el que muestra
        la interfaz), sin fiarse del hash que envía el Bridge.
        """
        with self._lock:
            p = self.pending.get(proposal_id)
        if p is None:
            raise SupervisorError(t("propuesta desconocida"))
        sha = permissions.content_hash({"operation": p["operation"], "args": p["args"]})
        if sha != p["sha256"]:
            self.audit.write("approval_hash_mismatch", proposal_id=proposal_id)
            raise SupervisorError(t("el contenido no coincide con su hash"))
        token = approvals.sign(self._approval_key, proposal_id, sha, p["expires"], auto)
        self.audit.write("auto_approved" if auto else "user_approved", proposal_id=proposal_id,
                         sha256=sha, operation=p["operation"])
        self.control.send("approve", {"proposal_id": proposal_id, "sha256": sha,
                                      "expires": p["expires"], "token": token, "auto": auto})

    # -- lotes (Fase 6, paso 4a) ------------------------------------------
    def prepare_batch(self, table: dict, mapping: dict, subject_tpl: str, body_tpl: str,
                      output: str, attachments: list[dict] | None = None) -> dict:
        """Convierte una tabla en un lote SIN aprobar, con las mismas
        comprobaciones que hará el conector. La interfaz lo muestra entero."""
        policy = permissions.load_policy(self.data.policy_file)
        prepared = batches.prepare(table, mapping, subject_tpl, body_tpl, output, policy,
                                   attachments=attachments)
        if attachments:
            self._mark_used(attachments)
        ready = sum(1 for r in prepared["rows"] if r["status"] == "ready")
        self.audit.write("batch_prepared", batch_id=prepared["batch_id"],
                         operation=prepared["operation"], rows=len(prepared["rows"]),
                         ready=ready)
        return prepared

    BATCH_KEY_NAME = "batch-signing-key"

    def _load_batch_key(self) -> bytes | None:
        """E2: con "reanudar sin aprobar", una clave persistente (Credential
        Manager) firma también los lotes, para registrarlos de nuevo al reabrir.
        Sin esa opción, la clave se borra: las firmas guardadas dejan de valer."""
        from core import secrets_store
        try:
            on = permissions.load_policy(self.data.policy_file).batches[
                "resume_without_approval"]
        except Exception:  # noqa: BLE001 - política ilegible: lo más estricto
            on = False
        if not on:
            secrets_store.delete(self.BATCH_KEY_NAME)
            return None
        key = secrets_store.get_or_create(self.BATCH_KEY_NAME)
        REGISTRY.register(key)
        return key

    def _save_batch(self, runner: BatchRunner) -> None:
        state = runner.persist()
        finished = state["state"] in ("done", "cancelled", "refused")
        keep = permissions.load_policy(self.data.policy_file).batches["keep_days"]
        if finished and keep == 0:
            # E6: el contenido de un lote terminado se borra (borrado criptográfico);
            # en la auditoría queda el resumen sin datos personales (batch_done).
            self.batch_store.erase(runner.batch_id)
            self.audit.write("batch_erased", batch_id=runner.batch_id)
            return
        self.batch_store.save_state(runner.batch_id, state)

    def _new_runner(self, prepared: dict, rows: list[dict], settings: dict,
                    saved: dict | None = None) -> BatchRunner:
        runner = BatchRunner(prepared, rows, self.conn_ctl.send, self.audit, settings,
                             on_change=self._save_batch, saved=saved)
        self.batch_runners[prepared["batch_id"]] = runner
        return runner

    def restore_batches(self) -> None:
        """Al abrir: borra los lotes terminados caducados (E6) y carga los que
        quedaron a medias, en pausa. Con E2 activo y su firma persistente, se
        registran de nuevo solos; si no, esperan a que el usuario los apruebe."""
        settings = permissions.load_policy(self.data.policy_file).batches
        for bid in self.batch_store.purge_finished(settings["keep_days"]):
            self.audit.write("batch_erased", batch_id=bid)
        for bid in self.batch_store.ids():
            try:
                data, state = self.batch_store.load(bid)
                runner = self._new_runner(data["prepared"], data["manifest"], settings,
                                          saved=state)
            except Exception as e:  # noqa: BLE001 - un lote dañado no impide arrancar
                self.audit.write("batch_restore_failed", batch_id=bid, error=type(e).__name__)
                continue
            self.audit.write("batch_restored", batch_id=bid, state=runner.state)
            token = data.get("persistent_token")
            if runner.state == "needs_approval" and self._batch_key and isinstance(token, str):
                runner.reregister()
                self.audit.write("batch_resumed_without_approval", batch_id=bid)
                self.conn_ctl.send("batch_register", {
                    "batch_id": bid, "expires": data["expires"], "token": token,
                    "rows": data["manifest"]})

    # -- seguimiento (paso 6c) ----------------------------------------------
    def batches_overview(self) -> list[dict]:
        """Resumen de los lotes de esta sesión para la interfaz (sin contenido de
        los correos: nombre del lote, estado, recuentos y próxima hora)."""
        out = []
        for bid, runner in list(self.batch_runners.items()):
            snap = runner.snapshot()
            pending = [r["not_before"] for r in snap["rows"].values()
                       if r["status"] in ("queued", "waiting_limit")]
            out.append({"batch_id": bid, "name": runner.name, "state": snap["state"],
                        "pause_reason": snap["pause_reason"], "counts": snap["counts"],
                        "total": len(snap["rows"]), "operation": runner.operation,
                        "next_at": min(pending) if pending else None})
        return out

    def _runner(self, batch_id: str) -> BatchRunner:
        runner = self.batch_runners.get(batch_id)
        if runner is None:
            raise SupervisorError(t("lote desconocido"))
        return runner

    def pause_batch(self, batch_id: str) -> None:
        self._runner(batch_id).pause("user")

    def resume_batch(self, batch_id: str) -> None:
        self._runner(batch_id).resume()

    def cancel_batch(self, batch_id: str) -> None:
        self._runner(batch_id).cancel()

    def forget_batch(self, batch_id: str) -> None:
        """Quita de la lista un lote terminado (su contenido ya se borró o se borra
        según E6; esto solo lo oculta de la pantalla)."""
        if self._runner(batch_id).state in ("done", "cancelled", "refused"):
            self.batch_runners.pop(batch_id, None)

    def reapprove_batch(self, batch_id: str) -> BatchRunner:
        """Aprobación HUMANA de lo que quedó pendiente al cerrar (E2 por defecto).
        Se firma una lista nueva solo con esas filas; las que ya salieron no
        pueden repetirse (el conector guarda en disco las filas ejecutadas)."""
        runner = self.batch_runners.get(batch_id)
        if runner is None or runner.state != "needs_approval":
            raise SupervisorError(t("no hay un lote pendiente de aprobar"))
        margin = permissions.load_policy(self.data.policy_file).batches["start_margin_seconds"]
        first = int(time.time()) + margin
        rows = [{**m, "not_before": max(m["not_before"], first)}
                for m in runner.pending_manifest()]
        if not rows:
            raise SupervisorError(t("no quedan filas pendientes"))
        for m in rows:
            runner.rows[m["row"]]["not_before"] = m["not_before"]
        expires = batches.approval_expiry(rows)
        token = approvals.sign_batch(self._approval_key, batch_id,
                                     approvals.manifest_hash(rows), expires)
        runner.reregister()
        self.audit.write("user_reapproved_batch", batch_id=batch_id, rows=len(rows))
        self.conn_ctl.send("batch_register", {"batch_id": batch_id, "expires": expires,
                                              "token": token, "rows": rows})
        return runner

    AI_ROW_TIMEOUT = 240.0

    def prepare_ai_batch(self, table: dict, mapping: dict, output: str, *,
                         context_cols: list[int] | None = None, footer: str = "",
                         attachments: list[dict] | None = None) -> dict:
        """Lote cuyas filas redactará la IA (paso 5). Todavía sin redactar."""
        policy = permissions.load_policy(self.data.policy_file)
        prepared = batches.prepare_ai(table, mapping, output, policy,
                                      context_cols=context_cols, footer=footer,
                                      attachments=attachments)
        if attachments:
            self._mark_used(attachments)
        pending = sum(1 for r in prepared["rows"] if r["status"] == "ai_pending")
        self.audit.write("batch_prepared", batch_id=prepared["batch_id"],
                         operation=prepared["operation"], rows=len(prepared["rows"]),
                         ready=0, ai_rows=pending)
        return prepared

    def cancel_ai_drafting(self) -> None:
        self._ai_cancel.set()

    def draft_ai_rows(self, prepared: dict, rows: set[int] | None = None,
                      progress=None) -> dict:
        """Pide a la IA, de una en una, las filas pendientes (o las que fallaron, F3).
        Bloquea: la interfaz lo llama en un hilo. Devuelve {"ready", "failed"}."""
        self._ai_cancel = getattr(self, "_ai_cancel", None) or threading.Event()
        self._ai_cancel.clear()
        policy = permissions.load_policy(self.data.policy_file)
        todo = [r for r in prepared["rows"] if r["status"] in ("ai_pending", "ai_failed")
                and (rows is None or r["row"] in rows)]
        done = {"ready": 0, "failed": 0}
        for n, r in enumerate(todo):
            if self._ai_cancel.is_set():
                break
            mark = self.mark()
            body = {"batch_id": prepared["batch_id"], "row": r["row"], "to": r["to"],
                    "request": r["request"]}
            if r.get("context"):
                body["context"] = r["context"]
            self.control.send("submit_batch_row", body)
            try:
                kind, msg = self.wait_any(
                    ("batch_draft_ready", "batch_draft_failed"), since=mark,
                    timeout=self.AI_ROW_TIMEOUT,
                    predicate=lambda b, r=r: b.get("batch_id") == prepared["batch_id"]
                    and b.get("row") == r["row"])
            except SupervisorError:
                kind, msg = "batch_draft_failed", {"code": "timeout"}
            if kind == "batch_draft_ready":
                batches.apply_ai_draft(prepared, r["row"], msg.get("args"), policy)
            else:
                batches.apply_ai_failure(prepared, r["row"], msg.get("code", "ai_failed"))
            ok = r["status"] in ("ready", "review")
            done["ready" if ok else "failed"] += 1
            if progress:
                progress(n + 1, len(todo))
        self.audit.write("batch_ai_drafted", batch_id=prepared["batch_id"],
                         ready=done["ready"], failed=done["failed"])
        return done

    def edit_batch_row(self, prepared: dict, row: int, subject: str, body: str) -> None:
        """F4: corrección del usuario antes de aprobar (se valida como texto suyo)."""
        policy = permissions.load_policy(self.data.policy_file)
        batches.edit_row(prepared, row, subject, body, policy)
        self.audit.write("batch_row_edited", batch_id=prepared["batch_id"], row=row)

    def approve_batch(self, prepared: dict, include: set[int], reviewed: set[int]) -> BatchRunner:
        """Aprobación HUMANA del lote: firma la lista (fila, hash, hora mínima) y
        la registra en el conector. Las filas "para revisar" solo entran si el
        usuario las revisó una a una (reviewed)."""
        policy = permissions.load_policy(self.data.policy_file)
        settings = policy.batches
        rows = batches.manifest(prepared, include, reviewed, now=time.time(),
                                margin=settings["start_margin_seconds"])
        if not rows:
            raise SupervisorError(t("no hay filas que aprobar"))
        # Se recalculan los hashes sobre el contenido que se mostró (como en approve()).
        by_row = {r["row"]: r for r in prepared["rows"]}
        for m in rows:
            r = by_row[m["row"]]
            sha = permissions.content_hash({"operation": r["operation"], "args": r["args"]})
            if sha != m["sha256"]:
                self.audit.write("approval_hash_mismatch", batch_id=prepared["batch_id"])
                raise SupervisorError(t("el contenido del lote no coincide con su hash"))
        expires = batches.approval_expiry(rows)
        mhash = approvals.manifest_hash(rows)
        token = approvals.sign_batch(self._approval_key, prepared["batch_id"], mhash, expires)
        stored = {"prepared": prepared, "manifest": rows, "expires": expires}
        if self._batch_key:
            stored["persistent_token"] = approvals.sign_batch(
                self._batch_key, prepared["batch_id"], mhash, expires)
        self.batch_store.create(prepared["batch_id"], stored, {"state": "registering",
                                                               "rows": {}})
        runner = self._new_runner(prepared, rows, settings)
        self.audit.write("user_approved_batch", batch_id=prepared["batch_id"],
                         manifest_sha256=mhash, rows=len(rows),
                         reviewed=sum(1 for m in rows if m["reviewed"]))
        self.conn_ctl.send("batch_register", {"batch_id": prepared["batch_id"],
                                              "expires": expires, "token": token,
                                              "rows": rows})
        return runner

    def reject(self, proposal_id: str) -> None:
        with self._cond:
            timer = self._auto.pop(proposal_id, None)
        if timer is not None:
            timer.cancel()
        self.audit.write("user_rejected", proposal_id=proposal_id)
        self.control.send("reject", {"proposal_id": proposal_id})

    def status(self) -> dict:
        mark = self.mark()
        self.control.send("status", {})
        return self.wait_for("status", since=mark)

    # -- cuenta de Gmail (Fase 4) ---------------------------------------
    def gmail_connect(self, client_id: str, client_secret: str | None = None) -> None:
        """Inicia la conexión: el conector prepara la página de Google y esta
        clase la comprueba y la abre en el navegador. El resultado llega como
        evento "gmail_state"."""
        if not oauth.valid_client_id(client_id):
            raise SupervisorError(t("identificador de cliente de Google no válido"))
        if client_secret is not None and not oauth.valid_client_secret(client_secret):
            raise SupervisorError(t("secreto de cliente de Google no válido"))
        self._gmail_client_id = client_id
        self.audit.write("user_gmail_connect")
        body = {"client_id": client_id}
        if client_secret:
            REGISTRY.register(client_secret)
            body["client_secret"] = client_secret
        self.conn_ctl.send("gmail_connect", body)

    def gmail_cancel(self) -> None:
        self.conn_ctl.send("gmail_cancel", {})

    def gmail_disconnect(self) -> dict:
        self.audit.write("user_gmail_disconnect")
        mark = self.mark()
        self.conn_ctl.send("gmail_disconnect", {})
        return self.wait_for("gmail_state", since=mark, timeout=40)

    def gmail_status(self) -> dict:
        mark = self.mark()
        self.conn_ctl.send("gmail_status", {})
        return self.wait_for("gmail_state", since=mark, timeout=10)

    def reset_worker(self) -> None:
        self.audit.write("user_reset_worker")
        self.control.send("reset_worker", {})

    def stop(self) -> None:
        self._stopping = True
        with self._cond:
            timers, self._auto = list(self._auto.values()), {}
        for t in timers:  # al cerrar, nada pendiente sale solo
            t.cancel()
        for runner in list(self.batch_runners.values()):  # ni los lotes (decisión 5)
            runner.pause("closing")
        try:
            if self.control and not self.control.closed:
                self.control.send("shutdown", {})
        except (ChannelClosed, ProtocolError):
            pass
        for proc in (self.bridge, self.connector, self.gateway):
            if proc:
                try:
                    proc.wait(10)
                except subprocess.TimeoutExpired:
                    pass
        if self.job:
            self.job.close()  # KILL_ON_JOB_CLOSE: termina cualquier proceso restante
        if self.control:
            self.control.close()
        if self.conn_ctl:
            self.conn_ctl.close()
        for log in self._logs:
            log.close()
        if hasattr(self, "audit"):
            self.audit.write("supervisor_stopped")
        self._logs.clear()

    # Utilidad para la interfaz / diagnóstico
    @staticmethod
    def canonical_preview(p: dict) -> str:
        return canonical_dumps({"operation": p["operation"], "args": p["args"]}).decode()


def start_production() -> Supervisor:
    """Arranca el sistema real y espera a que todos los procesos estén listos.
    Lo usan los comandos de main.py y la interfaz gráfica."""
    sup = Supervisor(paths.production_data())
    try:
        sup.start()
        sup.wait_for("worker_state", predicate=lambda b: b.get("state") == "running")
        sup.wait_for("connector_state", timeout=10)
        sup.wait_for("gateway_state", timeout=10)
    except BaseException:
        sup.stop()
        raise
    return sup

