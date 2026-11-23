"""Configuración de proveedores de IA (sin secretos).

providers.json vive en la carpeta de datos del usuario (ACL restrictiva; el
AppContainer no puede leerla). Contiene nombre, tipo de API ("dialecto"),
dirección base, modelo elegido y límites. Las API keys NUNCA están aquí: van a
Windows Credential Manager con el nombre `provider/<id>/api-key`.

SEGURIDAD:
* Solo el usuario cambia esta configuración (comandos `main.py provider ...`).
  Ningún mensaje de la IA puede modificar proveedor, modelo, dirección ni
  límites.
* La dirección base solo admite https. Se acepta http únicamente hacia el
  propio equipo (127.0.0.1, ::1, localhost) para servidores locales como
  Ollama o LM Studio.
"""
from __future__ import annotations

import ipaddress
import json
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from common.ipc import strict_loads
from core import validation as v

DIALECTS = ("openai_compatible",)   # "anthropic": pendiente de verificar su documentación
TOKEN_PARAMS = ("max_tokens", "max_completion_tokens")
PROVIDER_ID = re.compile(r"[a-z][a-z0-9_-]{1,31}")
MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,199}")
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}

DEFAULT_LIMITS = {
    "requests_per_minute": 30,
    "requests_per_day": 1000,
    "max_output_tokens": 2000,
    "timeout_seconds": 60,
    "max_response_kib": 2048,
}

# Plantillas para dar de alta proveedores conocidos. Las direcciones proceden
# de la documentación oficial de cada proveedor (ver docs/PROVIDERS.md).
PRESETS = {
    "nvidia": {"name": "NVIDIA NIM", "dialect": "openai_compatible",
               "base_url": "https://integrate.api.nvidia.com/v1",
               "token_param": "max_tokens", "json_mode": False, "requires_key": True},
    "openai": {"name": "OpenAI", "dialect": "openai_compatible",
               "base_url": "https://api.openai.com/v1",
               "token_param": "max_completion_tokens", "json_mode": True, "requires_key": True},
    "gemini": {"name": "Google Gemini (compatibilidad OpenAI, beta)",
               "dialect": "openai_compatible",
               "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
               "token_param": "max_tokens", "json_mode": False, "requires_key": True},
    "ollama": {"name": "Ollama (local)", "dialect": "openai_compatible",
               "base_url": "http://127.0.0.1:11434/v1",
               "token_param": "max_tokens", "json_mode": False, "requires_key": False},
}

PROVIDER_SCHEMA = v.Obj(required={
    "name": v.Str(min_len=1, max_len=80),
    "dialect": v.Str(min_len=1, max_len=32),
    "base_url": v.Str(min_len=8, max_len=300),
    "model": v.Str(min_len=0, max_len=200),
    "token_param": v.Str(min_len=1, max_len=32),
    "json_mode": v.Bool(),
    "requires_key": v.Bool(),
})
CONFIG_SCHEMA = v.Obj(required={
    "version": v.Int(1, 1),
    "active": v.Str(min_len=0, max_len=32),
    "providers": v.AnyObj(max_keys=50),
    "limits": v.Obj(required={
        "requests_per_minute": v.Int(1, 1000),
        "requests_per_day": v.Int(1, 1_000_000),
        "max_output_tokens": v.Int(16, 64000),
        "timeout_seconds": v.Int(5, 600),
        "max_response_kib": v.Int(16, 16384),
    }),
})


def validate_base_url(url: str) -> str:
    """Devuelve la URL normalizada (sin barra final) o lanza ValidationError."""
    if type(url) is not str or not url.isascii() or any(c.isspace() for c in url):
        raise v.ValidationError("bad_url")
    parts = urlsplit(url)
    if parts.scheme not in ("https", "http") or not parts.hostname:
        raise v.ValidationError("bad_url")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise v.ValidationError("bad_url")
    host = parts.hostname.lower()
    if parts.scheme == "http" and host not in LOOPBACK_HOSTS:
        raise v.ValidationError("http_only_for_local")
    if host.startswith("xn--") or ".xn--" in host:
        raise v.ValidationError("idn_not_allowed")
    try:
        ip = ipaddress.ip_address(host)
        if parts.scheme == "https" and (ip.is_private or ip.is_link_local or ip.is_multicast):
            # Direcciones de red interna por https: solo con dominio explícito.
            raise v.ValidationError("private_ip_not_allowed")
    except ValueError:
        pass
    if parts.port is not None and not 1 <= parts.port <= 65535:
        raise v.ValidationError("bad_url")
    return url.rstrip("/")


@dataclass
class ProvidersConfig:
    data: dict

    @property
    def active_id(self) -> str:
        return self.data["active"]

    @property
    def limits(self) -> dict:
        return self.data["limits"]

    def provider(self, pid: str) -> dict:
        return self.data["providers"][pid]

    def active(self) -> tuple[str, dict] | None:
        pid = self.data["active"]
        if pid and pid in self.data["providers"]:
            return pid, self.data["providers"][pid]
        return None


def validate_provider(p: dict) -> None:
    v.check(PROVIDER_SCHEMA, p, "$provider")
    if p["dialect"] not in DIALECTS:
        raise v.ValidationError("unknown_dialect")
    if p["token_param"] not in TOKEN_PARAMS:
        raise v.ValidationError("bad_token_param")
    if p["model"] and not MODEL_ID.fullmatch(p["model"]):
        raise v.ValidationError("bad_model_id")
    validate_base_url(p["base_url"])


def parse(raw: bytes) -> ProvidersConfig:
    data = strict_loads(raw)
    v.check(CONFIG_SCHEMA, data, "$providers")
    for pid, p in data["providers"].items():
        if not PROVIDER_ID.fullmatch(pid):
            raise v.ValidationError("bad_provider_id")
        validate_provider(p)
    if data["active"] and data["active"] not in data["providers"]:
        raise v.ValidationError("active_not_found")
    return ProvidersConfig(data)


def empty() -> ProvidersConfig:
    return ProvidersConfig({"version": 1, "active": "", "providers": {},
                            "limits": dict(DEFAULT_LIMITS)})


def config_path(config_dir: Path) -> Path:
    return config_dir / "providers.json"


def load(config_dir: Path) -> ProvidersConfig:
    path = config_path(config_dir)
    if not path.exists():
        return empty()
    return parse(path.read_bytes())


def save(config_dir: Path, cfg: ProvidersConfig) -> None:
    parse(json.dumps(cfg.data).encode())  # nunca se guarda algo inválido
    path = config_path(config_dir)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg.data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def key_name(pid: str) -> str:
    return f"provider/{pid}/api-key"
