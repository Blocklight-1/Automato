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

import hashlib
import json
import re

from core import i18n, paths, permissions
from core.i18n import N_, t
from core import validation as v
from core.audit_log import AuditLog

DEFAULT_DELIVERY = "gmail_web"
# "gmail_draft" (Fase 4): por la API de Gmail; solo tiene sentido con la cuenta
# conectada. La interfaz lo deshabilita si no lo está (paso 4c).
PROFILE_ERRORS = {
    "bad_length": N_("Cada dato debe tener entre 1 y 80 caracteres."),
    "newline_not_allowed": N_("Escribe cada dato en una sola línea."),
    "forbidden_char": N_("El dato contiene caracteres no permitidos."),
    "link_scheme_not_allowed": N_("Los datos no pueden llevar enlaces."),
    "brackets_not_allowed": N_("Los datos no pueden llevar corchetes [ ]."),
    "invisible_char": N_("El dato contiene caracteres invisibles."),
    "link_not_allowed": N_("Los datos no pueden llevar enlaces."),
}

DELIVERIES = ("gmail_web", "outlook_web", "mailto", "gmail_draft")
DOMAIN = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}")
DEFAULTS = {"delivery": DEFAULT_DELIVERY, "show_advanced": False, "terms_version": "",
            "lssi_notice_seen": False, "language": "auto"}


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
            if isinstance(raw.get("lssi_notice_seen"), bool):
                out["lssi_notice_seen"] = raw["lssi_notice_seen"]
            if raw.get("language") in i18n.CHOICES:
                out["language"] = raw["language"]
            tv = raw.get("terms_version")
            if isinstance(tv, str) and len(tv) <= 32:
                out["terms_version"] = tv
        return out

    def set_ui(self, **changes) -> dict:
        cur = self.ui()
        for k, val in changes.items():
            if k == "delivery" and val not in DELIVERIES:
                raise SettingsError(t("Opción no válida."))
            if k == "show_advanced" and not isinstance(val, bool):
                raise SettingsError(t("Opción no válida."))
            if k == "lssi_notice_seen" and not isinstance(val, bool):
                raise SettingsError(t("Opción no válida."))
            if k == "language" and val not in i18n.CHOICES:
                raise SettingsError(t("Opción no válida."))
            if k == "terms_version" and not (isinstance(val, str) and len(val) <= 32):
                raise SettingsError(t("Opción no válida."))
            if k not in DEFAULTS:
                raise SettingsError(t("Ajuste desconocido."))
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
            raise SettingsError(t("Estos dominios no son válidos: {lista}. Escribe solo el "
                                  "dominio, como miempresa.es.", lista=", ".join(bad[:5])))
        if len(items) > 200:
            raise SettingsError(t("Como máximo 200 dominios."))
        return sorted(set(items))

    def set_links(self, *, allow_user_links: bool, allow_ai_links: bool,
                  allowed_domains: list[str]) -> bool:
        """Guarda en la política. Devuelve True si cambió algo."""
        if allow_ai_links and not allowed_domains:
            raise SettingsError(t("Para permitir enlaces en los correos de la IA, añade al "
                                  "menos un dominio a la lista."))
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

    def accept_terms(self, version: str) -> None:
        """Aviso de responsabilidad aceptado (Fase 6): se guarda y se audita."""
        self.set_ui(terms_version=version)
        self._audit().write("terms_accepted", version=version)

    # ------------------------------------------------------------ envío (paso 4a)
    def _audit(self):
        kwargs = {"key_name": self.audit_key} if self.audit_key else {}
        return AuditLog.open(self.data.audit_dir / "config.jsonl", "config", **kwargs)

    def _policy_file(self):
        policy_file = self.data.policy_file
        if not policy_file.exists():
            permissions.write_default_policy(policy_file)
        return policy_file

    def sending(self) -> dict:
        return permissions.load_policy(self._policy_file()).sending

    def set_sending(self, **changes) -> bool:
        """Modo, límites, margen para deshacer o pausa. Se aplica en el siguiente
        correo, sin reiniciar. Devuelve True si cambió algo."""
        try:
            before, after = permissions.set_sending(self._policy_file(), **changes)
        except v.ValidationError as e:
            raise SettingsError(t("Valor no válido ({code}).", code=e.code)) from None
        if before == after:
            return False
        self._audit().write("policy_sending_changed", before=before, after=after)
        return True

    # ------------------------------------------------------------ lotes (Fase 6, 6c)
    BATCH_KEY_NAME = "batch-signing-key"   # el mismo que Supervisor.BATCH_KEY_NAME

    def batches(self) -> dict:
        return permissions.load_policy(self._policy_file()).batches

    def set_batches(self, **changes) -> bool:
        """Ajustes de los lotes (E1-E6, F1). Devuelve True si cambió algo.
        Desactivar E2 borra al momento la clave persistente: las firmas
        guardadas dejan de valer ya, sin esperar al siguiente arranque."""
        try:
            before, after = permissions.set_batches(self._policy_file(), **changes)
        except v.ValidationError as e:
            raise SettingsError(t("Valor no válido ({code}).", code=e.code)) from None
        if before == after:
            return False
        if before["resume_without_approval"] and not after["resume_without_approval"]:
            from core import secrets_store
            secrets_store.delete(self.BATCH_KEY_NAME)
        self._audit().write("policy_batches_changed", before=before, after=after)
        return True

    # ------------------------------------------------------------ adjuntos (paso 5)
    def attachments(self) -> dict:
        return permissions.load_policy(self._policy_file()).attachments

    def set_attachments(self, **changes) -> bool:
        """Permitir adjuntos, ZIP y envío automático con adjuntos (todo apagado por
        defecto). Se aplica en el siguiente correo. La auditoría guarda solo qué
        interruptores cambiaron. Devuelve True si cambió algo."""
        try:
            before, after = permissions.set_attachments(self._policy_file(), **changes)
        except v.ValidationError as e:
            raise SettingsError(t("Valor no válido ({code}).", code=e.code)) from None
        changed = {k: {"before": before[k], "after": after[k]}
                   for k in after if after[k] != before.get(k)}
        if not changed:
            return False
        self._audit().write("policy_attachments_changed", changed=changed)
        return True

    # ------------------------------------------------------------ tus datos (paso 4a)
    def profile(self) -> dict:
        return permissions.load_policy(self._policy_file()).profile

    def set_profile(self, **changes) -> bool:
        """Nombre, empresa, cargo y si se rellenan los marcadores de la IA.
        La auditoría guarda qué cambió, su longitud y un hash; NUNCA el valor."""
        try:
            before, after = permissions.set_profile(self._policy_file(), **changes)
        except v.ValidationError as e:
            raise SettingsError(
                t(PROFILE_ERRORS[e.code]) if e.code in PROFILE_ERRORS
                else t("Dato no válido ({code}).", code=e.code)) from None
        changed = {k: {"chars": len(after[k]) if isinstance(after[k], str) else None,
                       "sha256": hashlib.sha256(str(after[k]).encode()).hexdigest()}
                   for k in after if after[k] != before[k]}
        if not changed:
            return False
        self._audit().write("policy_profile_changed", changed=changed)
        return True
