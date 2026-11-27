"""Reglas y límites del ENVÍO, comprobados por el conector (Fase 4, paso 3b).

El conector es la última barrera: aunque el Supervisor o el Bridge fallaran,
aquí se vuelve a comprobar, con la política que el usuario tiene guardada:

* Que el modo de envío permite enviar (no es "draft").
* Si la aprobación es AUTOMÁTICA (lo indica la firma del Supervisor):
  - el modo debe ser auto_all, o auto_manual y el correo escrito por el usuario;
  - el correo no puede llevar avisos de los filtros (decisión del usuario);
  - los envíos no pueden estar en pausa;
  - con adjuntos, solo si el usuario lo permitió en Ajustes (paso 5; por
    defecto, un correo con adjuntos espera siempre la aprobación).
* Límites por hora y por día (0 = sin límite propio), con el tope fijo diario
  `GMAIL_DAILY_HARD_CAP` que nunca se supera,, con un registro persistente de
  envíos. Cuenta cada INTENTO de envío autorizado, haya salido o no: es la
  opción conservadora.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from core.permissions import GMAIL_DAILY_HARD_CAP

HOUR = 3600
DAY = 86400


def send_rule(sending: dict, origin: str, warnings: list, auto: bool, *,
              attachments: bool = False, auto_attachments: bool = False) -> str | None:
    """Devuelve None si se puede enviar, o el código del motivo."""
    mode = sending["mode"]
    if mode == "draft":
        return "send_disabled"
    if auto:
        if mode == "auto_all":
            pass
        elif mode == "auto_manual" and origin == "user":
            pass
        else:
            return "auto_not_allowed"
        if warnings:
            return "auto_with_warnings"
        if attachments and not auto_attachments:
            return "auto_with_attachments"
        if sending["paused"]:
            return "sending_paused"
    return None


def batch_send_rule(operation: str, sending: dict, batches: dict, warnings: list,
                    reviewed: bool) -> str | None:
    """Reglas de una fila de un lote aprobado (Fase 6). None = se puede ejecutar.

    La aprobación es HUMANA (la del lote), pero la ejecución es automática: por
    eso respeta la pausa general y, con avisos de los filtros, exige que el
    usuario revisara esa fila una a una."""
    if warnings and not reviewed:
        return "warnings_need_review"
    if operation == "gmail.send":
        if sending["mode"] == "draft" and not batches["send_in_draft_mode"]:
            return "send_disabled"
        if sending["paused"]:
            return "sending_paused"
    return None


class SendLog:
    def __init__(self, path: Path):
        self.path = path

    def _load(self) -> list[int]:
        if not self.path.exists():
            return []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, list) or not all(type(x) is int for x in data):
                raise ValueError
            return data
        except (ValueError, OSError):
            # Registro dañado: se falla de forma cerrada (no se envía).
            raise RuntimeError("send_log_corrupt") from None

    def reserve(self, max_per_hour: int, max_per_day: int, now: float | None = None) -> str | None:
        """Comprueba los límites y, si hay hueco, anota el envío. None = permitido."""
        now = int(now if now is not None else time.time())
        try:
            log = [t for t in self._load() if t > now - DAY]
        except RuntimeError:
            return "send_log_corrupt"
        if max_per_hour and sum(1 for t in log if t > now - HOUR) >= max_per_hour:
            return "hourly_send_limit"
        # SEGURIDAD: el tope fijo manda sobre lo que diga Ajustes (incluido 0).
        day_cap = min(max_per_day, GMAIL_DAILY_HARD_CAP) if max_per_day else GMAIL_DAILY_HARD_CAP
        if len(log) >= day_cap:
            return "daily_send_limit"
        log.append(now)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(log), encoding="utf-8")
        tmp.replace(self.path)
        return None
