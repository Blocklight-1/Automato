"""Pantalla "Proveedores de IA" y sus diálogos (sustituye a `provider ...`).

Diseño: maestro-detalle sin tarjetas. El proveedor en uso lleva el mismo
nodo que la "Salida a internet" de la cadena de custodia. Todo el texto que
llega del proveedor (nombres de modelo) va en texto plano.
"""
from __future__ import annotations

import threading

from PySide6.QtCore import QObject, QPointF, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QDialog, QFormLayout, QFrame,
                               QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QPushButton, QRadioButton, QSpinBox,
                               QStackedWidget, QVBoxLayout, QWidget)

from ai_gateway import providers_config as pc
from gui import theme
from gui.providers_service import ProviderService, ServiceError
from gui.widgets import label

OTHER = "__other__"


# ------------------------------------------------------------------ utilidades
def button(text: str, variant: str | None = None) -> QPushButton:
    b = QPushButton(text)
    if variant:
        b.setProperty("variant", variant)
    b.setCursor(Qt.PointingHandCursor)
    return b


def ask(parent, title: str, text: str, yes: str, *, danger: bool = False,
        no: str = "Cancelar") -> bool:
    """Confirmación con texto plano (QMessageBox interpreta HTML por defecto)."""
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setTextFormat(Qt.PlainText)
    box.setText(text)
    box.setIcon(QMessageBox.Warning if danger else QMessageBox.Question)
    ok = box.addButton(yes, QMessageBox.AcceptRole)
    if danger:
        ok.setProperty("variant", "danger")
    cancel = box.addButton(no, QMessageBox.RejectRole)
    cancel.setProperty("variant", "quiet")
    box.setDefaultButton(cancel)
    box.exec()
    return box.clickedButton() is ok


def node_icon(tokens: dict, active: bool) -> QIcon:
    """El nodo de la cadena de custodia, en pequeño."""
    pm = QPixmap(18, 18)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    color = QColor(tokens["ok"] if active else tokens["idle"])
    p.setPen(QPen(color, 1.6))
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(QPointF(9, 9), 6.5, 6.5)
    if active:
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawEllipse(QPointF(9, 9), 3.5, 3.5)
    p.end()
    return QIcon(pm)


def key_field() -> QLineEdit:
    f = QLineEdit()
    f.setEchoMode(QLineEdit.Password)
    f.setPlaceholderText("Pega aquí la clave")
    f.setAccessibleName("Clave del proveedor")
    f.setMaxLength(2000)
    return f


def clear_clipboard_if(key: str) -> None:
    cb = QGuiApplication.clipboard()
    if key and cb.text().strip() == key:
        cb.clear()


