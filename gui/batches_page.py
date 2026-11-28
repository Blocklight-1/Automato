"""Pantalla "Envíos por lotes" (Fase 6). Paso 6a: tablas y plantillas.

Diseño (skill frontend-design, línea de gui/theme.py):
* Tres bloques en el orden en que se usan: tus tablas, importar una tabla y
  plantillas. Nada de tarjetas: listas y una "hoja" como las del borrador.
* La pieza principal es la hoja de importación: vista previa, una lista
  desplegable por columna (propuesta a partir de las cabeceras) y un resumen
  que dice exactamente qué fila falla y por qué, con el número de fila de Excel.
* El archivo lo lee el proceso lector AISLADO, en un hilo: la ventana no se
  bloquea y lo que llega es texto ya revalidado.
"""
from __future__ import annotations

import threading
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QFileDialog, QFrame, QGridLayout,
                               QHBoxLayout, QHeaderView, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from core.i18n import N_, t, tn
from core.i18n import t as tr
from core.table_reader import TableReadError
from gui.batch_compose import ComposePanel
from gui.batch_tracking import TrackingPanel
from core.table_store import TableStoreError
from gui import theme
from gui.settings_page import _Scroll
from gui.widgets import label

PREVIEW_ROWS = 6
NONE = N_("— ninguna —")
ROLE_LABELS = (("email", N_("Correo (obligatoria)")), ("name", N_("Nombre")),
               ("send_at", N_("Fecha y hora de envío")), ("request", N_("Petición para la IA")))

LEAD = N_("Sube una tabla con tus destinatarios para enviarles un correo a cada uno. "
          "Las tablas se guardan cifradas en este equipo y puedes borrarlas cuando quieras.")
EMPTY = N_("Aún no tienes tablas. Importa un Excel o un CSV para empezar.")
READING = N_("Leyendo el archivo en un proceso aislado…")
TEMPLATES_TEXT = N_("Descarga una plantilla, rellénala en Excel y súbela aquí. Así las columnas "
                  "y las fechas tienen el formato correcto desde el principio.")
DATES_HINT = N_("Fechas y horas: dd/mm/aaaa hh:mm, por ejemplo 05/12/2026 10:00.")
DELETE_ASK = N_("¿Borrar la tabla «{name}»?\n\nSe borra de verdad: no se puede recuperar.")

BATCH_QSS = """
QFrame#importsheet {{ background: {surface}; border: 1px solid {line};
    border-left: 3px solid {accent}; }}
QTableWidget {{ background: {surface}; color: {ink}; border: 1px solid {line};
    gridline-color: {line}; }}
QHeaderView::section {{ background: {bg}; color: {ink2}; border: none;
    border-bottom: 1px solid {line}; padding: 4px 6px; }}
QComboBox {{ background: {surface}; color: {ink}; border: 1px solid {line}; padding: 4px 7px;
    border-radius: 3px; min-width: 190px; }}
QComboBox:focus {{ border: 1px solid {accent}; }}
QComboBox QAbstractItemView {{ background: {surface}; color: {ink};
    selection-background-color: {accent}; selection-color: {on_accent}; }}
QLabel[role="count"] {{ font-family: "{display}"; font-size: 13pt; font-weight: 600; }}
""".replace("{display}", theme.DISPLAY_FONT)


def _rows_cols(rows: int, cols: int) -> tuple[str, str]:
    return tn("1 fila", "{n} filas", rows), tn("1 columna", "{n} columnas", cols)


def describe(meta: dict) -> str:
    if meta["damaged"]:
        return t("Tabla dañada: no se puede abrir. Puedes borrarla.")
    when = datetime.fromtimestamp(meta["created"]).strftime("%d/%m/%Y")
    rows, cols = _rows_cols(meta["rows"], meta["cols"])
    return t("{name}\n{rows}, {cols}, guardada el {when}", name=meta["name"], rows=rows,
             cols=cols, when=when)


class _Signals(QObject):
    read_done = Signal(object, object)    # (tabla | None, mensaje de error | None)


