"""AI Gateway: único proceso de Automato que se conecta al proveedor de IA.

Lo lanza el Supervisor con la identidad del usuario. Solo habla con el
Security Bridge (pipes anónimos). Al arrancar lee providers.json y la API key
del proveedor ACTIVO desde Credential Manager; nada de lo que llega por el
canal puede cambiar proveedor, modelo, dirección ni límites.

SEGURIDAD:
* Una sola clave en memoria: la del proveedor activo. Cambiar de proveedor
  requiere reiniciar Automato (y por tanto este proceso).
* Cliente fijado al origen del proveedor, sin redirecciones ni proxies
  (ai_gateway/http_client.py).
* Límites por minuto y por día antes de cada llamada.
* Si el proveedor devuelve la propia API key dentro del texto, se borra antes
  de entregarlo.
* Los errores se devuelven como códigos estables, sin cuerpos de respuesta.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import argparse  # noqa: E402
import msvcrt  # noqa: E402
import os  # noqa: E402
import time  # noqa: E402

from ai_gateway import dialects  # noqa: E402
from ai_gateway import providers_config as pc  # noqa: E402
from ai_gateway.http_client import PinnedClient, ProviderError  # noqa: E402
from ai_gateway.rate_limit import RateLimiter  # noqa: E402
from common.ipc import Channel, ChannelClosed, ProtocolError  # noqa: E402
from core import paths, secrets_store  # noqa: E402
from core import validation as v  # noqa: E402
from core.audit_log import KEY_NAME, AuditLog  # noqa: E402

MAX_MSG = 128 * 1024
MAX_TEXT_CHARS = 12000
REQ_ID = r"[0-9a-f]{32}"

MESSAGE = v.Obj(required={"role": v.Str(min_len=4, max_len=9),
                          "content": v.Str(min_len=1, max_len=10000, multiline=True)})
COMPLETE = v.Obj(required={
    "request_id": v.Str(min_len=32, max_len=32, pattern=__import__("re").compile(REQ_ID)),
    "messages": v.Array(item=MESSAGE, max_items=10)})


class Gateway:
    def __init__(self, args):
        self.data = paths.DataPaths(Path(args.data_root))
        self.audit = AuditLog.open(self.data.audit_dir / "gateway.jsonl", "gateway", args.audit_key)
        if self.audit.damaged:
            self.audit.write("audit_chain_broken", reason=self.audit.damaged)
        r = msvcrt.open_osfhandle(args.bridge_read, os.O_RDONLY | os.O_BINARY)
        w = msvcrt.open_osfhandle(args.bridge_write, os.O_WRONLY | os.O_BINARY)
        self.channel = Channel(r, w, max_in=MAX_MSG, max_out=MAX_MSG,
                               allowed_in=frozenset({"complete"}))
        self.provider_id = ""
        self.provider: dict | None = None
        self.client: PinnedClient | None = None
        self.key: str | None = None
        self.status = "no_provider_configured"
        cfg = pc.load(self.data.config_dir)
        self.limits = cfg.limits
        self.limiter = RateLimiter(self.data.state_dir / "gateway_usage.json",
                                   self.limits["requests_per_minute"],
                                   self.limits["requests_per_day"])
        active = cfg.active()
        if active and active[1]["model"]:
            self.provider_id, self.provider = active
            # Tiempo de espera y tokens: los del modelo activo si los tiene.
            self.limits = pc.effective_limits(cfg.limits, self.provider)
            if self.provider["requires_key"]:
                raw = secrets_store.get(pc.key_name(self.provider_id))
                self.key = raw.decode("utf-8") if raw else None
            if self.provider["requires_key"] and not self.key:
                self.status = "api_key_missing"
            else:
                self.client = PinnedClient(
                    self.provider["base_url"], api_key=self.key,
                    timeout=self.limits["timeout_seconds"],
                    max_response_bytes=self.limits["max_response_kib"] * 1024,
                    **dialects.client_options(self.provider["dialect"]))
                self.status = "ready"

    def handle(self, body: dict) -> dict:
        try:
            v.check(COMPLETE, body)
        except v.ValidationError as e:
            return {"ok": False, "code": f"bad_request:{e.code}", "text": ""}
        if any(m["role"] not in ("system", "user", "assistant") for m in body["messages"]):
            return {"ok": False, "code": "bad_request:role", "text": ""}
        if not body["messages"]:
            return {"ok": False, "code": "bad_request:empty", "text": ""}
        if self.status != "ready":
            return {"ok": False, "code": self.status, "text": ""}
        limited = self.limiter.acquire()
        if limited:
            return {"ok": False, "code": limited, "text": ""}
        start = time.monotonic()
        try:
            text, info = dialects.complete(self.client, self.provider, body["messages"],
                                           self.limits["max_output_tokens"])
        except ProviderError as e:
            self.audit.write("provider_error", request_id=body["request_id"], code=e.code,
                             status=e.status, provider=self.provider_id,
                             model=self.provider["model"], **e.detail,
                             ms=int((time.monotonic() - start) * 1000))
            return {"ok": False, "code": f"provider:{e.code}", "text": ""}
        if self.key and self.key in text:
            text = text.replace(self.key, "[REDACTADO]")
            self.audit.write("key_reflected_by_provider", request_id=body["request_id"])
        if len(text) > MAX_TEXT_CHARS:
            return {"ok": False, "code": "response_too_long", "text": ""}
        self.audit.write("provider_call", request_id=body["request_id"], provider=self.provider_id,
                         model=self.provider["model"], chars_out=len(text), **info,
                         ms=int((time.monotonic() - start) * 1000))
        return {"ok": True, "code": "ok", "text": text}

    def run(self) -> int:
        self.audit.write("gateway_started", pid=os.getpid(), provider=self.provider_id,
                         model=self.provider["model"] if self.provider else "",
                         status=self.status, limits=self.limits)
        self.channel.send("hello", {"component": "ai_gateway", "provider": self.provider_id,
                                    "model": self.provider["model"] if self.provider else "",
                                    "status": self.status})
        try:
            while True:
                _, body = self.channel.recv()
                rid = body.get("request_id") if isinstance(body.get("request_id"), str) else ""
                result = self.handle(body)
                self.channel.send("completion", {"request_id": rid[:32], **result})
        except ChannelClosed:
            return 0
        except ProtocolError as e:
            self.audit.write("protocol_violation", component="bridge", code=e.code)
            return 2
        finally:
            self.audit.write("gateway_stopped")


def main() -> int:
    from common import safe_errors
    safe_errors.install()   # Fase 5: stderr sin mensajes de excepción (pueden llevar contenido)
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-root", required=True)
    ap.add_argument("--bridge-read", type=int, required=True)
    ap.add_argument("--bridge-write", type=int, required=True)
    ap.add_argument("--audit-key", default=KEY_NAME)
    return Gateway(ap.parse_args()).run()


if __name__ == "__main__":
    sys.exit(main())