class _Dialog(QDialog):
    def __init__(self, parent, title: str, intro: str | None = None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(460)
        self.v = QVBoxLayout(self)
        self.v.setContentsMargins(24, 20, 24, 18)
        self.v.setSpacing(10)
        self.v.addWidget(label(title, "h2"))
        if intro:
            self.v.addWidget(label(intro, "muted", wrap=True))
        self.error = label("", "banner", wrap=True)
        self.error.hide()

    def finish(self, ok_text: str) -> QPushButton:
        self.v.addWidget(self.error)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = button("Cancelar", "quiet")
        cancel.clicked.connect(self.reject)
        ok = button(ok_text)
        ok.setDefault(True)
        row.addWidget(cancel)
        row.addWidget(ok)
        self.v.addSpacing(6)
        self.v.addLayout(row)
        return ok

    def fail(self, message: str) -> None:
        self.error.setText(message)
        self.error.show()


# ------------------------------------------------------------------ diálogos
class AddProviderDialog(_Dialog):
    def __init__(self, parent, service: ProviderService):
        super().__init__(parent, "Añadir proveedor",
                         "Elige la compañía de IA. Necesitarás la clave (API key) que te "
                         "da en su web, salvo si la IA funciona en tu propio equipo.")
        self.service = service
        self.result_id: str | None = None
        self.group = QButtonGroup(self)
        presets = service.presets()
        for key, p in presets.items():
            r = QRadioButton(p["name"])
            r.setProperty("preset", key)
            self.group.addButton(r)
            self.v.addWidget(r)
        other = QRadioButton("Otra compañía compatible con OpenAI")
        other.setProperty("preset", OTHER)
        self.group.addButton(other)
        self.v.addWidget(other)
        self.custom = QWidget()
        cf = QFormLayout(self.custom)
        cf.setContentsMargins(26, 2, 0, 4)
        self.name = QLineEdit()
        self.name.setMaxLength(80)
        self.url = QLineEdit()
        self.url.setPlaceholderText("https://...")
        self.url.setMaxLength(300)
        cf.addRow(label("Nombre", "key"), self.name)
        cf.addRow(label("Dirección de la API", "key"), self.url)
        self.custom.hide()
        self.v.addWidget(self.custom)
        self.key_box = QWidget()
        kv = QVBoxLayout(self.key_box)
        kv.setContentsMargins(0, 8, 0, 0)
        kv.addWidget(label("Clave", "h3"))
        self.key = key_field()
        kv.addWidget(self.key)
        self.clear_cb = QCheckBox("Vaciar el portapapeles al guardar")
        self.clear_cb.setChecked(True)
        kv.addWidget(self.clear_cb)
        kv.addWidget(label("Se guarda en el Administrador de credenciales de Windows. "
                           "Automato no la vuelve a mostrar nunca.", "note", wrap=True))
        self.v.addWidget(self.key_box)
        self.ok = self.finish("Añadir proveedor")
        self.ok.clicked.connect(self.accept_add)
        self.group.buttonToggled.connect(self.update_form)
        self.group.buttons()[0].setChecked(True)

    def choice(self) -> str:
        b = self.group.checkedButton()
        return b.property("preset") if b else ""

    def update_form(self, *_):
        c = self.choice()
        self.custom.setVisible(c == OTHER)
        needs_key = c == OTHER or self.service.presets().get(c, {}).get("requires_key", True)
        self.key_box.setVisible(needs_key)
        self.adjustSize()

    def accept_add(self):
        c = self.choice()
        key = self.key.text().strip() if self.key_box.isVisible() else None
        try:
            if c == OTHER:
                if not self.name.text().strip() or not self.url.text().strip():
                    raise ServiceError("Escribe el nombre y la dirección de la API.")
                self.result_id = self.service.add_custom(self.name.text(), self.url.text(), key)
            else:
                self.result_id = self.service.add_preset(c, key)
        except ServiceError as e:
            self.fail(str(e))
            return
        if key and self.clear_cb.isChecked():
            clear_clipboard_if(key)
        self.key.clear()
        self.accept()


class KeyDialog(_Dialog):
    def __init__(self, parent, service: ProviderService, pid: str, name: str):
        super().__init__(parent, "Cambiar clave",
                         f"La nueva clave sustituye a la que tengas guardada para {name}.")
        self.service, self.pid = service, pid
        self.key = key_field()
        self.v.addWidget(self.key)
        self.clear_cb = QCheckBox("Vaciar el portapapeles al guardar")
        self.clear_cb.setChecked(True)
        self.v.addWidget(self.clear_cb)
        ok = self.finish("Guardar clave")
        ok.clicked.connect(self.save)

    def save(self):
        key = self.key.text().strip()
        try:
            self.service.set_key(self.pid, key)
        except ServiceError as e:
            self.fail(str(e))
            return
        if self.clear_cb.isChecked():
            clear_clipboard_if(key)
        self.key.clear()
        self.accept()


class _ModelsLoader(QObject):
    done = Signal(list)
    failed = Signal(str)


class ModelDialog(_Dialog):
    def __init__(self, parent, service: ProviderService, pid: str, name: str, current: str,
                 tokens: dict):
        super().__init__(parent, "Elegir modelo",
                         f"Modelos que {name} ofrece con tu clave. Para redactar correos "
                         "elige uno de chat.")
        self.setMinimumSize(520, 520)
        self.service, self.pid, self.tokens = service, pid, tokens
        self.chosen: str | None = None
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Buscar modelo")
        self.filter.setAccessibleName("Buscar modelo")
        self.filter.textChanged.connect(self.apply_filter)
        self.v.addWidget(self.filter)
        self.status = label("Pidiendo la lista al proveedor…", "muted", wrap=True)
        self.v.addWidget(self.status)
        self.list = QListWidget()
        self.list.setStyleSheet(theme.LIST_QSS.format(**tokens))
        self.list.setAccessibleName("Modelos disponibles")
        self.list.itemDoubleClicked.connect(lambda *_: self.use())
        self.v.addWidget(self.list, 1)
        manual = QHBoxLayout()
        manual.addWidget(label("¿No aparece? Escríbelo:", "muted"))
        self.manual = QLineEdit(current)
        self.manual.setMaxLength(200)
        manual.addWidget(self.manual, 1)
        self.v.addLayout(manual)
        ok = self.finish("Usar este modelo")
        ok.clicked.connect(self.use)
        self.list.currentItemChanged.connect(
            lambda it, _p: it is not None and self.manual.setText(it.data(Qt.UserRole)))
        self.loader = _ModelsLoader()
        self.loader.done.connect(self.show_models)
        self.loader.failed.connect(self.show_failure)
        threading.Thread(target=self._load, daemon=True).start()

    def _load(self):
        try:
            self.loader.done.emit(self.service.list_models(self.pid))
        except ServiceError as e:
            self.loader.failed.emit(str(e))

    def show_models(self, models: list):
        self.status.setText(f"{len(models)} modelos." if models else
                            "El proveedor no ha devuelto ningún modelo. Escríbelo abajo.")
        for m in models:
            kind = self.service.non_chat_kind(m)
            item = QListWidgetItem(m + (f"   (no redacta: {kind})" if kind else ""))
            item.setData(Qt.UserRole, m)
            if kind:
                item.setForeground(QColor(self.tokens["muted"]))
            self.list.addItem(item)
            if m == self.manual.text():
                self.list.setCurrentItem(item)
        self.apply_filter(self.filter.text())

    def show_failure(self, message: str):
        self.status.setText(f"No se pudo obtener la lista: {message} "
                            "Puedes escribir el modelo abajo.")

    def apply_filter(self, text: str):
        t = text.strip().lower()
        for i in range(self.list.count()):
            it = self.list.item(i)
            it.setHidden(bool(t) and t not in it.data(Qt.UserRole).lower())

    def use(self):
        model = self.manual.text().strip()
        if not pc.MODEL_ID.fullmatch(model or ""):
            self.fail("Elige un modelo de la lista o escribe su nombre exacto.")
            return
        accept = False
        kind = self.service.non_chat_kind(model)
        if kind:
            accept = ask(self, "Modelo que no es de chat",
                         f"Por su nombre, {model} parece un modelo de {kind}. Lo más "
                         "probable es que no sepa redactar correos.", "Usarlo igualmente")
            if not accept:
                return
        try:
            if not self.service.select(self.pid, model, accept_non_chat=accept):
                return
        except ServiceError as e:
            self.fail(str(e))
            return
        self.chosen = model
        self.accept()


def _spin(lo: int, hi: int, value: int, suffix: str = "") -> QSpinBox:
    s = QSpinBox()
    s.setRange(lo, hi)
    s.setValue(value)
    s.setSuffix(suffix)
    s.setGroupSeparatorShown(True)
    return s


class ModelLimitsDialog(_Dialog):
    def __init__(self, parent, service: ProviderService, view):
        super().__init__(parent, "Respuestas de este modelo",
                         "Los modelos que razonan antes de contestar necesitan más tiempo "
                         "y más tokens. Estos valores solo afectan a " + view.model + ".")
        self.service, self.view = service, view
        self.same = QCheckBox("Usar los valores generales")
        self.same.setChecked(not view.own)
        self.v.addWidget(self.same)
        form = QFormLayout()
        self.timeout = _spin(*pc.TIMEOUT_RANGE, view.effective["timeout_seconds"], " s")
        self.tokens = _spin(*pc.TOKENS_RANGE, view.effective["max_output_tokens"])
        form.addRow(label("Tiempo máximo de espera", "key"), self.timeout)
        form.addRow(label("Tokens máximos por respuesta", "key"), self.tokens)
        self.v.addLayout(form)
        self.same.toggled.connect(lambda on: (self.timeout.setDisabled(on),
                                              self.tokens.setDisabled(on)))
        self.same.toggled.emit(self.same.isChecked())
        ok = self.finish("Guardar")
        ok.clicked.connect(self.save)

    def save(self):
        try:
            if self.same.isChecked():
                if self.view.own:
                    self.service.set_model_limits(self.view.pid, self.view.model, None, None,
                                                  reset=True)
            else:
                self.service.set_model_limits(self.view.pid, self.view.model,
                                              self.timeout.value(), self.tokens.value())
        except ServiceError as e:
            self.fail(str(e))
            return
        self.accept()


class LimitsDialog(_Dialog):
    def __init__(self, parent, service: ProviderService, limits: dict):
        super().__init__(parent, "Límites de uso",
                         "Frenan el gasto aunque algo falle. Ponlos por debajo de lo que "
                         "permita tu plan con el proveedor.")
        self.service = service
        form = QFormLayout()
        self.rpm = _spin(1, 1000, limits["requests_per_minute"])
        self.rpd = _spin(1, 1_000_000, limits["requests_per_day"])
        self.tokens = _spin(*pc.TOKENS_RANGE, limits["max_output_tokens"])
        self.timeout = _spin(*pc.TIMEOUT_RANGE, limits["timeout_seconds"], " s")
        form.addRow(label("Peticiones por minuto", "key"), self.rpm)
        form.addRow(label("Peticiones al día", "key"), self.rpd)
        form.addRow(label("Tokens máximos por respuesta", "key"), self.tokens)
        form.addRow(label("Tiempo máximo de espera", "key"), self.timeout)
        self.v.addLayout(form)
        ok = self.finish("Guardar límites")
        ok.clicked.connect(self.save)

    def save(self):
        try:
            self.service.set_limits(self.rpm.value(), self.rpd.value(), self.tokens.value(),
                                    self.timeout.value())
        except ServiceError as e:
            self.fail(str(e))
            return
        self.accept()


# ------------------------------------------------------------------ pantalla
class ProvidersPage(QWidget):
    changed = Signal(str)   # mensaje para el usuario; la app reinicia los procesos

    def __init__(self, service: ProviderService, tokens: dict):
        super().__init__()
        self.service, self.tokens = service, tokens
        self.views: list = []
        v = QVBoxLayout(self)
        v.setContentsMargins(44, 34, 44, 30)
        v.setSpacing(10)
        v.addWidget(label("Proveedores de IA", "h1"))
        lead = label("La compañía de IA que redacta tus borradores. Solo trabaja una a la "
                     "vez. Al guardar un cambio, Automato se reinicia en unos segundos "
                     "para usarlo.", "lead", wrap=True)
        lead.setMaximumWidth(640)
        v.addWidget(lead)
        self.notice = label("", "info", wrap=True)
        self.notice.setMaximumWidth(720)
        self.notice.hide()
        v.addWidget(self.notice)
        self.error = label("", "banner", wrap=True)
        self.error.setMaximumWidth(720)
        self.error.hide()
        v.addWidget(self.error)
        v.addSpacing(10)

        body = QHBoxLayout()
        body.setSpacing(28)
        left = QVBoxLayout()
        self.list = QListWidget()
        self.list.setFixedWidth(250)
        self.list.setAccessibleName("Tus proveedores")
        self.list.currentRowChanged.connect(self.show_detail)
        left.addWidget(self.list, 1)
        self.add_btn = button("Añadir proveedor", "quiet")
        self.add_btn.clicked.connect(self.add_provider)
        left.addWidget(self.add_btn)
        body.addLayout(left)
        div = QFrame()
        div.setProperty("role", "divider")
        body.addWidget(div)

        self.detail = QStackedWidget()
        self.detail.addWidget(self._build_empty())
        self.detail.addWidget(self._build_detail())
        body.addWidget(self.detail, 1)
        v.addLayout(body, 1)

        v.addSpacing(14)
        v.addWidget(label("Límites de uso", "h3"))
        lim_row = QHBoxLayout()
        self.limits_text = label("", "muted", wrap=True)
        lim_row.addWidget(self.limits_text, 1)
        self.limits_btn = button("Cambiar límites", "quiet")
        self.limits_btn.clicked.connect(self.edit_limits)
        lim_row.addWidget(self.limits_btn)
        v.addLayout(lim_row)
        self.apply_tokens(tokens)
        self.reload()

    def _build_empty(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        t = label("Aún no tienes ningún proveedor. Añade uno para que la IA pueda "
                  "redactar tus correos.", "lead", wrap=True)
        t.setMaximumWidth(420)
        v.addWidget(t)
        b = button("Añadir proveedor")
        b.clicked.connect(self.add_provider)
        row = QHBoxLayout()
        row.addWidget(b)
        row.addStretch(1)
        v.addSpacing(6)
        v.addLayout(row)
        v.addStretch(1)
        return w

    def _build_detail(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        self.d_name = label("", "h2")
        v.addWidget(self.d_name)
        self.d_state = label("", "ok")
        v.addWidget(self.d_state)
        v.addSpacing(12)
        form = QFormLayout()
        form.setHorizontalSpacing(22)
        form.setVerticalSpacing(12)
        form.setLabelAlignment(Qt.AlignLeft)
        self.d_url = label("")
        self.d_key = label("")
        self.d_model = label("")
        self.d_model.setWordWrap(True)
        self.d_resp = label("", wrap=True)
        self.key_btn = button("Cambiar clave", "quiet")
        self.key_btn.clicked.connect(self.change_key)
        self.model_btn = button("Elegir modelo", "quiet")
        self.model_btn.clicked.connect(self.choose_model)
        self.resp_btn = button("Ajustar", "quiet")
        self.resp_btn.clicked.connect(self.edit_model_limits)
        form.addRow(label("Dirección", "key"), self.d_url)
        form.addRow(label("Clave", "key"), self._pair(self.d_key, self.key_btn))
        form.addRow(label("Modelo", "key"), self._pair(self.d_model, self.model_btn))
        form.addRow(label("Respuestas", "key"), self._pair(self.d_resp, self.resp_btn))
        v.addLayout(form)
        v.addSpacing(18)
        row = QHBoxLayout()
        self.use_btn = button("Usar este proveedor")
        self.use_btn.clicked.connect(self.use_provider)
        self.remove_btn = button("Eliminar", "danger")
        self.remove_btn.clicked.connect(self.remove_provider)
        row.addWidget(self.use_btn)
        row.addStretch(1)
        row.addWidget(self.remove_btn)
        v.addLayout(row)
        self.use_hint = label("", "note", wrap=True)
        v.addWidget(self.use_hint)
        v.addStretch(1)
        return w

    @staticmethod
    def _pair(text: QWidget, btn: QPushButton) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(text, 1)
        h.addWidget(btn)
        return w

    # ------------------------------------------------------------ datos
    def apply_tokens(self, tokens: dict) -> None:
        self.tokens = tokens
        self.list.setStyleSheet(theme.COLUMN_QSS.format(**tokens))
        self.list.viewport().setAutoFillBackground(False)
        if self.views:
            self.reload()

    def reload(self, select_pid: str | None = None) -> None:
        current = select_pid or (self.current().pid if self.current() else None)
        try:
            snap = self.service.snapshot()
        except Exception as e:  # noqa: BLE001 - configuración ilegible
            self.fail(f"No se pudo leer la configuración de proveedores ({e}).")
            return
        self.views = snap["providers"]
        lim = snap["limits"]
        self.limits = lim
        self.limits_text.setText(
            f"Como máximo {lim['requests_per_minute']} peticiones por minuto y "
            f"{lim['requests_per_day']:,} al día. Hoy llevas {snap['used_today']}."
            .replace(",", "."))
        self.list.blockSignals(True)
        self.list.clear()
        row = 0
        for i, view in enumerate(self.views):
            item = QListWidgetItem(node_icon(self.tokens, view.active), view.name)
            item.setData(Qt.UserRole, view.pid)
            item.setToolTip("En uso" if view.active else "Sin usar")
            self.list.addItem(item)
            if view.pid == current:
                row = i
        self.list.blockSignals(False)
        if self.views:
            self.list.setCurrentRow(row)
            self.show_detail(row)
        else:
            self.detail.setCurrentIndex(0)

    def current(self):
        r = self.list.currentRow() if hasattr(self, "list") else -1
        return self.views[r] if 0 <= r < len(self.views) else None

    def show_detail(self, row: int) -> None:
        if not 0 <= row < len(self.views):
            return
        p = self.views[row]
        self.detail.setCurrentIndex(1)
        self.d_name.setText(p.name)
        self.d_state.setText("En uso: es la IA que redacta tus borradores" if p.active
                             else "Sin usar")
        self.d_state.setProperty("role", "ok" if p.active else "muted")
        self.d_state.style().unpolish(self.d_state)
        self.d_state.style().polish(self.d_state)
        self.d_url.setText(p.base_url)
        if not p.requires_key:
            self.d_key.setText("No necesita (funciona en tu equipo)")
            self.key_btn.hide()
        else:
            self.d_key.setText("Guardada" if p.key_saved else "Falta. Sin clave no puede trabajar.")
            self.key_btn.setText("Cambiar clave" if p.key_saved else "Guardar clave")
            self.key_btn.show()
        self.d_model.setText(p.model or "Sin elegir")
        eff = p.effective
        self.d_resp.setText(f"Hasta {eff['max_output_tokens']:,} tokens y {eff['timeout_seconds']} s "
                            f"de espera{' (propios de este modelo)' if p.own else ''}"
                            .replace(",", "."))
        self.resp_btn.setEnabled(bool(p.model))
        ready = bool(p.model) and p.key_saved
        self.use_btn.setVisible(not p.active)
        self.use_btn.setEnabled(ready)
        self.use_hint.setText("" if p.active or ready else
                              "Para usarlo, " + ("guarda su clave y " if not p.key_saved else "")
                              + "elige un modelo.")

    # ------------------------------------------------------------ mensajes
    def say(self, text: str) -> None:
        self.error.hide()
        self.notice.setText(text)
        self.notice.show()

    def fail(self, text: str) -> None:
        self.notice.hide()
        self.error.setText(text)
        self.error.show()

    def _changed(self, text: str, pid: str | None = None) -> None:
        self.reload(pid)
        self.say(text)
        self.changed.emit(text)

    # ------------------------------------------------------------ acciones
    def add_provider(self):
        d = AddProviderDialog(self, self.service)
        if d.exec() == QDialog.Accepted and d.result_id:
            self._changed("Proveedor añadido. Ahora elige el modelo que redactará.",
                          d.result_id)

    def change_key(self):
        p = self.current()
        if p and KeyDialog(self, self.service, p.pid, p.name).exec() == QDialog.Accepted:
            self._changed("Clave guardada.", p.pid)

    def choose_model(self):
        p = self.current()
        if not p:
            return
        d = ModelDialog(self, self.service, p.pid, p.name, p.model, self.tokens)
        if d.exec() == QDialog.Accepted and d.chosen:
            self._changed(f"Ahora {p.name} redacta con {d.chosen}.", p.pid)

    def edit_model_limits(self):
        p = self.current()
        if p and p.model and ModelLimitsDialog(self, self.service, p).exec() == QDialog.Accepted:
            self._changed("Límites del modelo guardados.", p.pid)

    def edit_limits(self):
        if LimitsDialog(self, self.service, self.limits).exec() == QDialog.Accepted:
            self._changed("Límites de uso guardados.")

    def use_provider(self):
        p = self.current()
        if not p or not p.model:
            return
        try:
            self.service.select(p.pid, p.model, accept_non_chat=True)
        except ServiceError as e:
            self.fail(str(e))
            return
        self._changed(f"{p.name} es ahora la IA que redacta tus borradores.", p.pid)

    def remove_provider(self):
        p = self.current()
        if not p:
            return
        extra = " Es la IA en uso: hasta que elijas otra, no se podrán redactar correos." \
            if p.active else ""
        if not ask(self, "Eliminar proveedor",
                   f"Se eliminará {p.name} y su clave guardada. No se puede deshacer.{extra}",
                   "Eliminar", danger=True):
            return
        try:
            self.service.remove(p.pid)
        except ServiceError as e:
            self.fail(str(e))
            return
        self._changed(f"{p.name} eliminado.")
