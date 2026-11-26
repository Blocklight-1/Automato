"""Pantalla "Escribir correo": el usuario redacta el correo sin IA.

Diseño: la misma hoja que el borrador de la IA, pero editable. Así se ve que
es la misma pieza y que pasa por el mismo camino: al pulsar "Revisar y
aprobar", el Bridge lo valida igual que una propuesta de la IA y después se
aprueba en la misma pantalla de revisión (hereda de TaskPage).
"""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (QFormLayout, QFrame, QHBoxLayout, QLineEdit, QPushButton,
                               QVBoxLayout, QWidget)

from gui.attachments_box import BUSY_TEXT
from gui.task_page import TaskPage, _sheet_text
from gui.widgets import label

MAX_SUBJECT = 200
MAX_BODY = 20000


class ManualPage(TaskPage):
    manual_submit = Signal(str, str, str)    # para, asunto, cuerpo

    TITLE = "Escribir un correo"
    REVIEW_TITLE = "Revisa tu correo"
    REVIEW_LEAD = ("Así se entregará, después de las comprobaciones de seguridad. Si lo "
                   "apruebas, Automato lo firma y nadie puede cambiarlo después.")
    REVIEW_TITLE_SEND = "Revisa tu correo antes de enviarlo"
    REVIEW_LEAD_SEND = ("Así se enviará, después de las comprobaciones de seguridad. Si lo "
                        "apruebas, Automato lo firma y nadie puede cambiarlo después.")
    REVIEW_TITLE_AUTO = "Tu correo se enviará automáticamente"
    AGAIN = "Escribir otro correo"
    BACK = "Volver a mi correo"
    ASKED = "Tu correo"
    TAG = "manual"
    ATTACH_NOTE = ""

    def __init__(self, tokens: dict, settings=None):
        super().__init__(lambda: (None, 0), tokens, settings)
        self.working_head.setText("Automato está comprobando tu correo")

    def _build_compose(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)
        lead = label("Escríbelo tú, sin IA. Pasará por las mismas comprobaciones de "
                     "seguridad y necesitará tu aprobación, igual que un correo de la IA. "
                     "Por ahora no admite enlaces.", "lead", wrap=True)
        lead.setMaximumWidth(640)
        v.addWidget(lead)
        self.error = label("", "banner", wrap=True)
        self.error.setMaximumWidth(760)
        self.error.hide()
        v.addWidget(self.error)
        self.compose_sheet = QFrame()
        self.compose_sheet.setObjectName("sheet")
        self.compose_sheet.setMaximumWidth(760)
        sv = QVBoxLayout(self.compose_sheet)
        sv.setContentsMargins(26, 18, 26, 14)
        sv.setSpacing(6)
        head = QFormLayout()
        head.setHorizontalSpacing(18)
        head.setVerticalSpacing(8)
        self.m_to = QLineEdit()
        self.m_to.setObjectName("sheetfield")
        self.m_to.setPlaceholderText("ana@empresa.es")
        self.m_to.setAccessibleName("Destinatario")
        self.m_to.setMaxLength(254)
        self.m_subject = QLineEdit()
        self.m_subject.setObjectName("sheetfield")
        self.m_subject.setPlaceholderText("De qué trata")
        self.m_subject.setAccessibleName("Asunto")
        self.m_subject.setMaxLength(MAX_SUBJECT)
        head.addRow(label("Para", "key"), self.m_to)
        head.addRow(label("Asunto", "key"), self.m_subject)
        sv.addLayout(head)
        rule = QFrame()
        rule.setObjectName("rule")
        rule.setFixedHeight(1)
        sv.addSpacing(4)
        sv.addWidget(rule)
        sv.addSpacing(2)
        self.m_body = _sheet_text(read_only=False)
        self.m_body.setObjectName("sheetbody")
        self.m_body.setPlaceholderText("Hola, Ana:\n\n...")
        self.m_body.setAccessibleName("Texto del correo")
        self.m_body.setMinimumHeight(220)
        sv.addWidget(self.m_body, 1)
        v.addWidget(self.compose_sheet, 1)
        v.addWidget(self._make_attachments())
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        self.send_btn = QPushButton("Revisar y aprobar")
        self.send_btn.clicked.connect(self._send)
        row.addWidget(self.send_btn)
        row.addStretch(1)
        self.count = label("", "note")
        row.addWidget(self.count)
        holder = QWidget()
        holder.setMaximumWidth(760)
        holder.setLayout(row)
        v.addWidget(holder)
        # TaskPage usa self.task y self.who; aquí no hay petición a la IA.
        self.task = self.m_body
        self.who = label("")
        for f in (self.m_to, self.m_subject):
            f.textChanged.connect(self._on_task_changed)
        self.m_body.textChanged.connect(self._on_task_changed)
        return w

    def refresh_info(self) -> None:
        self.att_box.refresh()
        self._on_task_changed()

    def show_compose(self, keep_text: bool = True, error: str | None = None) -> None:
        if not keep_text:
            self.m_to.clear()
            self.m_subject.clear()
        super().show_compose(keep_text=keep_text, error=error)
        self.m_to.setFocus()

    def _on_task_changed(self) -> None:
        n = len(self.m_body.toPlainText())
        self.count.setText(f"{n} de {MAX_BODY} caracteres")
        ready = all(x.strip() for x in (self.m_to.text(), self.m_subject.text(),
                                        self.m_body.toPlainText()))
        self.send_btn.setEnabled(ready and n <= MAX_BODY)

    def _send(self) -> None:
        to, subject = self.m_to.text().strip(), self.m_subject.text().strip()
        body = self.m_body.toPlainText()
        if not (to and subject and body.strip()):
            self.show_compose(error="Rellena el destinatario, el asunto y el texto.")
            return
        if self.att_box.busy():
            self.show_compose(error=BUSY_TEXT)
            return
        self.wait_max = 20
        self.show_working("Para: " + to + "\nAsunto: " + subject)
        self.manual_submit.emit(to, subject, body)

    def on_task_done(self, kind: str, body: dict) -> None:
        if kind == "pending_added" and body.get("origin") != "manual":
            return      # una propuesta de la IA no se muestra aquí
        super().on_task_done(kind, body)
