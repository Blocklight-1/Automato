"""Pantalla "Ajustes".

Diseño: una sola columna, sin tarjetas. Cada apartado es un título y una
frase que dice qué controla, y debajo sus controles. Un único botón principal
("Guardar enlaces"): es el único cambio de seguridad y reinicia Automato.
"""
from __future__ import annotations

import subprocess
import threading

from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QFrame, QHBoxLayout, QLineEdit,
                               QPushButton, QRadioButton, QScrollArea, QVBoxLayout, QWidget)

from core import paths
from gui.settings import Settings, SettingsError
from gui.widgets import label

CREATE_NEW_CONSOLE = 0x00000010
COLUMN = 680   # ancho máximo del texto (unos 80-90 caracteres)

VIA_OPTIONS = (
    ("gmail_web", "Gmail en el navegador",
     "Predeterminado. Google no documenta oficialmente este enlace."),
    ("outlook_web", "Outlook en el navegador",
     "Para cuentas de Microsoft 365. Microsoft no documenta oficialmente este enlace."),
    ("mailto", "Tu programa de correo",
     "Outlook, Thunderbird o el que tengas como predeterminado en Windows. Usa el "
     "estándar mailto."),
)

CHAIN_NAMES = {"supervisor": "Supervisor", "bridge": "Revisión", "connector": "Conector",
               "gateway": "Salida a internet", "config": "Configuración"}


class _AuditSignals(QObject):
    done = Signal(object)


class _Scroll(QScrollArea):
    """QScrollArea no tiene en cuenta la altura de los textos que se parten en
    varias líneas (heightForWidth) y los recorta. Aquí el contenido se
    dimensiona a mano: ancho del visor y la altura que pida ese ancho."""

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.relayout()

    def setWidget(self, widget):
        super().setWidget(widget)
        widget.installEventFilter(self)

    def eventFilter(self, obj, event):
        # Cualquier cambio de contenido o de estilo (fuentes) pide un nuevo
        # reparto: se recalcula la altura en el siguiente ciclo.
        if obj is self.widget() and event.type() == QEvent.LayoutRequest:
            QTimer.singleShot(0, self.relayout)
        return super().eventFilter(obj, event)

    def relayout(self) -> None:
        w = self.widget()
        if w is None:
            return
        width = self.viewport().width()
        lay = w.layout()
        # Columna de lectura de como mucho COLUMN px: margen derecho variable.
        m = lay.contentsMargins()
        lay.setContentsMargins(m.left(), m.top(), max(44, width - m.left() - COLUMN), m.bottom())
        lay.invalidate()   # descarta alturas en caché (texto o fuente cambiados)
        lay.activate()
        height = max(lay.heightForWidth(width) if lay.hasHeightForWidth() else
                     lay.sizeHint().height(), self.viewport().height())
        w.resize(width, height)


