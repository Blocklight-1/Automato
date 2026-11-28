"""Adjuntos en las pantallas de correo (Fase 4, paso 5).

Un bloque pequeño que comparten "Pedir a la IA" y "Escribir correo": botón
"Adjuntar archivo…", la lista de lo elegido (nombre, tamaño, Quitar) y el total.

* Solo se ve si los adjuntos están activos en Ajustes. Con una vía distinta de
  "Borrador en Gmail" el botón sigue visible pero apagado, con su motivo.
* El archivo lo elige el usuario. El bloque no lee nada: pide al Supervisor
  (en un hilo, vía el controlador) que lo compruebe y lo congele, y recibe los
  metadatos (nombre, tamaño, tipo, huella).
* SEGURIDAD: los nombres de archivo son datos NO fiables; todo se muestra en
  texto plano (label() usa Qt.PlainText).
"""
from __future__ import annotations

import os

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (QFileDialog, QHBoxLayout, QPushButton, QVBoxLayout, QWidget)

from core import attachments as att
from core import i18n
from core.i18n import N_, t
from gui.widgets import label

NOTE_NEEDS_GMAIL = N_("Los adjuntos solo van con la vía Borrador en Gmail (Ajustes).")
NOTE_AI = N_("La IA no ve tus adjuntos: se añaden al correo tal cual.")
BUSY_TEXT = N_("Espera a que terminen de prepararse los adjuntos.")
FALLBACK = N_("No se pudo adjuntar este archivo. Prueba otra vez.")
MAX_MB = att.MAX_TOTAL_BYTES // (1024 * 1024)

# Textos para cada código: los de AttachmentError (al elegir el archivo), los que
# devuelve el Bridge al rechazar un correo con adjuntos y los de la propia interfaz.
ATTACHMENT_ERRORS = {
    "type_not_allowed": N_("Ese tipo de archivo no se admite. Se admiten PDF, JPG, PNG, TXT, CSV, "
                           "DOCX, XLSX y PPTX, y ZIP si lo activas en Ajustes."),
    "content_mismatch": N_("El contenido no coincide con la extensión del archivo (por ejemplo, "
                           "un programa renombrado como PDF). No se adjunta."),
    "macros_not_allowed": N_("El documento de Office contiene macros. No se admite."),
    "archive_encrypted": N_("El ZIP tiene contraseña. No se admite."),
    "archive_blocked_content": N_("El ZIP contiene programas o scripts que Gmail bloquea."),
    "archive_nested": N_("El ZIP contiene otros archivos comprimidos. No se admite."),
    "archive_too_complex": N_("El ZIP tiene demasiados archivos o es demasiado complejo."),
    "file_too_large": N_("El archivo supera los {mb} MB que admite Gmail."),
    "empty_file": N_("El archivo está vacío."),
    "unreadable": N_("No se pudo leer el archivo. Comprueba que existe y que no está abierto "
                     "en otro programa."),
    "bad_name": N_("El nombre del archivo no es válido. Cámbialo y vuelve a probar."),
    "attachments_disabled": N_("Los adjuntos están desactivados. Actívalos en Ajustes."),
    "attachments_need_gmail": NOTE_NEEDS_GMAIL,
    "attachments_not_allowed_for_ai": N_("La IA no puede proponer adjuntos. Por seguridad se ha "
                                         "descartado la propuesta."),
    "attachments_too_large": N_("Los adjuntos suman más de {mb} MB."),
    "duplicate_attachment": N_("Hay un archivo repetido entre los adjuntos."),
    "not_normalized": N_("Algún adjunto tiene un nombre con un formato no admitido. Cámbialo y "
                         "vuelve a adjuntarlo."),
    "too_many_items": N_("Hay demasiados adjuntos (máximo {n})."),
    # Solo de la interfaz
    "too_many_files": N_("Ya hay {n} adjuntos, el máximo."),
    "total_too_large": N_("Con este archivo pasarías de los {mb} MB que admite Gmail."),
    "already_attached": N_("Ese archivo ya está adjunto."),
    "attachment_failed": FALLBACK,
    "attachment_unavailable": N_("Automato no está listo todavía. Espera un momento y vuelve a "
                                 "probar."),
}


def translate(text: str, **extra) -> str:
    """Traduce un texto de ATTACHMENT_ERRORS (algunos llevan {mb} o {n})."""
    return t(text, mb=MAX_MB, n=att.MAX_FILES, **extra)


def _decimal(x: float) -> str:
    text = f"{x:.1f}"
    return text.replace(".", ",") if i18n.language() == "es" else text


def human_size(n: int) -> str:
    if n < 1024:
        return t("{n} bytes", n=n)
    if n < 1024 * 1024:
        return t("{n} KB", n=f"{n / 1024:.0f}")
    return t("{n} MB", n=_decimal(n / (1024 * 1024)))


def attachment_error(code: str) -> str:
    return translate(ATTACHMENT_ERRORS.get(str(code), FALLBACK))


