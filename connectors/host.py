"""Proceso anfitrión de conectores.

Es el ÚNICO proceso que tendrá acceso a Gmail (Fase 4). Recibe del Security
Bridge órdenes "execute" y, antes de actuar, vuelve a comprobarlo TODO por su
cuenta (defensa en profundidad; no confía en que el Bridge lo haya hecho):

1. Firma de aprobación humana (HMAC con una clave que solo comparten el
   Supervisor y este proceso; el Bridge y la IA no la conocen).
2. Caducidad de la aprobación.
3. Validación completa del contenido contra la lista de operaciones y la
   política del usuario, y que el contenido sea exactamente el canónico.
4. Que el hash del contenido coincide con el aprobado.
5. Que la aprobación no se ha usado antes (persistente).

Si algo falla, no se ejecuta nada y se responde con un código de error.

La clave de aprobación llega por stdin desde el Supervisor en el arranque (la
primera trama) y nunca se escribe en disco ni en registros.

Fase 4: stdin/stdout quedan como CANAL DE CONTROL con el Supervisor, solo para
la cuenta de Gmail (conectar, cancelar, desconectar y estado). El Bridge y la
IA no tienen acceso a este canal. Lo que llega por él no puede ejecutar
ninguna operación: ejecutar sigue exigiendo una aprobación firmada.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import argparse  # noqa: E402
import msvcrt  # noqa: E402
import os  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402

from common.ipc import Channel, ChannelClosed, ProtocolError  # noqa: E402
from connectors.base import Backend  # noqa: E402
from connectors.send_limits import SendLog, batch_send_rule, send_rule  # noqa: E402
from core import approvals, paths, permissions  # noqa: E402
from core import validation as v  # noqa: E402
from core.audit_log import KEY_NAME, AuditLog  # noqa: E402
from core.redaction import REGISTRY  # noqa: E402

MAX_MSG = 128 * 1024
MAX_APPROVAL_WINDOW = 1800 + 60

EXECUTE = v.Obj(required={
    "proposal_id": v.Str(min_len=32, max_len=32, pattern=approvals.ID_PATTERN),
    "operation": v.Str(min_len=1, max_len=64),
    "args": v.AnyObj(max_keys=10),
    "sha256": v.Str(min_len=64, max_len=64, pattern=approvals.SHA_PATTERN),
    "expires": v.Int(0, 2**40),
    "token": v.Str(min_len=64, max_len=64, pattern=approvals.TOKEN_PATTERN),
}, optional={"auto": v.Bool()})
INIT = v.Obj(required={"approval_key": v.Str(min_len=64, max_len=64,
                                              pattern=approvals.TOKEN_PATTERN)},
             # Fase 6 (E2): solo si el usuario activó "reanudar lotes sin aprobar".
             optional={"batch_key": v.Str(min_len=64, max_len=64,
                                          pattern=approvals.TOKEN_PATTERN)})


CONTROL_IN = frozenset({"init", "gmail_connect", "gmail_cancel", "gmail_disconnect",
                        "gmail_status", "batch_register", "batch_send", "batch_cancel"})
# Fase 6: la lista de un lote de 5 000 filas ocupa unos 700 KB.
MAX_CONTROL_IN = 1024 * 1024
MAX_BATCH_ROWS = 5000
_BATCH_ID = v.Str(min_len=32, max_len=32, pattern=approvals.ID_PATTERN)
BATCH_ROW = v.Obj(required={
    "row": v.Int(0, 100000),
    "sha256": v.Str(min_len=64, max_len=64, pattern=approvals.SHA_PATTERN),
    "not_before": v.Int(0, 2**40),
    "reviewed": v.Bool(),
})
BATCH_REGISTER = v.Obj(required={
    "batch_id": _BATCH_ID,
    "expires": v.Int(0, 2**40),
    "token": v.Str(min_len=64, max_len=64, pattern=approvals.TOKEN_PATTERN),
    "rows": v.Array(item=BATCH_ROW, max_items=MAX_BATCH_ROWS),
})
BATCH_SEND = v.Obj(required={
    "batch_id": _BATCH_ID,
    "row": v.Int(0, 100000),
    "operation": v.Str(min_len=1, max_len=64),
    "args": v.AnyObj(max_keys=10),
})
BATCH_CANCEL = v.Obj(required={"batch_id": _BATCH_ID})
MAX_BATCH_WINDOW = 400 * 86400   # la firma de un lote no vale más de ~13 meses
GMAIL_CONNECT = v.Obj(required={"client_id": v.Str(min_len=20, max_len=128)},
                      optional={"client_secret": v.Str(min_len=8, max_len=256)})
EMPTY = v.Obj(required={})
CONNECT_TIMEOUT = 300.0

# Canal de control con el Supervisor (stdin/stdout). Lo crea read_init().
CONTROL: Channel | None = None
BATCH_KEY: bytes | None = None


def read_init() -> bytes:
    """Lee la clave de aprobación (primera trama) y deja abierto el canal de control."""
    global CONTROL
    r = os.dup(0)
    w = os.dup(1)
    # Nada más puede escribir en el stdout real: cualquier print iría al vacío.
    devnull = os.open(os.devnull, os.O_RDWR)
    os.dup2(devnull, 1)
    os.close(devnull)
    sys.stdout = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
    ch = Channel(r, w, max_in=MAX_CONTROL_IN, max_out=4096, allowed_in=CONTROL_IN)
    t, body = ch.recv()
    if t != "init":
        raise ProtocolError("init_expected")
    v.check(INIT, body)
    key = bytes.fromhex(body["approval_key"])
    REGISTRY.register(key)
    global BATCH_KEY
    if "batch_key" in body:
        BATCH_KEY = bytes.fromhex(body["batch_key"])
        REGISTRY.register(BATCH_KEY)
    CONTROL = ch
    return key


class ConnectorHost:
    def __init__(self, args, backend: Backend, approval_key: bytes, account=None,
                 control: Channel | None = None, batch_key: bytes | None = None):
        self.data = paths.DataPaths(Path(args.data_root))
        self.audit = AuditLog.open(self.data.audit_dir / "connector.jsonl", "connector",
                                   args.audit_key)
        if self.audit.damaged:
            self.audit.write("audit_chain_broken", reason=self.audit.damaged)
        self.backend = backend
        self.key = approval_key
        self.used = approvals.UsedApprovals(self.data.connector_dir / "used_approvals.json")
        self.send_log = SendLog(self.data.connector_dir / "send_log.json")
        # Paso 8: borradores de lotes, si el usuario quiere que cuenten para el
        # límite diario de la operación (por defecto, no).
        self.batch_draft_log = SendLog(self.data.connector_dir / "batch_drafts_log.json")
        r = msvcrt.open_osfhandle(args.bridge_read, os.O_RDONLY | os.O_BINARY)
        w = msvcrt.open_osfhandle(args.bridge_write, os.O_WRONLY | os.O_BINARY)
        self.channel = Channel(r, w, max_in=MAX_MSG, max_out=MAX_MSG,
                               allowed_in=frozenset({"execute"}))
        self.account = account
        self.control = control if control is not None else CONTROL
        self._connecting: threading.Thread | None = None
        # Fase 6: lotes aprobados (solo en memoria: al reiniciar, se vuelven a
        # registrar con una firma nueva) y un cerrojo para no ejecutar dos
        # operaciones a la vez (canal del Bridge y canal de control).
        self.batches: dict[str, dict] = {}
        # E2: clave persistente de los lotes (None si el usuario no lo activó).
        self.batch_key = batch_key if batch_key is not None else BATCH_KEY
        self._exec_lock = threading.Lock()

    # ------------------------------------------------------------ control (Supervisor)
    def _gmail_state(self, state: dict) -> None:
        self.control.send("gmail_state", state)

    def handle_control(self, msg_type: str, body: dict) -> None:
        if msg_type == "init":
            raise ProtocolError("init_repeated")
        if msg_type.startswith("batch_"):
            self.handle_batch(msg_type, body)
            return
        if self.account is None:
            self._gmail_state({"state": "unavailable", "account": None})
            return
        try:
            v.check(GMAIL_CONNECT if msg_type == "gmail_connect" else EMPTY, body)
        except v.ValidationError as e:
            self._gmail_state({**self.account.status(), "code": f"bad_message_{e.code}"[:64]})
            return
        if msg_type == "gmail_status":
            self._gmail_state(self.account.status())
        elif msg_type == "gmail_cancel":
            self.account.cancel_connect()
        elif msg_type == "gmail_disconnect":
            self._gmail_state(self.account.disconnect())
        elif msg_type == "gmail_connect":
            if self._connecting and self._connecting.is_alive():
                self._gmail_state({**self.account.status(), "code": "busy"})
                return
            from connectors.gmail.oauth import OAuthError
            try:
                url, ctx = self.account.begin_connect(body["client_id"],
                                                      body.get("client_secret"))
            except OAuthError as e:
                self._gmail_state({**self.account.status(), "code": e.code})
                return
            self.control.send("gmail_auth_url", {"url": url})

            def finish():
                self._gmail_state(self.account.finish_connect(ctx, CONNECT_TIMEOUT))
            self._connecting = threading.Thread(target=finish, daemon=True)
            self._connecting.start()

    # ------------------------------------------------------------ lotes (Fase 6)
    @staticmethod
    def _ids(body: dict) -> tuple[str, int]:
        bid = body.get("batch_id")
        ok = isinstance(bid, str) and approvals.ID_PATTERN.fullmatch(bid)
        row = body.get("row")
        return (bid if ok else "0" * 32), (row if type(row) is int else 0)

    def handle_batch(self, msg_type: str, body: dict) -> None:
        bid, row = self._ids(body)
        if msg_type == "batch_register":
            code = self.register_batch(body)
            rows = len(self.batches[bid]["rows"]) if code == "ok" else 0
            self.audit.write("batch_registered" if code == "ok" else "batch_refused",
                             batch_id=bid, code=code, rows=rows)
            self.control.send("batch_registered", {"batch_id": bid, "ok": code == "ok",
                                                   "code": code})
        elif msg_type == "batch_cancel":
            if self.batches.pop(bid, None) is not None:
                self.audit.write("batch_cancelled", batch_id=bid)
        elif msg_type == "batch_send":
            code, args, sha = self.check_batch_send(body)
            ok = False
            if code == "ok":
                try:
                    ok, code = self.backend.execute(body["operation"], args)
                except Exception as e:  # el backend nunca debe tumbar el proceso
                    ok, code = False, "backend_error"
                    self.audit.write("backend_error", batch_id=bid, error=type(e).__name__)
                finally:
                    self._exec_lock.release()
                self.audit.write("batch_row_finished", batch_id=bid, row=row,
                                 operation=body["operation"], ok=ok, code=code, sha256=sha)
            else:
                self.audit.write("batch_row_refused", batch_id=bid, row=row, code=code)
            self.control.send("batch_result", {"batch_id": bid, "row": row, "ok": ok,
                                               "code": code.replace("-", "_").replace(":", "_")[:64]})

    def register_batch(self, body: dict) -> str:
        try:
            v.check(BATCH_REGISTER, body)
        except v.ValidationError as e:
            return f"bad_message_{e.code}"[:64]
        rows = body["rows"]
        if not rows:
            return "empty_batch"
        if len({r["row"] for r in rows}) != len(rows):
            return "duplicate_rows"
        mhash = approvals.manifest_hash(rows)
        keys = [self.key] + ([self.batch_key] if self.batch_key else [])
        if not any(approvals.verify_batch(k, body["batch_id"], mhash, body["expires"],
                                          body["token"]) for k in keys):
            return "bad_approval"
        now = time.time()
        if body["expires"] < now:
            return "approval_expired"
        if body["expires"] > now + MAX_BATCH_WINDOW:
            return "approval_window_invalid"
        self.batches[body["batch_id"]] = {
            "expires": body["expires"],
            "rows": {r["row"]: {"sha256": r["sha256"], "not_before": r["not_before"],
                                "reviewed": r["reviewed"]} for r in rows}}
        return "ok"

    def check_batch_send(self, body: dict) -> tuple[str, dict, str]:
        """Como check(), para una fila de un lote. Devuelve (código, args, sha256).
        Si el código es "ok", deja TOMADO el cerrojo de ejecución."""
        try:
            v.check(BATCH_SEND, body)
        except v.ValidationError as e:
            return f"bad_message_{e.code}", {}, ""
        batch = self.batches.get(body["batch_id"])
        if batch is None:
            return "unknown_batch", {}, ""
        now = time.time()
        if batch["expires"] < now:
            return "approval_expired", {}, ""
        row = batch["rows"].get(body["row"])
        if row is None:
            return "row_not_in_batch", {}, ""
        if now < row["not_before"]:
            return "too_early", {}, ""
        if body["operation"] not in self.backend.operations:
            return "operation_not_supported", {}, ""
        # La política se relee en cada fila: si el usuario la endureció, manda.
        try:
            policy = permissions.load_policy(self.data.policy_file)
            canonical, warnings = permissions.validate_proposal(body["operation"], body["args"],
                                                                policy)
        except v.ValidationError as e:
            return f"invalid_content_{e.code}", {}, ""
        if canonical != {"operation": body["operation"], "args": body["args"]}:
            return "not_canonical", {}, ""
        if permissions.content_hash(canonical) != row["sha256"]:
            return "hash_mismatch", {}, ""
        code = batch_send_rule(body["operation"], policy.sending, policy.batches, warnings,
                               row["reviewed"])
        if code:
            return code, {}, ""
        use_id = approvals.row_use_id(body["batch_id"], body["row"])
        self._exec_lock.acquire()
        try:
            if self.used.is_used(use_id):
                code = "replay"
            elif body["operation"] == "gmail.send":
                # Límites antes de consumir: una fila que espera al límite (E4)
                # no se gasta y puede salir más tarde.
                sending = policy.sending
                code = self.send_log.reserve(sending["max_per_hour"], sending["max_per_day"])
            elif policy.batches["drafts_use_daily_limit"]:
                limit = policy.max_per_day(body["operation"])
                code = (self.batch_draft_log.reserve(0, limit) if limit
                        else "daily_send_limit")
            if not code and not self.used.consume(use_id, batch["expires"]):
                code = "replay"
        except BaseException:
            self._exec_lock.release()
            raise
        if code:
            self._exec_lock.release()
            return code, {}, ""
        return "ok", canonical["args"], row["sha256"]

    def _read_control(self) -> None:
        while True:
            try:
                msg_type, body = self.control.recv()
                self.handle_control(msg_type, body)
            except ChannelClosed:
                return
            except ProtocolError as e:
                self.audit.write("protocol_violation", component="supervisor", code=e.code)
                return

    def check(self, body: dict) -> tuple[str, dict]:
        """Devuelve (código, args_canónicos). Código 'ok' si se puede ejecutar."""
        try:
            v.check(EXECUTE, body)
        except v.ValidationError as e:
            return f"bad_message:{e.code}", {}
        auto = body.get("auto", False)
        if not approvals.verify(self.key, body["proposal_id"], body["sha256"],
                                body["expires"], body["token"], auto):
            return "bad_approval", {}
        now = time.time()
        if body["expires"] < now:
            return "approval_expired", {}
        if body["expires"] > now + MAX_APPROVAL_WINDOW:
            return "approval_window_invalid", {}
        if body["operation"] not in self.backend.operations:
            return "operation_not_supported", {}
        # La política se relee en cada ejecución: si el usuario la endureció
        # después de aprobar, prevalece la nueva.
        try:
            policy = permissions.load_policy(self.data.policy_file)
            canonical, warnings = permissions.validate_proposal(body["operation"], body["args"],
                                                                policy)
        except v.ValidationError as e:
            return f"invalid_content:{e.code}", {}
        if canonical != {"operation": body["operation"], "args": body["args"]}:
            return "not_canonical", {}
        if permissions.content_hash(canonical) != body["sha256"]:
            return "hash_mismatch", {}
        if auto and body["operation"] != "gmail.send":
            return "auto_not_allowed", {}
        if body["operation"] == "gmail.send":
            # Paso 3b: reglas del envío con la política guardada por el usuario.
            sending = policy.sending
            code = send_rule(sending, canonical["args"].get("origin", "ai"), warnings, auto,
                             attachments=bool(canonical["args"].get("attachments")),
                             auto_attachments=policy.attachments["allow_auto_send"])
            if code:
                return code, {}
            if not self.used.consume(body["proposal_id"], body["expires"]):
                return "replay", {}
            code = self.send_log.reserve(sending["max_per_hour"], sending["max_per_day"])
            if code:
                return code, {}
            return "ok", canonical["args"]
        if not self.used.consume(body["proposal_id"], body["expires"]):
            return "replay", {}
        return "ok", canonical["args"]

    def run(self) -> int:
        self.audit.write("connector_started", pid=os.getpid(), backend=self.backend.name)
        if self.control is not None:
            threading.Thread(target=self._read_control, daemon=True).start()
        self.channel.send("hello", {"component": "connector",
                                    "operations": sorted(self.backend.operations)})
        try:
            while True:
                _, body = self.channel.recv()
                pid = body.get("proposal_id") if isinstance(body.get("proposal_id"), str) else None
                pid_ok = pid if pid and approvals.ID_PATTERN.fullmatch(pid) else "0" * 32
                code, args = self.check(body)
                if code != "ok":
                    self.audit.write("execution_refused", proposal_id=pid_ok, code=code)
                    self.channel.send("exec_result", {"proposal_id": pid_ok, "ok": False,
                                                      "code": code.replace("-", "_")[:64]})
                    continue
                try:
                    with self._exec_lock:
                        ok, result_code = self.backend.execute(body["operation"], args)
                except Exception as e:  # el backend nunca debe tumbar el proceso
                    ok, result_code = False, "backend_error"
                    self.audit.write("backend_error", proposal_id=pid_ok, error=type(e).__name__)
                self.audit.write("execution_finished", proposal_id=pid_ok,
                                 operation=body["operation"], ok=ok, code=result_code,
                                 sha256=body["sha256"], auto=body.get("auto", False))
                self.channel.send("exec_result", {"proposal_id": pid_ok, "ok": ok,
                                                  "code": result_code})
        except ChannelClosed:
            return 0
        except ProtocolError as e:
            self.audit.write("protocol_violation", component="bridge", code=e.code)
            return 2
        finally:
            self.audit.write("connector_stopped")


def parse_args(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-root", required=True)
    ap.add_argument("--bridge-read", type=int, required=True)
    ap.add_argument("--bridge-write", type=int, required=True)
    ap.add_argument("--audit-key", default=KEY_NAME)
    return ap.parse_args(argv)


def run_with(backend: Backend, account=None) -> int:
    key = read_init()
    args = parse_args()
    return ConnectorHost(args, backend, key, account=account).run()


def main() -> int:
    from common import safe_errors
    safe_errors.install()   # Fase 5: stderr sin mensajes de excepción (pueden llevar contenido)
    from connectors.compose.backend import ComposeBackend, CompositeBackend
    from connectors.gmail.account import GmailAccount
    from connectors.gmail.backend import GmailBackend
    from connectors.gmail.google_http import GoogleClient
    from core import secrets_store

    key = read_init()
    args = parse_args()
    holder: dict = {}
    def audit(event, **f):
        holder["host"].audit.write(event, **f)
    account = GmailAccount(GoogleClient(), secrets_store, audit)
    from core import attachments as att
    store = att.Store(paths.DataPaths(Path(args.data_root)).attachments_dir)
    host = ConnectorHost(args, CompositeBackend(GmailBackend(account, audit, store),
                                                ComposeBackend()),
                         key, account=account)
    holder["host"] = host
    account.load()
    return host.run()


if __name__ == "__main__":
    sys.exit(main())
