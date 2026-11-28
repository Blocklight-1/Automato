"""Seguimiento de los lotes aprobados (Fase 6, paso 6c). Lo usa gui/batches_page.

Diseño (skill frontend-design, línea de gui/theme.py): una lista sobria, un lote
por línea, con su estado en palabras y los recuentos que importan (enviados,
pendientes, fallidos, dudosos). Debajo, solo las acciones que tienen sentido
para el lote elegido. Se actualiza sola cada dos segundos mientras se ve.
"""
from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QListWidget, QListWidgetItem,
                               QMessageBox, QPushButton, QVBoxLayout, QWidget)

from core.batch_runner import PAUSE_REASONS
from core.i18n import N_, t, tn
from core.i18n import t as tr
from gui.widgets import label

STATE_TEXT = {
    "registering": N_("Comprobando la aprobación…"),
    "running": N_("En marcha"),
    "paused": N_("En pausa"),
    "needs_approval": N_("Pendiente: Automato se cerró y hay que volver a aprobarlo"),
    "done": N_("Terminado"),
    "cancelled": N_("Cancelado"),
    "refused": N_("No se ha podido registrar el lote. Vuelve a prepararlo."),
}
UNCERTAIN = N_("Los correos \"dudosos\" pudieron salir o no: revisa Enviados y Borradores en "
             "Gmail antes de repetirlos. Automato nunca los reintenta solo.")
CANCEL_ASK = N_("¿Cancelar el lote «{name}»?\n\nLos correos que aún no han salido no se "
              "enviarán. Los que ya salieron no se pueden recuperar.")
REAPPROVE_ASK = N_("¿Volver a aprobar los {n} correos pendientes de «{name}»?\n\nSon los mismos "
                 "que aprobaste; los que ya salieron no se repiten.")
REFRESH_MS = 2000


def describe(b: dict) -> str:
    c = b["counts"]
    pending = c.get("queued", 0) + c.get("waiting_limit", 0) + c.get("sending", 0)
    sent, total = c.get("sent", 0), b["total"]
    if b["operation"] == "gmail.send":
        parts = [t("{sent} de {total} enviados", sent=sent, total=total)]
    else:
        parts = [t("{sent} de {total} borradores creados", sent=sent, total=total)]
    if pending:
        parts.append(tn("1 pendiente", "{n} pendientes", pending))
    if c.get("waiting_limit"):
        parts.append(t("{n} esperando al límite", n=c["waiting_limit"]))
    for key, text in (
            ("failed", lambda n: tn("1 fallido", "{n} fallidos", n)),
            ("uncertain", lambda n: tn("1 dudoso", "{n} dudosos", n)),
            ("skipped", lambda n: tn("1 saltado", "{n} saltados", n)),
            ("cancelled", lambda n: tn("1 cancelado", "{n} cancelados", n))):
        if c.get(key):
            parts.append(text(c[key]))
    state = tr(STATE_TEXT.get(b["state"], b["state"]))
    if b["state"] == "paused":
        state += ": " + tr(PAUSE_REASONS.get(b["pause_reason"], "")).rstrip(".").lower()
    line2 = ", ".join(parts)
    if b.get("next_at") and b["state"] in ("running", "paused", "needs_approval"):
        line2 += t(". Próximo: {when}",
                   when=datetime.fromtimestamp(b["next_at"]).strftime("%d/%m %H:%M"))
    return f"{b['name']}: {state}\n{line2}"


