"""Agenda para el correo manual (Fase 6, paso 7; decisión del usuario 2026-11-27).

Las tablas guardadas sirven también de agenda, SOLO para el correo manual:
elegir un contacto escribe su dirección en "Para" como si la hubieras tecleado.
Después pasa por las mismas comprobaciones de siempre (Bridge y conector). La
IA nunca ve las tablas y la regla recipient_not_in_task no cambia.

Diseño (frontend-design, línea de gui/theme.py): un diálogo pequeño y directo.
Arriba la tabla y un buscador; debajo, un contacto por línea (nombre y correo)
y un único botón de acción. Doble clic también elige.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QLineEdit, QListWidget,
                               QListWidgetItem, QPushButton, QVBoxLayout)

from core.i18n import N_, t, tn
from core.table_store import TableStoreError
from gui.widgets import label

EMPTY = N_("No hay tablas guardadas. Impórtalas en \"Envíos por lotes\".")
NO_EMAIL_COLUMN = N_("Esta tabla no tiene asignada la columna del correo.")


class ContactsDialog(QDialog):
    def __init__(self, service, parent=None):
        super().__init__(parent)
        self.service = service
        self.chosen: str | None = None
        self._contacts: list[dict] = []
        self.setWindowTitle(t("Agenda"))
        self.setModal(True)
        self.resize(460, 480)
        v = QVBoxLayout(self)
        v.setContentsMargins(20, 18, 20, 16)
        v.setSpacing(8)
        v.addWidget(label(t("Elegir un destinatario"), "h2"))
        self.tables = QComboBox()
        self.tables.setAccessibleName(t("Tabla"))
        self.search = QLineEdit()
        self.search.setPlaceholderText(t("Buscar por nombre o correo"))
        self.search.setAccessibleName(t("Buscar contacto"))
        self.list = QListWidget()
        self.list.setAccessibleName(t("Contactos"))
        self.note = label("", "note", wrap=True)
        for w in (self.tables, self.search, self.list, self.note):
            v.addWidget(w)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton(t("Cancelar"))
        cancel.setProperty("variant", "quiet")
        cancel.clicked.connect(self.reject)
        self.use_btn = QPushButton(t("Usar este correo"))
        self.use_btn.clicked.connect(self._use)
        row.addWidget(cancel)
        row.addWidget(self.use_btn)
        v.addLayout(row)
        cancel.setAutoDefault(False)
        self.use_btn.setDefault(True)
        self.tables.currentIndexChanged.connect(self._load)
        self.search.textChanged.connect(self._filter)
        self.list.itemSelectionChanged.connect(self._sync)
        self.list.itemDoubleClicked.connect(lambda _i: self._use())
        for meta in [m for m in service.tables() if not m["damaged"]]:
            self.tables.addItem(meta["name"], meta["id"])
        if self.tables.count() == 0:
            self.note.setText(t(EMPTY))
            self.tables.setEnabled(False)
            self.search.setEnabled(False)
        self._load()

    def _load(self) -> None:
        self._contacts = []
        table_id = self.tables.currentData()
        if table_id:
            try:
                self._contacts, skipped = self.service.contacts(table_id)
                self.note.setText(t("{n} filas sin un correo válido no aparecen.", n=skipped)
                                  if skipped else "")
            except TableStoreError as e:
                self.note.setText(str(e))
            except KeyError:
                self.note.setText(t(NO_EMAIL_COLUMN))
        self._filter()

    def _filter(self) -> None:
        q = " ".join(self.search.text().split()).casefold()
        self.list.clear()
        for c in self._contacts:
            if q and q not in c["name"].casefold() and q not in c["email"].casefold():
                continue
            item = QListWidgetItem(f"{c['name']}\n{c['email']}" if c["name"] else c["email"])
            item.setData(Qt.UserRole, c["email"])
            self.list.addItem(item)
        if self.list.count():
            self.list.setCurrentRow(0)
        self._sync()

    def _sync(self) -> None:
        self.use_btn.setEnabled(bool(self.list.selectedItems()))

    def _use(self) -> None:
        items = self.list.selectedItems()
        if not items:
            return
        self.chosen = items[0].data(Qt.UserRole)
        self.accept()
