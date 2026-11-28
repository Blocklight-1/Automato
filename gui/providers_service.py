"""Operaciones de proveedores para la interfaz.

Reutiliza ai_gateway.cli.ProviderCli para que la interfaz y los comandos
validen igual y dejen los mismos eventos de auditoría (cadena "config").
La única diferencia: la lista de modelos se pide en un proceso aparte
(ai_gateway/models_child.py), para que el proceso de la ventana no abra
conexiones ni cargue la API key.

No hay Qt aquí: se puede probar sin interfaz.
"""
from __future__ import annotations

import contextlib
import io
import json
import re
import subprocess
import sys
from dataclasses import dataclass

from ai_gateway import providers_config as pc
from ai_gateway.cli import CliError, ProviderCli
from ai_gateway.rate_limit import RateLimiter
from core import paths, secrets_store, winsec
from core.i18n import t

CREATE_NO_WINDOW = 0x08000000


class ServiceError(Exception):
    pass


def friendly(message: str) -> str:
    """Quita de los mensajes de los comandos las frases que remiten a la terminal."""
    message = re.sub(r"\s*\([^)]*(provider |--)[^)]*\)", "", message.strip())
    parts = re.split(r"(?<=[.)])\s+", message)
    keep = [s for s in parts if not re.search(r"provider |--|Use:", s)]
    return " ".join(keep) or message


@dataclass
class ProviderView:
    pid: str
    name: str
    base_url: str
    model: str
    requires_key: bool
    key_saved: bool
    active: bool
    effective: dict      # límites efectivos del modelo elegido
    own: dict            # límites propios del modelo (si los tiene)


class ProviderService:
    def __init__(self, data: paths.DataPaths | None = None, audit_key: str | None = None):
        self.data = data or paths.production_data()
        self.audit_key = audit_key

    # ------------------------------------------------------------ utilidades
    def _cli(self) -> ProviderCli:
        return ProviderCli(self.data, audit_key=self.audit_key)

    def _run(self, fn, *args, **kwargs):
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                return fn(*args, **kwargs)
        except CliError as e:
            raise ServiceError(friendly(str(e))) from None

    # ------------------------------------------------------------ lectura
    def snapshot(self) -> dict:
        cfg = pc.load(self.data.config_dir)
        lim = cfg.limits
        usage = RateLimiter(self.data.state_dir / "gateway_usage.json",
                            lim["requests_per_minute"], lim["requests_per_day"]).usage()
        views = []
        for pid, p in sorted(cfg.data["providers"].items(),
                             key=lambda kv: (kv[0] != cfg.active_id, kv[1]["name"].lower())):
            own = p.get("model_limits", {}).get(p["model"], {}) if p["model"] else {}
            views.append(ProviderView(
                pid=pid, name=p["name"], base_url=p["base_url"], model=p["model"],
                requires_key=p["requires_key"],
                key_saved=(not p["requires_key"]) or secrets_store.get(pc.key_name(pid)) is not None,
                active=pid == cfg.active_id, effective=pc.effective_limits(lim, p), own=dict(own)))
        return {"providers": views, "limits": dict(lim), "used_today": usage["today"]}

    @staticmethod
    def presets() -> dict:
        return {k: dict(v) for k, v in pc.PRESETS.items()}

    def free_id(self, base: str) -> str:
        """Identificador interno libre a partir de un nombre (el usuario no lo ve)."""
        cfg = pc.load(self.data.config_dir)
        slug = re.sub(r"[^a-z0-9_-]+", "-", base.lower()).strip("-_")[:24]
        if not slug or not slug[0].isalpha():
            slug = "p-" + slug
        slug = slug[:24] if len(slug) >= 2 else slug + "x"
        pid, n = slug, 2
        while pid in cfg.data["providers"]:
            pid, n = f"{slug}-{n}", n + 1
        return pid

    # ------------------------------------------------------------ cambios
    def add_preset(self, preset: str, key: str | None) -> str:
        pid = self.free_id(preset)
        needs_key = pc.PRESETS.get(preset, {}).get("requires_key", True)
        self._run(self._cli().add, pid, preset, None, None, None, None, not needs_key,
                  read_key=lambda _p: key or "")
        return pid

    def add_custom(self, name: str, base_url: str, key: str | None, *,
                   token_param: str = "max_tokens", json_mode: bool = False) -> str:
        pid = self.free_id(name)
        self._run(self._cli().add, pid, None, base_url.strip(), name.strip(), token_param,
                  json_mode, key is None, read_key=lambda _p: key or "")
        return pid

    def set_key(self, pid: str, key: str) -> None:
        self._run(self._cli().set_key, pid, read_key=lambda _p: key)

    def select(self, pid: str, model: str, *, accept_non_chat: bool = False) -> bool:
        """Activa proveedor y modelo. Devuelve False si el modelo no es de chat
        y no se ha aceptado expresamente (no cambia nada)."""
        answer = "si" if accept_non_chat else "no"
        self._run(self._cli().select, pid, model, ask=lambda _p: answer)
        after = pc.load(self.data.config_dir)
        return after.active_id == pid and after.provider(pid)["model"] == model

    def set_limits(self, rpm: int, rpd: int, max_tokens: int, timeout: int) -> None:
        self._run(self._cli().limits, rpm, rpd, max_tokens, timeout)

    def set_model_limits(self, pid: str, model: str, timeout: int | None,
                         max_tokens: int | None, reset: bool = False) -> None:
        self._run(self._cli().model_limits, timeout, max_tokens, reset, pid, model)

    def remove(self, pid: str) -> None:
        self._run(self._cli().remove, pid, ask=lambda _p: "si")

    # ------------------------------------------------------------ red (aparte)
    def list_models(self, pid: str) -> list[str]:
        """Pide la lista en un proceso aparte, que termina al responder."""
        if not pc.PROVIDER_ID.fullmatch(pid):
            raise ServiceError(t("Identificador de proveedor no válido."))
        cfg = pc.load(self.data.config_dir)
        if pid not in cfg.data["providers"]:
            raise ServiceError(t("Ese proveedor ya no existe."))
        wait = pc.effective_limits(cfg.limits, cfg.provider(pid))["timeout_seconds"] + 20
        cmd = [sys.executable, "-I", "-B", str(paths.CODE_ROOT / "ai_gateway" / "models_child.py"),
               pid, "--data-root", str(self.data.root)]
        if self.audit_key:
            cmd += ["--audit-key", self.audit_key]
        try:
            res = subprocess.run(cmd, capture_output=True, timeout=wait,
                                 env=winsec.sanitized_env(), cwd=str(paths.CODE_ROOT),
                                 creationflags=CREATE_NO_WINDOW, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            raise ServiceError(t("El proveedor no respondió a tiempo.")) from None
        lines = res.stdout.decode("utf-8", "replace").strip().splitlines()
        try:
            out = json.loads(lines[-1])
        except (IndexError, ValueError):
            raise ServiceError(t("No se pudo obtener la lista de modelos.")) from None
        if not out.get("ok"):
            raise ServiceError(friendly(str(out.get("error", t("Error desconocido.")))))
        models = out.get("models")
        if not isinstance(models, list) or not all(isinstance(m, str) for m in models):
            raise ServiceError(t("La lista de modelos no tiene el formato esperado."))
        return [m for m in models if pc.MODEL_ID.fullmatch(m)]

    @staticmethod
    def non_chat_kind(model: str) -> str | None:
        return pc.non_chat_kind(model)