class TrackingPanel(QWidget):
    def __init__(self, ask=None):
        super().__init__()
        self.overview = lambda: []        # la app los sustituye (controlador)
        self.action = lambda action, batch_id: None
        self._ask = ask or self._ask_dialog
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        v.addSpacing(22)
        v.addWidget(label(t("Envíos en curso"), "h2"))
        self.list = QListWidget()
        self.list.setAccessibleName(t("Lotes aprobados"))
        self.list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list.setMinimumHeight(110)
        self.list.itemSelectionChanged.connect(self._sync)
        v.addWidget(self.list)
        self.uncertain = label(tr(UNCERTAIN), "warnbox", wrap=True)
        v.addWidget(self.uncertain)
        self.error = label("", "banner", wrap=True)
        self.error.hide()
        v.addWidget(self.error)
        row = QHBoxLayout()
        self.pause_btn = QPushButton(t("Pausar"))
        self.pause_btn.setProperty("variant", "quiet")
        self.resume_btn = QPushButton(t("Reanudar"))
        self.reapprove_btn = QPushButton(t("Volver a aprobar"))
        self.forget_btn = QPushButton(t("Quitar de la lista"))
        self.forget_btn.setProperty("variant", "quiet")
        self.cancel_btn = QPushButton(t("Cancelar el lote"))
        self.cancel_btn.setProperty("variant", "danger")
        for b, act in ((self.pause_btn, "pause"), (self.resume_btn, "resume"),
                       (self.reapprove_btn, "reapprove"), (self.forget_btn, "forget"),
                       (self.cancel_btn, "cancel")):
            b.clicked.connect(lambda _=False, act=act: self._do(act))
            row.addWidget(b)
            if b is self.forget_btn:
                row.addStretch(1)
        v.addLayout(row)
        self._batches: list[dict] = []
        self.timer = QTimer(self)
        self.timer.setInterval(REFRESH_MS)
        self.timer.timeout.connect(self.refresh)
        self.hide()

    def showEvent(self, event):
        super().showEvent(event)
        self.timer.start()

    def hideEvent(self, event):
        super().hideEvent(event)
        self.timer.stop()

    def refresh(self) -> None:
        try:
            batches = list(self.overview())
        except Exception:  # noqa: BLE001 - la lista no debe romper la pantalla
            batches = []
        selected = self.selected_id()
        self._batches = batches
        self.list.blockSignals(True)
        self.list.clear()
        for b in batches:
            item = QListWidgetItem(describe(b))
            item.setData(Qt.UserRole, b["batch_id"])
            self.list.addItem(item)
            if b["batch_id"] == selected:
                item.setSelected(True)
                self.list.setCurrentItem(item)
        self.list.blockSignals(False)
        self.setVisible(bool(batches))
        self.uncertain.setVisible(any(b["counts"].get("uncertain") for b in batches))
        self._sync()

    def selected_id(self) -> str | None:
        items = self.list.selectedItems()
        return items[0].data(Qt.UserRole) if items else None

    def _selected(self) -> dict | None:
        bid = self.selected_id()
        return next((b for b in self._batches if b["batch_id"] == bid), None)

    def _sync(self) -> None:
        b = self._selected()
        state = b["state"] if b else None
        self.pause_btn.setVisible(state == "running")
        self.resume_btn.setVisible(state == "paused")
        self.reapprove_btn.setVisible(state == "needs_approval")
        self.forget_btn.setVisible(state in ("done", "cancelled", "refused"))
        self.cancel_btn.setVisible(state in ("registering", "running", "paused",
                                             "needs_approval"))

    def _do(self, act: str) -> None:
        b = self._selected()
        if b is None:
            return
        if act == "cancel" and not self._ask(tr(CANCEL_ASK, name=b["name"]), t("Cancelar el lote")):
            return
        if act == "reapprove":
            c = b["counts"]
            n = c.get("queued", 0) + c.get("waiting_limit", 0)
            if not self._ask(tr(REAPPROVE_ASK, n=n, name=b["name"]), t("Volver a aprobar")):
                return
        try:
            self.action(act, b["batch_id"])
        except Exception as e:  # noqa: BLE001 - se muestra al usuario
            self.error.setText(str(e) or t("No se ha podido hacer."))
            self.error.show()
            return
        self.error.hide()
        self.refresh()

    def _ask_dialog(self, text: str, yes_label: str) -> bool:
        box = QMessageBox(self)
        box.setWindowTitle("Automato")
        box.setText(text)
        yes = box.addButton(yes_label, QMessageBox.AcceptRole)
        no = box.addButton(t("No"), QMessageBox.RejectRole)
        box.setDefaultButton(no)
        box.exec()
        return box.clickedButton() is yes
