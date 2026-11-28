"""Programador de un lote aprobado (Fase 6, paso 4a). Vive en el Supervisor.

Envía al conector, de una en una y a su hora, las filas de un lote cuya lista
firmó el usuario. El conector lo vuelve a comprobar TODO (firma, hash, hora,
repetición, límites y política): este programador solo decide cuándo pedirlo.

Decisiones del usuario (2026-11-28), todas ajustables en Ajustes:
* E3: Google avisa de un límite -> pausa inmediata; y pausa tras N fallos
  seguidos de otro tipo. Una fila que falla no se reintenta sola.
* E4: una fila que no cabe en el límite por hora o por día espera ("wait") o
  se salta ("skip").
* E5: margen antes del primer envío (ya va en la hora mínima de cada fila).
Solo funciona con Automato abierto (decisión 5 del plan).
"""
from __future__ import annotations

import threading
import time

from core.i18n import N_, t

LIMIT_CODES = {"hourly_send_limit", "daily_send_limit"}
GOOGLE_LIMIT_CODES = {"gmail_rate_limited"}
# Errores que pausan el lote: lo que falla no es la fila, sino el envío en sí.
PAUSE_CODES = {"send_disabled", "sending_paused", "gmail_not_connected", "gmail_auth_failed",
               "unknown_batch", "approval_expired", "send_log_corrupt"}
LIMIT_RETRY_SECONDS = 60
RESULT_TIMEOUT = 180.0
TERMINAL = {"sent", "failed", "skipped", "cancelled", "uncertain"}

PAUSE_REASONS = {
    "user": N_("Pausado por ti."),
    "google_limit": N_("Google ha avisado de que se ha alcanzado un límite de envío."),
    "too_many_failures": N_("Han fallado varios envíos seguidos."),
    "send_disabled": N_("El envío está desactivado en Ajustes."),
    "sending_paused": N_("Los envíos automáticos están en pausa en Ajustes."),
    "gmail_not_connected": N_("La cuenta de Gmail no está conectada."),
    "gmail_auth_failed": N_("Google ha rechazado el acceso a la cuenta. Vuelve a conectarla."),
    "unknown_batch": N_("El conector ya no tiene este lote. Vuelve a aprobarlo."),
    "approval_expired": N_("La aprobación del lote ha caducado. Vuelve a aprobarlo."),
    "send_log_corrupt": N_("El registro de envíos está dañado."),
    "closing": N_("Automato se ha cerrado con el lote a medias."),
}