class AttachmentsBox(QWidget):
    stage_requested = Signal(str)       # ruta elegida
    discard_requested = Signal(str)     # huella

    def __init__(self, settings, note: str = "", parent=None):
        super().__init__(parent)
        self.settings = settings
        self.items: list[dict] = []
        self._inflight: set[str] = set()
        self._errors: list[str] = []
        self._pick = self._dialog          # las pruebas lo sustituyen
        self.setMaximumWidth(760)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 4, 0, 0)
        v.setSpacing(6)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        self.add_btn = QPushButton(t("Adjuntar archivo…"))
        self.add_btn.setProperty("variant", "quiet")
        self.add_btn.setAutoDefault(False)
        self.add_btn.clicked.connect(self.choose)
        row.addWidget(self.add_btn)
        self.total = label("", "note")
        row.addWidget(self.total)
        row.addStretch(1)
        v.addLayout(row)
        self.hint = label("", "note", wrap=True)
        v.addWidget(self.hint)
        self.error = label("", "banner", wrap=True)
        self.error.hide()
        v.addWidget(self.error)
        self.rows = QVBoxLayout()
        self.rows.setSpacing(2)
        v.addLayout(self.rows)
        self.note = note
        self.refresh()

    # ------------------------------------------------------------ estado
    def _policy_on(self) -> bool:
        if self.settings is None:
            return False
        try:
            return bool(self.settings.attachments()["enabled"])
        except Exception:  # noqa: BLE001 - política ilegible: sin adjuntos
            return False

    def _via_ok(self) -> bool:
        try:
            return self.settings.delivery() == "gmail_draft"
        except Exception:  # noqa: BLE001
            return False

    def refresh(self) -> None:
        """Al mostrar la pantalla: vuelve a leer Ajustes."""
        if not self._policy_on():
            self.clear(discard=True)
            self.hide()
            return
        self.show()
        ok = self._via_ok()
        self.add_btn.setEnabled(ok)
        self.hint.setText((t(self.note) if self.note else "") if ok else t(NOTE_NEEDS_GMAIL))
        self.hint.setVisible(bool(self.hint.text()))
        self._render()

    def busy(self) -> bool:
        return bool(self._inflight)

    def current(self) -> list[dict]:
        return [dict(a) for a in self.items]

    def _sum(self) -> int:
        return sum(a["size"] for a in self.items)

    # ------------------------------------------------------------ elegir
    def _dialog(self) -> list[str]:
        paths, _ = QFileDialog.getOpenFileNames(self, t("Elige los archivos que quieres adjuntar"))
        return list(paths)

    def choose(self) -> None:
        if not (self._policy_on() and self._via_ok()):
            return
        self._errors = []
        for path in self._pick():
            name = os.path.basename(path)
            if len(self.items) + len(self._inflight) >= att.MAX_FILES:
                self._fail(name, "too_many_files")
            elif path in self._inflight:
                self._fail(name, "already_attached")
            else:
                self._inflight.add(path)
                self.stage_requested.emit(path)
        self._render()

    def on_staged(self, path: str, meta: dict) -> None:
        self._inflight.discard(path)
        sha = meta["sha256"]
        if any(a["sha256"] == sha for a in self.items):
            # No se descarta: la copia congelada es la misma que ya usa el otro.
            self._fail(meta["name"], "already_attached")
        elif len(self.items) >= att.MAX_FILES:
            self.discard_requested.emit(sha)
            self._fail(meta["name"], "too_many_files")
        elif self._sum() + meta["size"] > att.MAX_TOTAL_BYTES:
            self.discard_requested.emit(sha)
            self._fail(meta["name"], "total_too_large")
        else:
            self.items.append(dict(meta))
        self._render()

    def on_failed(self, path: str, code: str) -> None:
        self._inflight.discard(path)
        self._fail(os.path.basename(path), code)
        self._render()

    def _fail(self, name: str, code: str) -> None:
        self._errors.append(f"{name}: {attachment_error(code)}")

    # ------------------------------------------------------------ quitar
    def remove(self, sha: str) -> None:
        self.items = [a for a in self.items if a["sha256"] != sha]
        self._errors = []
        self.discard_requested.emit(sha)
        self._render()

    def clear(self, discard: bool = True) -> None:
        """Correo nuevo: se vacía la lista y se descartan las copias."""
        old, self.items = self.items, []
        self._inflight.clear()
        self._errors = []
        if discard:
            for a in old:
                self.discard_requested.emit(a["sha256"])
        self._render()

    # ------------------------------------------------------------ dibujo
    def _render(self) -> None:
        while self.rows.count():
            item = self.rows.takeAt(0)
            lay = item.layout()
            widgets = []
            if lay is not None:
                while lay.count():
                    widgets.append(lay.takeAt(0).widget())
                lay.deleteLater()
            else:
                widgets.append(item.widget())
            for w in widgets:
                if w is not None:
                    w.hide()
                    w.setParent(None)       # ya no cuenta como hijo mientras se libera
                    w.deleteLater()
        for a in self.items:
            r = QHBoxLayout()
            r.setContentsMargins(0, 0, 0, 0)
            name = label(a["name"], wrap=True)
            name.setMaximumWidth(420)
            r.addWidget(name)
            r.addWidget(label(f"{human_size(a['size'])} · {a['type'].upper()}", "note"))
            btn = QPushButton(t("Quitar"))
            btn.setProperty("variant", "quiet")
            btn.setAutoDefault(False)
            btn.setAccessibleName(t("Quitar {name}", name=a["name"]))
            btn.clicked.connect(lambda _=False, s=a["sha256"]: self.remove(s))
            r.addWidget(btn)
            r.addStretch(1)
            self.rows.addLayout(r)
        if self._inflight:
            self.rows.addWidget(label(t("Preparando…"), "note"))
        if self.items:
            self.total.setText(t("{size} de {mb} MB", size=human_size(self._sum()), mb=MAX_MB))
        else:
            self.total.setText("")
        self.error.setText("\n".join(self._errors))
        self.error.setVisible(bool(self._errors))