class BatchesPage(QWidget):
    # Paso 6b: la app conecta estas señales con el controlador (hilos propios).
    gmail_status_requested = Signal()
    prepare_requested = Signal(dict)
    draft_requested = Signal(object, object)
    stop_requested = Signal()
    approve_requested = Signal(object, object, object)

    def __init__(self, service, tokens: dict, ask=None, ask_open=None, ask_save=None,
                 compose_ask=None, compose_info=None, tracking_ask=None):
        super().__init__()
        self.service = service
        self._ask = ask or self._ask_dialog                 # las pruebas los sustituyen
        self._ask_open = ask_open or self._open_dialog
        self._ask_save = ask_save or self._save_dialog
        self._table: dict | None = None
        self._signals = _Signals()
        self._signals.read_done.connect(self._on_read)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = self.scroll = _Scroll()
        scroll.setWidgetResizable(False)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.viewport().setAutoFillBackground(False)
        outer.addWidget(scroll)
        body = QWidget()
        body.setObjectName("content")
        scroll.setWidget(body)
        self.v = QVBoxLayout(body)
        self.v.setContentsMargins(44, 34, 44, 30)
        self.v.setSpacing(8)
        self.v.addWidget(label(t("Envíos por lotes"), "h1"))
        self.v.addWidget(label(tr(LEAD), "lead", wrap=True))
        self.notice = label("", "info", wrap=True)
        self.notice.hide()
        self.v.addWidget(self.notice)
        self.error = label("", "banner", wrap=True)
        self.error.hide()
        self.v.addWidget(self.error)
        self.tracking = TrackingPanel(ask=tracking_ask)
        self.v.addWidget(self.tracking)
        self._build_tables()
        self.compose = ComposePanel(service.settings, ask=compose_ask, info=compose_info)
        self.compose.prepare_requested.connect(self.prepare_requested.emit)
        self.compose.draft_requested.connect(self.draft_requested.emit)
        self.compose.stop_requested.connect(self.stop_requested.emit)
        self.compose.approve_requested.connect(self.approve_requested.emit)
        self.compose.closed.connect(self._sync_buttons)
        self.v.addWidget(self.compose)
        self._build_import()
        self._build_templates()
        self.v.addStretch(1)
        self.apply_tokens(tokens)
        self.refresh()

    # ------------------------------------------------------------ montaje
    def _section(self, title: str) -> None:
        self.v.addSpacing(22)
        self.v.addWidget(label(title, "h2"))

    def _build_tables(self) -> None:
        self._section(t("Tus tablas"))
        self.empty = label(tr(EMPTY), "muted", wrap=True)
        self.v.addWidget(self.empty)
        self.list = QListWidget()
        self.list.setAccessibleName(t("Tablas guardadas"))
        self.list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list.setMinimumHeight(150)
        self.v.addWidget(self.list)
        row = QHBoxLayout()
        self.use_btn = QPushButton(t("Preparar un envío con esta tabla"))
        self.use_btn.clicked.connect(self._use)
        row.addWidget(self.use_btn)
        row.addStretch(1)
        self.delete_btn = QPushButton(t("Borrar tabla"))
        self.delete_btn.setProperty("variant", "danger")
        self.delete_btn.clicked.connect(self._delete)
        row.addWidget(self.delete_btn)
        self.v.addLayout(row)
        self.list.itemSelectionChanged.connect(self._sync_buttons)

    def _build_import(self) -> None:
        self._section(t("Importar una tabla"))
        self.v.addWidget(label(t("Excel (.xlsx) o CSV. La primera fila debe tener los nombres de "
                                 "las columnas."), "muted", wrap=True))
        row = QHBoxLayout()
        self.pick_btn = QPushButton(t("Elegir archivo…"))
        self.pick_btn.clicked.connect(self._pick)
        row.addWidget(self.pick_btn)
        self.reading = label(tr(READING), "muted")
        self.reading.hide()
        row.addWidget(self.reading)
        row.addStretch(1)
        self.v.addLayout(row)

        self.sheet = QFrame()
        self.sheet.setObjectName("importsheet")
        sv = QVBoxLayout(self.sheet)
        sv.setContentsMargins(18, 14, 18, 16)
        sv.setSpacing(8)
        self.sheet_title = label("", "h3")
        sv.addWidget(self.sheet_title)
        self.preview = QTableWidget()
        self.preview.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.preview.setSelectionMode(QAbstractItemView.NoSelection)
        self.preview.verticalHeader().setVisible(False)
        self.preview.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.preview.setAccessibleName(t("Primeras filas de la tabla"))
        self.preview.setMaximumHeight(200)
        sv.addWidget(self.preview)
        sv.addWidget(label(t("¿Qué hay en cada columna?"), "h3"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(6)
        self.combos: dict[str, QComboBox] = {}
        for i, (role, text) in enumerate(ROLE_LABELS):
            text = tr(text)
            grid.addWidget(label(text, "key"), i, 0)
            combo = QComboBox()
            combo.setAccessibleName(text)
            combo.currentIndexChanged.connect(self._recheck)
            self.combos[role] = combo
            grid.addWidget(combo, i, 1)
        grid.setColumnStretch(2, 1)
        sv.addLayout(grid)
        sv.addWidget(label(tr(DATES_HINT), "note", wrap=True))
        sv.addSpacing(4)
        self.summary = label("", "count")
        sv.addWidget(self.summary)
        self.problems = label("", "muted", wrap=True)
        sv.addWidget(self.problems)
        sv.addSpacing(6)
        name_row = QHBoxLayout()
        name_row.addWidget(label(t("Nombre de la tabla"), "key"))
        self.name = QLineEdit()
        self.name.setMaxLength(100)
        self.name.setAccessibleName(t("Nombre de la tabla"))
        self.name.textChanged.connect(self._sync_buttons)
        name_row.addWidget(self.name, 1)
        sv.addLayout(name_row)
        actions = QHBoxLayout()
        actions.addStretch(1)
        self.discard_btn = QPushButton(t("Descartar"))
        self.discard_btn.setProperty("variant", "quiet")
        self.discard_btn.clicked.connect(self._discard)
        self.save_btn = QPushButton(t("Guardar tabla"))
        self.save_btn.clicked.connect(self._save)
        actions.addWidget(self.discard_btn)
        actions.addWidget(self.save_btn)
        sv.addLayout(actions)
        self.sheet.hide()
        self.v.addWidget(self.sheet)

    def _build_templates(self) -> None:
        self._section(t("Plantillas"))
        self.v.addWidget(label(tr(TEMPLATES_TEXT), "muted", wrap=True))
        row = QHBoxLayout()
        self.xlsx_btn = QPushButton(t("Descargar plantilla de Excel"))
        self.xlsx_btn.setProperty("variant", "quiet")
        self.xlsx_btn.clicked.connect(lambda: self._template("xlsx"))
        self.csv_btn = QPushButton(t("Descargar plantilla CSV"))
        self.csv_btn.setProperty("variant", "quiet")
        self.csv_btn.clicked.connect(lambda: self._template("csv"))
        row.addWidget(self.xlsx_btn)
        row.addWidget(self.csv_btn)
        row.addStretch(1)
        self.v.addLayout(row)

    def apply_tokens(self, tokens: dict) -> None:
        self.setStyleSheet(BATCH_QSS.format(**tokens) + theme.LIST_QSS.format(**tokens))

    # ------------------------------------------------------------ estado
    def _show(self, text: str = "", error: str = "") -> None:
        self.notice.setText(text)
        self.notice.setVisible(bool(text))
        self.error.setText(error)
        self.error.setVisible(bool(error))

    def refresh(self) -> None:
        self.list.clear()
        try:
            tables = self.service.tables()
        except TableStoreError as e:
            tables = []
            self._show(error=str(e))
        for meta in tables:
            item = QListWidgetItem(describe(meta))
            item.setData(Qt.UserRole, meta)
            self.list.addItem(item)
        self.empty.setVisible(not tables)
        self.list.setVisible(bool(tables))
        self._sync_buttons()

    def _sync_buttons(self) -> None:
        items = self.list.selectedItems()
        damaged = bool(items) and items[0].data(Qt.UserRole)["damaged"]
        self.use_btn.setEnabled(bool(items) and not damaged and self.compose.isHidden())
        self.delete_btn.setEnabled(bool(items))
        self.delete_btn.setVisible(self.list.isVisibleTo(self) or not self.list.isHidden())
        ok = (self._table is not None and bool(self.name.text().strip())
              and self._mapping().get("email") is not None)
        self.save_btn.setEnabled(ok)

    # ------------------------------------------------------------ importar
    def _pick(self) -> None:
        path = self._ask_open()
        if not path:
            return
        self._show()
        self.pick_btn.setEnabled(False)
        self.reading.show()
        self._pending_name = Path(path).stem

        def work():
            try:
                table, err = self.service.read(Path(path)), None
            except TableReadError as e:
                table, err = None, str(e)
            except Exception:  # noqa: BLE001 - nunca se muestra el detalle interno
                table, err = None, t("No se ha podido leer el archivo.")
            self._signals.read_done.emit(table, err)
        threading.Thread(target=work, daemon=True).start()

    def _on_read(self, table, err) -> None:
        self.pick_btn.setEnabled(True)
        self.reading.hide()
        if err:
            self._show(error=err)
            return
        self._table = table
        self._fill_sheet(table)

    def _fill_sheet(self, table: dict) -> None:
        headers = table["headers"]
        rows_txt, cols_txt = _rows_cols(len(table["rows"]), len(headers))
        self.sheet_title.setText(t("{rows} y {cols}", rows=rows_txt, cols=cols_txt))
        shown = table["rows"][:PREVIEW_ROWS]
        self.preview.clear()
        self.preview.setColumnCount(len(headers))
        self.preview.setRowCount(len(shown))
        self.preview.setHorizontalHeaderLabels([h or t("(columna {n})", n=i + 1)
                                                for i, h in enumerate(headers)])
        for r, row in enumerate(shown):
            for c, cell in enumerate(row):
                self.preview.setItem(r, c, QTableWidgetItem(cell))
        suggested = self.service.suggest(table)
        for role, combo in self.combos.items():
            combo.blockSignals(True)
            combo.clear()
            combo.addItem(tr(NONE), None)
            for i, h in enumerate(headers):
                combo.addItem(h or t("(columna {n})", n=i + 1), i)
            idx = combo.findData(suggested.get(role)) if role in suggested else 0
            combo.setCurrentIndex(max(idx, 0))
            combo.blockSignals(False)
        self.name.setText(getattr(self, "_pending_name", "")[:100])
        self.sheet.show()
        self._recheck()

    def _mapping(self) -> dict:
        out = {}
        for role, combo in self.combos.items():
            col = combo.currentData()
            if col is not None:
                out[role] = col
        return out

    def _recheck(self) -> None:
        if self._table is None:
            return
        mapping = self._mapping()
        cols = list(mapping.values())
        if "email" not in mapping:
            self.summary.setText(t("Elige la columna del correo"))
            self.problems.setText(t("Es la única obligatoria: de ahí sale cada destinatario."))
        elif len(set(cols)) != len(cols):
            self.summary.setText(t("Hay una columna elegida dos veces"))
            self.problems.setText(t("Cada columna solo puede tener un papel."))
            mapping = {}
        else:
            res = self.service.check(self._table, mapping)
            summary = tn("1 fila lista", "{n} filas listas", res["ok"])
            if res["bad"]:
                summary = t("{ready}, {bad} con errores", ready=summary, bad=res["bad"])
            self.summary.setText(summary)
            lines = [t("Fila {n}: {msg}", n=n, msg=msg) for n, msg in res["errors"]]
            if res["more"]:
                lines.append(t("… y {n} más.", n=res["more"]))
            if res["duplicates"]:
                lines.append(tn("1 fila repite un correo de otra fila (se puede enviar igualmente).",
                                "{n} filas repiten un correo de otra fila (se puede enviar "
                                "igualmente).", res["duplicates"]))
            if res["bad"]:
                lines.append(t("Las filas con errores no se enviarán. Puedes corregirlas en el "
                               "archivo y volver a importarlo."))
            self.problems.setText("\n".join(lines))
        self._sync_buttons()

    def _save(self) -> None:
        mapping = self._mapping()
        try:
            self.service.save(self.name.text(), self._table, mapping)
        except TableStoreError as e:
            self._show(error=str(e))
            return
        name = " ".join(self.name.text().split())
        self._discard()
        self.refresh()
        self._show(text=t("Tabla «{name}» guardada.", name=name))

    def _discard(self) -> None:
        self._table = None
        self.sheet.hide()
        self.preview.clear()
        self._sync_buttons()

    # ------------------------------------------------------------ preparar (6b)
    def _use(self) -> None:
        items = self.list.selectedItems()
        if not items:
            return
        meta = items[0].data(Qt.UserRole)
        try:
            saved = self.service.store.load(meta["id"])
        except TableStoreError as e:
            self._show(error=str(e))
            return
        if "email" not in saved["mapping"]:
            self._show(error=t("Esta tabla no tiene asignada la columna del correo. Vuelve a "
                               "importarla."))
            return
        self._show()
        self.compose.start(meta, saved["table"], saved["mapping"])
        self._sync_buttons()
        self.gmail_status_requested.emit()

    def on_gmail_state(self, state: dict) -> None:
        self.compose.set_gmail(state.get("state") == "connected")

    def on_prepared(self, prepared) -> None:
        self.compose.on_prepared(prepared)

    def on_progress(self, n: int, total: int) -> None:
        self.compose.on_progress(n, total)

    def on_drafted(self, done) -> None:
        self.compose.on_drafted(done)

    def on_failed(self, text: str) -> None:
        self.compose.on_failed(text)

    def on_approved(self, batch_id: str) -> None:
        self.compose.on_approved(batch_id)
        self.tracking.refresh()
        self._show(text=t("Lote aprobado. Sigue su avance en \"Envíos en curso\": puedes "
                          "pausarlo o cancelarlo mientras tanto."))

    @property
    def edit_row(self):
        return self.compose.edit_row

    @edit_row.setter
    def edit_row(self, fn) -> None:
        self.compose.edit_row = fn

    # ------------------------------------------------------------ borrar y plantillas
    def _delete(self) -> None:
        items = self.list.selectedItems()
        if not items:
            return
        meta = items[0].data(Qt.UserRole)
        name = meta["name"] or t("dañada")
        if not self._ask(tr(DELETE_ASK, name=name)):
            return
        try:
            self.service.delete(meta["id"])
        except TableStoreError as e:
            self._show(error=str(e))
            return
        self.refresh()
        self._show(text=t("Tabla «{name}» borrada.", name=name))

    def _template(self, kind: str) -> None:
        path = self._ask_save(self.service.template_name(kind), kind)
        if not path:
            return
        try:
            self.service.write_template(kind, Path(path))
        except OSError:
            self._show(error=t("No se ha podido guardar la plantilla en esa carpeta."))
            return
        self._show(text=t("Plantilla guardada en {path}", path=path))

    # ------------------------------------------------------------ diálogos
    def _ask_dialog(self, text: str) -> bool:
        box = QMessageBox(self)
        box.setWindowTitle("Automato")
        box.setText(text)
        yes = box.addButton(t("Borrar"), QMessageBox.DestructiveRole)
        no = box.addButton(t("Cancelar"), QMessageBox.RejectRole)
        box.setDefaultButton(no)
        box.exec()
        return box.clickedButton() is yes

    def _open_dialog(self) -> str:
        path, _ = QFileDialog.getOpenFileName(self, t("Elegir una tabla"), str(Path.home()),
                                              t("Tablas (*.xlsx *.csv)"))
        return path

    def _save_dialog(self, name: str, kind: str) -> str:
        filt = t("Excel (*.xlsx)") if kind == "xlsx" else t("CSV (*.csv)")
        path, _ = QFileDialog.getSaveFileName(self, t("Guardar la plantilla"),
                                              str(Path.home() / "Documents" / name), filt)
        return path
