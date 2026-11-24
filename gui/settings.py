"""Ajustes de Automato (Fase 3, paso 6). Sin Qt: se prueba sin interfaz.

Dos sitios, según lo que protegen:
* Preferencias de la interfaz (dónde se abre el correo, mostrar Avanzado):
  config/ui_settings.json. No afectan a la seguridad: la vía la valida el
  Bridge contra una lista cerrada.
* Enlaces: en la POLÍTICA (config/policy.json), porque los aplican el Bridge y
  el conector. Cada cambio queda en la auditoría (cadena "config") y obliga a
  reiniciar los procesos.

Valores por defecto (decisiones del usuario, 2026-11-24): Gmail en el
navegador; enlaces apagados en los dos interruptores; Avanzado oculto.
"""
from __future__ import annotations

import json
import re

from core import paths, permissions
from core.audit_log import AuditLog

DEFAULT_DELIVERY = "gmail_web"
DELIVERIES = ("gmail_web", "outlook_web", "mailto")   # "gmail_draft" llegará en la Fase 4
DOMAIN = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}")
DEFAULTS = {"delivery": DEFAULT_DELIVERY, "show_advanced": False}


class SettingsError(Exception):
    pass


class Settings:
    def __init__(self, data: paths.DataPaths | None = None, audit_key: str | None = None):
        self.data = data or paths.production_data()
        self.audit_key = audit_key

    # ------------------------------------------------------------ interfaz
    @property
    def _ui_file(self):
        return self.data.config_dir / "ui_settings.json"

    def ui(self) -> dict:
        out = dict(DEFAULTS)
        try:
            raw = json.loads(self._ui_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return out
        if isinstance(raw, dict):
            if raw.get("delivery") in DELIVERIES:
                out["delivery"] = raw["delivery"]
            if isinstance(raw.get("show_advanced"), bool):
                out["show_advanced"] = raw["show_advanced"]
        return out

    def set_ui(self, **changes) -> dict:
        cur = self.ui()
        for k, val in changes.items():
            if k == "delivery" and val not in DELIVERIES:
                raise SettingsError("Opción no válida.")
            if k == "show_advanced" and not isinstance(val, bool):
                raise SettingsError("Opción no válida.")
            if k not in DEFAULTS:
                raise SettingsError("Ajuste desconocido.")
            cur[k] = val
        self.data.config_dir.mkdir(parents=True, exist_ok=True)
        tmp = self._ui_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(cur, indent=2), encoding="utf-8")
        tmp.replace(self._ui_file)
        return cur

    def delivery(self) -> str:
        return self.ui()["delivery"]

    # ------------------------------------------------------------ enlaces
    def links(self) -> dict:
        pol = permissions.load_policy(self.data.policy_file).data["links"]
        return {"allow_user_links": pol.get("allow_user_links", False),
                "allow_ai_links": pol.get("allow_ai_links", False),
                "allowed_domains": list(pol["allowed_domains"])}

    @staticmethod
    def parse_domains(text: str) -> list[str]:
        items = [d.strip().lower().rstrip(".") for d in re.split(r"[,\s;]+", text) if d.strip()]
        bad = [d for d in items if not DOMAIN.fullmatch(d)]
        if bad:
            raise SettingsError("Estos dominios no son válidos: " + ", ".join(bad[:5]) +
                                ". Escribe solo el dominio, como miempresa.es.")
        if len(items) > 200:
            raise SettingsError("Como máximo 200 dominios.")
        return sorted(set(items))

    def set_links(self, *, allow_user_links: bool, allow_ai_links: bool,
                  allowed_domains: list[str]) -> bool:
        """Guarda en la política. Devuelve True si cambió algo."""
        if allow_ai_links and not allowed_domains:
            raise SettingsError("Para permitir enlaces en los correos de la IA, añade al "
                                "menos un dominio a la lista.")
        policy_file = self.data.policy_file
        if not policy_file.exists():
            permissions.write_default_policy(policy_file)
        before, after = permissions.set_links(
            policy_file, allow_user_links=allow_user_links, allow_ai_links=allow_ai_links,
            allowed_domains=allowed_domains)
        norm_before = {"allow_user_links": before.get("allow_user_links", False),
                       "allow_ai_links": before.get("allow_ai_links", False),
                       "allowed_domains": before["allowed_domains"]}
        if norm_before == after:
            return False
        kwargs = {"key_name": self.audit_key} if self.audit_key else {}
        audit = AuditLog.open(self.data.audit_dir / "config.jsonl", "config", **kwargs)
        audit.write("policy_links_changed", before=norm_before, after=after)
        return True