class BatchRunner:
    def __init__(self, batch: dict, manifest: list[dict], send, audit, settings: dict,
                 clock=time.time, on_change=None, saved: dict | None = None):
        self.batch_id = batch["batch_id"]
        self.operation = batch["operation"]
        self.name = str(batch.get("name") or t("Lote"))[:100]
        self._args = {r["row"]: r["args"] for r in batch["rows"]}
        self.manifest = manifest
        self.rows = {m["row"]: {"status": "queued", "code": "", "not_before": m["not_before"],
                                "retry_at": 0} for m in manifest}
        self._on_change = on_change
        self._send = send
        self._audit = audit
        self.settings = dict(settings)
        self._clock = clock
        self._cond = threading.Condition()
        self.state = "registering"   # registering, running, paused, cancelled, done, refused
        self.pause_reason = ""
        self._failures = 0
        self._in_flight: int | None = None
        self._result: dict | None = None
        self._thread: threading.Thread | None = None
        self.finished_at: int | None = None
        if saved:
            self._restore(saved)

    # ------------------------------------------------------------ estado en disco (4b)
    def _restore(self, saved: dict) -> None:
        """Estado guardado al cerrar. Lo que no estaba terminado queda pendiente
        de volver a registrar ("needs_approval")."""
        for key, r in saved.get("rows", {}).items():
            row = int(key)
            if row not in self.rows or not isinstance(r, dict):
                continue
            status = r.get("status", "queued")
            if status == "sending":
                status = "uncertain"   # pudo salir: nunca se reintenta sola
            if status not in TERMINAL | {"queued", "waiting_limit"}:
                status = "queued"
            self.rows[row].update(status=status, code=str(r.get("code", ""))[:64], retry_at=0)
        self.finished_at = saved.get("finished_at") if isinstance(
            saved.get("finished_at"), int) else None
        if saved.get("state") in ("done", "cancelled", "refused"):
            self.state = saved["state"]
        elif all(r["status"] in TERMINAL for r in self.rows.values()):
            self.state = "done"
        else:
            self.state, self.pause_reason = "needs_approval", "closing"

    def persist(self) -> dict:
        with self._cond:
            return {"state": self.state, "pause_reason": self.pause_reason,
                    "finished_at": self.finished_at,
                    "rows": {str(i): {"status": r["status"], "code": r["code"]}
                             for i, r in self.rows.items()}}

    def _changed(self) -> None:
        if self._on_change is not None:
            try:
                self._on_change(self)
            except Exception as e:  # noqa: BLE001 - guardar no debe parar el lote
                self._audit.write("batch_state_save_failed", batch_id=self.batch_id,
                                  error=type(e).__name__)

    def pending_manifest(self) -> list[dict]:
        """Filas aún pendientes (para volver a aprobarlas tras reabrir)."""
        with self._cond:
            return [m for m in self.manifest
                    if self.rows[m["row"]]["status"] in ("queued", "waiting_limit")]

    def reregister(self) -> None:
        """Tras reabrir: vuelve al estado de registro con una lista nueva."""
        with self._cond:
            if self.state == "needs_approval":
                self.state, self.pause_reason = "registering", ""

    # ------------------------------------------------------------ eventos del conector
    def on_registered(self, body: dict) -> None:
        with self._cond:
            if self.state != "registering":
                return
            self.state = "running" if body.get("ok") else "refused"
            self.pause_reason = "" if body.get("ok") else str(body.get("code", ""))[:64]
            self._cond.notify_all()
        self._changed()
        if self.state == "running":
            self._thread = threading.Thread(target=self._loop, daemon=True)
            self._thread.start()

    def on_result(self, body: dict) -> None:
        with self._cond:
            if body.get("row") == self._in_flight:
                self._result = body
                self._cond.notify_all()

    # ------------------------------------------------------------ controles
    def pause(self, reason: str = "user") -> None:
        with self._cond:
            if self.state == "running":
                self.state, self.pause_reason = "paused", reason
                self._audit.write("batch_paused", batch_id=self.batch_id, reason=reason)
                self._cond.notify_all()
        self._changed()

    def resume(self) -> None:
        with self._cond:
            if self.state == "paused":
                self.state, self.pause_reason, self._failures = "running", "", 0
                self._audit.write("batch_resumed", batch_id=self.batch_id)
                self._cond.notify_all()
        self._changed()

    def cancel(self) -> None:
        with self._cond:
            if self.state in ("done", "cancelled", "refused"):
                return
            self.state = "cancelled"
            self.finished_at = int(self._clock())
            for r in self.rows.values():
                if r["status"] not in TERMINAL:
                    r["status"] = "cancelled"
            self._cond.notify_all()
        self._send("batch_cancel", {"batch_id": self.batch_id})
        self._audit.write("batch_cancelled_by_user", batch_id=self.batch_id)
        self._changed()

    def snapshot(self) -> dict:
        with self._cond:
            counts: dict[str, int] = {}
            for r in self.rows.values():
                counts[r["status"]] = counts.get(r["status"], 0) + 1
            return {"batch_id": self.batch_id, "state": self.state,
                    "pause_reason": self.pause_reason, "counts": counts,
                    "rows": {i: dict(r) for i, r in self.rows.items()}}

    # ------------------------------------------------------------ bucle
    def _next_due(self, now: float) -> int | None:
        due = [i for i, r in self.rows.items() if r["status"] in ("queued", "waiting_limit")
               and max(r["not_before"], r["retry_at"]) <= now]
        return min(due, key=lambda i: (self.rows[i]["not_before"], i)) if due else None

    def _next_wake(self, now: float) -> float:
        times = [max(r["not_before"], r["retry_at"]) for r in self.rows.values()
                 if r["status"] in ("queued", "waiting_limit")]
        return max(0.05, min(min(times) - now, 5.0)) if times else 5.0

    def _loop(self) -> None:
        while True:
            with self._cond:
                if self.state in ("cancelled", "done"):
                    return
                if all(r["status"] in TERMINAL for r in self.rows.values()):
                    self.state = "done"
                    self.finished_at = int(self._clock())
                    c = self.snapshot_counts()
                    self._audit.write("batch_done", batch_id=self.batch_id, sent=c["sent"],
                                      failed=c["failed"], skipped=c["skipped"],
                                      cancelled=c["cancelled"], uncertain=c["uncertain"])
                    self._cond.notify_all()
                    done = True
                else:
                    done = False
            if done:
                self._changed()
                return
            with self._cond:
                if self.state != "running" and self.state not in ("paused",):
                    return
                now = self._clock()
                row = self._next_due(now) if self.state == "running" else None
                if row is None:
                    self._cond.wait(self._next_wake(now) if self.state == "running" else 5.0)
                    continue
                self._in_flight, self._result = row, None
                self.rows[row]["status"] = "sending"
            self._changed()   # si Automato se cierra ahora, la fila queda "dudosa"
            self._send("batch_send", {"batch_id": self.batch_id, "row": row,
                                      "operation": self.operation, "args": self._args[row]})
            with self._cond:
                end = time.monotonic() + RESULT_TIMEOUT
                while self._result is None and time.monotonic() < end \
                        and self.state != "cancelled":
                    self._cond.wait(1.0)
                result, self._in_flight = self._result, None
                self._apply(row, result)
            self._changed()

    def snapshot_counts(self) -> dict:
        counts = {"sent": 0, "failed": 0, "skipped": 0, "cancelled": 0, "uncertain": 0}
        for r in self.rows.values():
            if r["status"] in counts:
                counts[r["status"]] += 1
        return counts

    def _apply(self, row: int, result: dict | None) -> None:
        """Con el cerrojo tomado."""
        r = self.rows[row]
        if self.state == "cancelled":
            r["status"] = "cancelled" if result is None or not result.get("ok") else "sent"
            return
        if result is None:
            # Sin respuesta: pudo salir o no. No se reintenta (nunca un duplicado).
            r["status"], r["code"] = "uncertain", "no_response"
            self.pause("too_many_failures")
            return
        code = str(result.get("code", ""))[:64]
        r["code"] = code
        if result.get("ok"):
            r["status"] = "sent"
            self._failures = 0
            return
        if code == "too_early":
            r["status"] = "queued"
        elif code in LIMIT_CODES:
            if self.settings["over_limit"] == "skip":
                r["status"] = "skipped"
            else:
                r["status"], r["retry_at"] = "waiting_limit", self._clock() + LIMIT_RETRY_SECONDS
        elif code in GOOGLE_LIMIT_CODES:
            r["status"] = "failed"
            self.pause("google_limit")
        elif code in PAUSE_CODES:
            r["status"] = "queued"   # no es culpa de la fila: se podrá reanudar
            self.pause(code)
        elif code.endswith("_uncertain") or code == "gmail_unavailable":
            r["status"] = "uncertain"
            self._fail()
        else:
            r["status"] = "failed"
            self._fail()

    def _fail(self) -> None:
        self._failures += 1
        if self._failures >= self.settings["pause_after_failures"]:
            self.pause("too_many_failures")