class SettingsPage(QWidget):
    links_changed = Signal(str)      # la app reinicia los procesos

    def __init__(self, settings: Settings, tokens: dict, verify=None, open_terminal=None):
        super().__init__()
        self.settings = settings
        self.verify = verify            # función que devuelve las filas de auditoría
        self.open_terminal = open_terminal or self._open_terminal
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
        self.v.addWidget(label("Ajustes", "h1"))
        lead = label("Cómo trabaja Automato. Los cambios de seguridad quedan apuntados en el "
                     "registro y Automato se reinicia en unos segundos para aplicarlos.",
                     "lead", wrap=True)
        self.v.addWidget(lead)
        self.notice = label("", "info", wrap=True)
        self.notice.hide()
        self.v.addWidget(self.notice)
        self.error = label("", "banner", wrap=True)
        self.error.hide()
        self.v.addWidget(self.error)
        self._build_delivery()
        self._build_links()
        self._build_attachments()
        self._build_audit()
        self._build_advanced()
        self.v.addStretch(1)
        self.audit_signals = _AuditSignals()
        self.audit_signals.done.connect(self._show_audit)
        self.reload()

    # ------------------------------------------------------------ montaje
    def _section(self, title: str, text: str) -> None:
        self.v.addSpacing(22)
        self.v.addWidget(label(title, "h2"))
        t = label(text, "muted", wrap=True)
        self.v.addWidget(t)
        self.v.addSpacing(4)

    def _option(self, widget: QWidget, note: str) -> None:
        self.v.addWidget(widget)
        n = label(note, "note", wrap=True)
        n.setContentsMargins(28, 0, 0, 4)
        self.v.addWidget(n)

    def _build_delivery(self) -> None:
        self._section("Dónde se abre el correo aprobado",
                      "Después de aprobarlo, Automato lo abre ya preparado y tú pulsas "
                      "Enviar. El texto queda en el historial del navegador.")
        self.via_group = QButtonGroup(self)
        self.via_buttons = {}
        for key, title, note in VIA_OPTIONS:
            r = QRadioButton(title)
            r.setProperty("via", key)
            self.via_group.addButton(r)
            self.via_buttons[key] = r
            self._option(r, note)
        self.via_group.buttonClicked.connect(self._save_via)

    def _build_links(self) -> None:
        self._section("Enlaces en el texto del correo",
                      "Bloqueados por defecto. Un enlace inventado o colado en el texto de la "
                      "IA es la forma más habitual de engaño (phishing).")
        self.user_links = QCheckBox("Permitir enlaces en los correos que escribes tú")
        self._option(self.user_links, "Cualquier dirección que empiece por https://.")
        self.ai_links = QCheckBox("Permitir enlaces en los correos de la IA")
        self._option(self.ai_links, "Solo a los dominios de la lista de abajo.")
        row = QHBoxLayout()
        row.setContentsMargins(28, 2, 0, 0)
        self.domains = QLineEdit()
        self.domains.setPlaceholderText("miempresa.es, proveedor.com")
        self.domains.setAccessibleName("Dominios permitidos para la IA")
        row.addWidget(label("Dominios", "key"))
        row.addWidget(self.domains, 1)
        row.addStretch(1)
        self.v.addLayout(row)
        self.save_links_btn = QPushButton("Guardar enlaces")
        self.save_links_btn.clicked.connect(self._save_links)
        brow = QHBoxLayout()
        brow.setContentsMargins(0, 10, 0, 0)
        brow.addWidget(self.save_links_btn)
        brow.addStretch(1)
        self.v.addLayout(brow)

    def _build_attachments(self) -> None:
        self._section("Archivos adjuntos",
                      "Ni Gmail ni Outlook en el navegador, ni el programa de correo, admiten "
                      "adjuntos desde un enlace.")
        self.attachments = QCheckBox("Permitir adjuntos")
        self.attachments.setEnabled(False)
        self._option(self.attachments, "Llegará con la conexión a Gmail (Fase 4). Mientras "
                     "tanto, adjunta el archivo en Gmail antes de pulsar Enviar.")

    def _build_audit(self) -> None:
        self._section("Registro de seguridad",
                      "Automato apunta lo que ocurre, sin el contenido de tus correos, en "
                      "registros encadenados. Comprobarlos detecta si alguien los ha "
                      "modificado.")
        self.audit_btn = QPushButton("Comprobar registros")
        self.audit_btn.setProperty("variant", "quiet")
        self.audit_btn.clicked.connect(self._check_audit)
        row = QHBoxLayout()
        row.addWidget(self.audit_btn)
        row.addStretch(1)
        self.v.addLayout(row)
        self.audit_result = label("", wrap=True)
        self.audit_result.hide()
        self.v.addWidget(self.audit_result)

    def _build_advanced(self) -> None:
        self._section("Avanzado", "Para diagnóstico. No hace falta para el uso normal.")
        self.show_adv = QCheckBox("Mostrar opciones avanzadas")
        self.show_adv.toggled.connect(self._toggle_advanced)
        self.v.addWidget(self.show_adv)
        self.adv = QWidget()
        av = QVBoxLayout(self.adv)
        av.setContentsMargins(28, 6, 0, 0)
        av.setSpacing(6)
        av.addWidget(label("Terminal de comandos", "h3"))
        t = label("Abre PowerShell en la carpeta de Automato para usar los comandos, por "
                  "ejemplo python -I main.py --selfcheck. Los comandos arrancan sus propios "
                  "procesos: mejor con la ventana de Automato cerrada.", "muted", wrap=True)
        av.addWidget(t)
        self.term_btn = QPushButton("Abrir terminal")
        self.term_btn.setProperty("variant", "quiet")
        self.term_btn.clicked.connect(lambda: self.open_terminal())
        r = QHBoxLayout()
        r.addWidget(self.term_btn)
        r.addStretch(1)
        av.addLayout(r)
        self.v.addWidget(self.adv)

    # ------------------------------------------------------------ datos
    def reload(self) -> None:
        ui = self.settings.ui()
        self.via_buttons[ui["delivery"]].setChecked(True)
        self.show_adv.blockSignals(True)
        self.show_adv.setChecked(ui["show_advanced"])
        self.show_adv.blockSignals(False)
        self.adv.setVisible(ui["show_advanced"])
        try:
            links = self.settings.links()
        except Exception as e:  # noqa: BLE001 - política ilegible
            self.fail(f"No se pudo leer la política de seguridad ({e}).")
            return
        self.user_links.setChecked(links["allow_user_links"])
        self.ai_links.setChecked(links["allow_ai_links"])
        self.domains.setText(", ".join(links["allowed_domains"]))

    def say(self, text: str) -> None:
        self.error.hide()
        self.notice.setText(text)
        self.notice.show()
        self._relayout()

    def fail(self, text: str) -> None:
        self.notice.hide()
        self.error.setText(text)
        self.error.show()
        self._relayout()

    def _relayout(self) -> None:
        # Tras mostrar u ocultar algo, recalcular la altura del contenido.
        QTimer.singleShot(0, self.scroll.relayout)

    # ------------------------------------------------------------ acciones
    def _save_via(self, button) -> None:
        via = button.property("via")
        try:
            self.settings.set_ui(delivery=via)
        except SettingsError as e:
            self.fail(str(e))
            return
        title = dict((k, t) for k, t, _ in VIA_OPTIONS)[via]
        self.say(f"A partir de ahora, los correos aprobados se abren en {title.lower()}.")

    def _save_links(self) -> None:
        try:
            domains = self.settings.parse_domains(self.domains.text())
            changed = self.settings.set_links(allow_user_links=self.user_links.isChecked(),
                                              allow_ai_links=self.ai_links.isChecked(),
                                              allowed_domains=domains)
        except SettingsError as e:
            self.fail(str(e))
            return
        self.reload()
        if not changed:
            self.say("No había cambios que guardar.")
            return
        self.say("Enlaces guardados. Automato se reinicia para aplicarlos.")
        self.links_changed.emit("links")

    def _toggle_advanced(self, on: bool) -> None:
        self.adv.setVisible(on)
        self._relayout()
        try:
            self.settings.set_ui(show_advanced=on)
        except SettingsError as e:
            self.fail(str(e))

    def _check_audit(self) -> None:
        if self.verify is None:
            return
        self.audit_btn.setEnabled(False)
        self.audit_result.setText("Comprobando…")
        self.audit_result.show()
        self._relayout()

        def work():
            try:
                rows = self.verify()
            except Exception as e:  # noqa: BLE001
                rows = e
            self.audit_signals.done.emit(rows)
        threading.Thread(target=work, daemon=True).start()

    def _show_audit(self, rows) -> None:
        self.audit_btn.setEnabled(True)
        if isinstance(rows, Exception):
            self.audit_result.setText(f"No se pudo comprobar ({rows.__class__.__name__}).")
            return
        if rows is None:
            self.audit_result.setText("Aún no hay registros.")
            return
        lines, bad = [], False
        for r in rows:
            name = CHAIN_NAMES.get(r["chain"], r["chain"])
            if r["status"] == "ok":
                lines.append(f"{name}: correcto ({r['count']} entradas)")
            elif r["status"] == "missing":
                lines.append(f"{name}: todavía sin registro")
            else:
                bad = True
                lines.append(f"{name}: MODIFICADO O DAÑADO ({r['error']})")
        head = ("Atención: algún registro no cuadra. Puede que alguien lo haya modificado."
                if bad else "Todos los registros están íntegros.")
        self.audit_result.setProperty("role", "banner" if bad else "")
        self.audit_result.style().unpolish(self.audit_result)
        self.audit_result.style().polish(self.audit_result)
        self.audit_result.setText(head + "\n" + "\n".join(lines))
        self._relayout()

    @staticmethod
    def _open_terminal() -> None:
        subprocess.Popen(["powershell.exe", "-NoExit"], cwd=str(paths.CODE_ROOT),
                         creationflags=CREATE_NEW_CONSOLE, close_fds=True)
