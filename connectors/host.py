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

La clave de aprobación llega por stdin desde el Supervisor en el arranque (una
única trama) y nunca se escribe en disco ni en registros.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import argparse  # noqa: E402
import msvcrt  # noqa: E402
import os  # noqa: E402
import time  # noqa: E402

from common.ipc import Channel, ChannelClosed, ProtocolError  # noqa: E402
from connectors.base import Backend  # noqa: E402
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
})
INIT = v.Obj(required={"approval_key": v.Str(min_len=64, max_len=64,
                                              pattern=approvals.TOKEN_PATTERN)})


def read_init() -> bytes:
    ch = Channel(0, -1, max_in=4096, max_out=0, allowed_in=frozenset({"init"}))
    _, body = ch.recv()
    v.check(INIT, body)
    key = bytes.fromhex(body["approval_key"])
    REGISTRY.register(key)
    return key


class ConnectorHost:
    def __init__(self, args, backend: Backend, approval_key: bytes):
        self.data = paths.DataPaths(Path(args.data_root))
        self.audit = AuditLog.open(self.data.audit_dir / "connector.jsonl", "connector",
                                   args.audit_key)
        if self.audit.damaged:
            self.audit.write("audit_chain_broken", reason=self.audit.damaged)
        self.backend = backend
        self.key = approval_key
        self.used = approvals.UsedApprovals(self.data.connector_dir / "used_approvals.json")
        r = msvcrt.open_osfhandle(args.bridge_read, os.O_RDONLY | os.O_BINARY)
        w = msvcrt.open_osfhandle(args.bridge_write, os.O_WRONLY | os.O_BINARY)
        self.channel = Channel(r, w, max_in=MAX_MSG, max_out=MAX_MSG,
                               allowed_in=frozenset({"execute"}))

    def check(self, body: dict) -> tuple[str, dict]:
        """Devuelve (código, args_canónicos). Código 'ok' si se puede ejecutar."""
        try:
            v.check(EXECUTE, body)
        except v.ValidationError as e:
            return f"bad_message:{e.code}", {}
        if not approvals.verify(self.key, body["proposal_id"], body["sha256"],
                                body["expires"], body["token"]):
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
            canonical, _ = permissions.validate_proposal(body["operation"], body["args"], policy)
        except v.ValidationError as e:
            return f"invalid_content:{e.code}", {}
        if canonical != {"operation": body["operation"], "args": body["args"]}:
            return "not_canonical", {}
        if permissions.content_hash(canonical) != body["sha256"]:
            return "hash_mismatch", {}
        if not self.used.consume(body["proposal_id"], body["expires"]):
            return "replay", {}
        return "ok", canonical["args"]

    def run(self) -> int:
        self.audit.write("connector_started", pid=os.getpid(), backend=self.backend.name)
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
                    ok, result_code = self.backend.execute(body["operation"], args)
                except Exception as e:  # el backend nunca debe tumbar el proceso
                    ok, result_code = False, "backend_error"
                    self.audit.write("backend_error", proposal_id=pid_ok, error=type(e).__name__)
                self.audit.write("execution_finished", proposal_id=pid_ok,
                                 operation=body["operation"], ok=ok, code=result_code,
                                 sha256=body["sha256"])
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


def run_with(backend: Backend) -> int:
    key = read_init()
    args = parse_args()
    return ConnectorHost(args, backend, key).run()


def main() -> int:
    from connectors.compose.backend import ComposeBackend, CompositeBackend
    from connectors.gmail.backend import GmailBackend
    return run_with(CompositeBackend(GmailBackend(), ComposeBackend()))


if __name__ == "__main__":
    sys.exit(main())
