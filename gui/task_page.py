"""Pantalla "Pedir a la IA": petición, espera, revisión con aprobación y resultado.

Diseño: el borrador se presenta como una hoja (Para, Asunto, cuerpo) y, a su
lado, la columna "Lo que apruebas" con la operación, el destinatario, la
huella del contenido y la caducidad. El botón de aprobar empieza bloqueado
unos segundos (contra el clic accidental) y nunca es el botón por defecto.

SEGURIDAD: todo lo que escribe la IA se muestra en texto plano
(QPlainTextEdit de solo lectura y etiquetas Qt.PlainText).
"""
from __future__ import annotations

import time

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFont, QTextOption
from PySide6.QtWidgets import (QFormLayout, QFrame, QHBoxLayout, QPlainTextEdit, QPushButton,
                               QStackedWidget, QVBoxLayout, QWidget)

from core import compose_links
from gui import theme
from gui.widgets import label

APPROVE_DELAY = 3          # segundos con el botón de aprobar bloqueado
MAX_TASK_CHARS = 8000      # igual que config/defaults.json (el Bridge lo vuelve a comprobar)

OPERATIONS = {"gmail.create_draft": "Crear un borrador en Gmail. No se envía nada."}


def describe(p: dict) -> str:
    """Qué hará exactamente la aprobación, en palabras del usuario."""
    if p["operation"] == "mail.open_compose":
        via = p["args"].get("via", "")
        text = (f"Abrir el correo en {compose_links.LABELS.get(via, via)} para que lo "
                "revises y pulses Enviar. Automato no lo envía.")
        if via in compose_links.UNDOCUMENTED:
            text += (" Este enlace no está documentado oficialmente; si deja de funcionar, "
                     "elige otra opción en Ajustes.")
        return text
    return OPERATIONS.get(p["operation"], p["operation"])

TASK_ERRORS = {
    "provider:timeout": "El modelo no respondió a tiempo. Si razona antes de contestar, "
                        "súbele el tiempo en Proveedores de IA, en Respuestas.",
    "provider:max_tokens_reached": "El modelo se quedó sin tokens antes de terminar. Súbelos "
                                   "en Proveedores de IA, en Respuestas.",
    "provider:empty_content": "El modelo respondió sin texto. Prueba otra vez u otro modelo.",
    "provider:content_filtered": "El filtro de contenido del proveedor bloqueó la respuesta.",
    "provider:rate_limited": "El proveedor está limitando las peticiones. Espera un momento.",
    "provider:unauthorized": "El proveedor rechaza la clave. Cámbiala en Proveedores de IA.",
    "provider:connection_failed": "No se pudo conectar con el proveedor. Revisa tu conexión.",
    "rate_limited_minute": "Has llegado al límite de peticiones por minuto. Espera un poco.",
    "rate_limited_day": "Has llegado al límite de peticiones de hoy (Proveedores de IA).",
    "model_output_invalid": "El modelo no devolvió un borrador con el formato esperado. "
                            "Prueba otra vez u otro modelo.",
    "no_recipient": "Tu texto no incluye la dirección de correo del destinatario. "
                    "Escríbela, por ejemplo ana@empresa.es.",
    "recipient_not_in_task": "La IA propuso un destinatario que no aparece en tu texto. Por "
                             "seguridad se ha descartado.",
    "link_not_allowed": "El texto contiene un enlace y los enlaces están bloqueados.",
    "link_scheme_not_allowed": "El texto contiene un enlace y los enlaces están bloqueados.",
    "invisible_char": "El texto contiene caracteres invisibles, que están bloqueados.",
    "daily_limit_reached": "Has llegado al número máximo de borradores de hoy.",
    "too_many_pending": "Hay demasiadas propuestas esperando tu decisión.",
    "too_many_proposals": "La IA hizo demasiados intentos con esta petición.",
    "task_too_long": f"La petición es demasiado larga (máximo {MAX_TASK_CHARS} caracteres).",
    "worker_unavailable": "La IA no está disponible ahora mismo. Mira el estado en Inicio.",
    "worker_stopped": "La IA se detuvo mientras redactaba. Prueba otra vez.",
    "no_provider_configured": "No hay ninguna IA elegida. Configúrala en Proveedores de IA.",
    "api_key_missing": "Falta la clave del proveedor. Guárdala en Proveedores de IA.",
    "timeout": "La IA no terminó a tiempo. Prueba otra vez.",
    "bad_email": "La dirección del destinatario no es válida. Escribe una sola dirección, "
                 "como ana@empresa.es.",
    "recipient_blocked": "Ese dominio está bloqueado en las reglas de seguridad.",
    "recipient_not_allowed": "Ese dominio no está entre los permitidos en las reglas de "
                             "seguridad.",
    "empty_text": "El asunto y el texto no pueden estar vacíos.",
    "forbidden_char": "Hay caracteres no permitidos (de control). Quítalos y vuelve a probar.",
    "newline_not_allowed": "El destinatario y el asunto deben ir en una sola línea.",
    "bad_length": "Algún campo es demasiado largo o demasiado corto.",
    "code_detected": "El texto contiene algo que parece código (HTML, scripts u órdenes) y "
                     "está bloqueado.",
    "manual_timeout": "Automato no respondió a tiempo al comprobar el correo. Prueba otra vez.",
    "too_long_for_link": "El correo es demasiado largo para abrirlo con un enlace. Acórtalo.",
    "bad_delivery": "La opción para abrir el correo no es válida. Revísala en Ajustes.",
}

WARNINGS = {
    "possible_prompt_injection": "El texto contiene frases típicas para manipular a la IA "
                                 "(\"ignora las instrucciones\", \"ya aprobado\"...). Léelo con "
                                 "atención.",
    "mixed_scripts": "Hay palabras que mezclan alfabetos distintos: podrían imitar a otras.",
    "placeholders_to_fill": "Hay datos entre corchetes, como [TU NOMBRE], que tendrás que "
                            "rellenar antes de enviar el correo.",
    "connector_unavailable": "La conexión con Gmail no está disponible ahora mismo.",
    "too_long_for_link": "Este correo es demasiado largo para abrirlo con un enlace (unos "
                         "2 000 caracteres una vez codificado). No se puede aprobar así: "
                         "acórtalo y vuelve a intentarlo.",
}

BLOCKING = frozenset({"too_long_for_link"})


def explain(code: str) -> str:
    code = str(code)
    if code in TASK_ERRORS:
        return TASK_ERRORS[code]
    base = code.split("@")[0]
    if base.startswith("code_detected"):
        return TASK_ERRORS["code_detected"]
    base = base.split(":")[-1]
    return TASK_ERRORS.get(base, f"No se ha podido preparar (motivo: {code}).")


def _sheet_text(read_only: bool = True) -> QPlainTextEdit:
    t = QPlainTextEdit()
    t.setReadOnly(read_only)
    t.setFrameShape(QFrame.NoFrame)
    t.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
    t.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
    t.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    return t


class TaskPage(QWidget):
    submit = Signal(str)          # texto de la tarea
    approve = Signal(str)         # proposal_id
    reject = Signal(str)          # proposal_id

    TITLE = "Pedir un correo a la IA"
    REVIEW_TITLE = "Revisa el borrador"
    REVIEW_LEAD = ("Lee el borrador. Si lo apruebas, Automato lo firma y lo entrega tal cual: "
                   "nadie puede cambiarlo después.")
    AGAIN = "Pedir otro correo"
    ASKED = "Tu petición"
    BACK = "Volver a mi petición"

    def __init__(self, info, tokens: dict):
        """`info()` devuelve (texto del proveedor activo o None, espera máxima en s)."""
        super().__init__()
        self.info, self.tokens = info, tokens
        self.proposal: dict | None = None
        self.started_at = 0.0
        self.wait_max = 0
        v = QVBoxLayout(self)
        v.setContentsMargins(44, 34, 44, 30)
        v.setSpacing(10)
        self.title = label(self.TITLE, "h1")
        self.awaiting: str | None = None
        self.blocked = False
        self.approve_text = "Aprobar borrador"
        self.last_via: str | None = None
        v.addWidget(self.title)
        self.stack = QStackedWidget()
        v.addWidget(self.stack, 1)
        self.stack.addWidget(self._build_compose())
        self.stack.addWidget(self._build_working())
        self.stack.addWidget(self._build_review())
        self.stack.addWidget(self._build_done())
        self.tick = QTimer(self)
        self.tick.setInterval(250)
        self.tick.timeout.connect(self._on_tick)
        self.apply_tokens(tokens)
        self.show_compose()

    # ------------------------------------------------------------ montaje
    def _build_compose(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)
        lead = label("Describe qué necesitas y para quién. Escribe tú la dirección del "
                     "destinatario: la IA solo puede usar direcciones que aparezcan en tu "
                     "texto.", "lead", wrap=True)
        lead.setMaximumWidth(640)
        v.addWidget(lead)
        self.error = label("", "banner", wrap=True)
        self.error.setMaximumWidth(720)
        self.error.hide()
        v.addWidget(self.error)
        self.task = QPlainTextEdit()
        self.task.setPlaceholderText(
            "Por ejemplo: Escribe a ana.garcia@empresa.es para pedirle el presupuesto de la "
            "reforma del local antes del viernes. Tono cordial.")
        self.task.setAccessibleName("Petición para la IA")
        self.task.setMaximumWidth(760)
        self.task.setMinimumHeight(180)
        self.task.setMaximumHeight(300)
        self.task.textChanged.connect(self._on_task_changed)
        v.addWidget(self.task)
        row = QHBoxLayout()
        self.count = label("", "note")
        row.addWidget(self.count)
        row.addStretch(1)
        self.who = label("", "note")
        row.addWidget(self.who)
        w2 = QWidget()
        w2.setMaximumWidth(760)
        w2.setLayout(row)
        v.addWidget(w2)
        brow = QHBoxLayout()
        self.send_btn = QPushButton("Pedir borrador")
        self.send_btn.clicked.connect(self._send)
        brow.addWidget(self.send_btn)
        brow.addStretch(1)
        v.addLayout(brow)
        v.addStretch(1)
        return w

    def _build_working(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 8, 0, 0)
        v.setSpacing(8)
        self.working_head = label("La IA está redactando", "h2")
        v.addWidget(self.working_head)
        self.elapsed = label("", "muted")
        v.addWidget(self.elapsed)
        v.addSpacing(14)
        v.addWidget(label(self.ASKED, "h3"))
        self.asked = label("", "muted", wrap=True)
        self.asked.setMaximumWidth(640)
        v.addWidget(self.asked)
        v.addStretch(1)
        return w

    def _build_review(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)
        self.review_lead = label(self.REVIEW_LEAD, "lead", wrap=True)
        self.review_lead.setMaximumWidth(640)
        v.addWidget(self.review_lead)
        self.warn = label("", "warnbox", wrap=True)
        self.warn.setMaximumWidth(760)
        v.addWidget(self.warn)
        body = QHBoxLayout()
        body.setSpacing(26)
        # --- la hoja
        self.sheet = QFrame()
        self.sheet.setObjectName("sheet")
        sv = QVBoxLayout(self.sheet)
        sv.setContentsMargins(26, 20, 26, 16)
        sv.setSpacing(6)
        head = QFormLayout()
        head.setHorizontalSpacing(18)
        head.setVerticalSpacing(6)
        self.s_to = label("")
        self.s_subject = label("", wrap=True)
        self.s_subject.setProperty("role", "subject")
        head.addRow(label("Para", "key"), self.s_to)
        head.addRow(label("Asunto", "key"), self.s_subject)
        sv.addLayout(head)
        rule = QFrame()
        rule.setObjectName("rule")
        rule.setFixedHeight(1)
        sv.addSpacing(6)
        sv.addWidget(rule)
        sv.addSpacing(4)
        self.s_body = _sheet_text()
        self.s_body.setObjectName("sheetbody")
        self.s_body.setAccessibleName("Cuerpo del borrador")
        sv.addWidget(self.s_body, 1)
        body.addWidget(self.sheet, 1)
        # --- lo que apruebas
        side = QWidget()
        side.setFixedWidth(250)
        cv = QVBoxLayout(side)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(6)
        cv.addWidget(label("Lo que apruebas", "h3"))
        self.a_op = label("", wrap=True)
        cv.addWidget(self.a_op)
        cv.addSpacing(6)
        cv.addWidget(label("Destinatario", "key"))
        self.a_to = label("", wrap=True)
        cv.addWidget(self.a_to)
        cv.addSpacing(6)
        cv.addWidget(label("Lo escribió", "key"))
        self.a_origin = label("")
        cv.addWidget(self.a_origin)
        cv.addSpacing(6)
        cv.addWidget(label("Huella del contenido", "key"))
        self.a_sha = label("")
        cv.addWidget(self.a_sha)
        self.a_sha_note = label("Identifica este texto exacto. Si cambiara una sola letra, "
                                "la aprobación dejaría de valer.", "note", wrap=True)
        cv.addWidget(self.a_sha_note)
        cv.addSpacing(6)
        self.a_expires = label("", "muted", wrap=True)
        cv.addWidget(self.a_expires)
        cv.addSpacing(12)
        self.approve_btn = QPushButton("Aprobar borrador")
        self.approve_btn.setAutoDefault(False)
        self.approve_btn.setDefault(False)
        self.approve_btn.clicked.connect(self._approve)
        cv.addWidget(self.approve_btn)
        self.reject_btn = QPushButton("Rechazar")
        self.reject_btn.setProperty("variant", "quiet")
        self.reject_btn.setAutoDefault(False)
        self.reject_btn.clicked.connect(self._reject)
        cv.addWidget(self.reject_btn)
        cv.addStretch(1)
        body.addWidget(side)
        v.addLayout(body, 1)
        return w

    def _build_done(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 8, 0, 0)
        v.setSpacing(8)
        self.done_head = label("", "h2")
        v.addWidget(self.done_head)
        self.done_text = label("", "lead", wrap=True)
        self.done_text.setMaximumWidth(640)
        v.addWidget(self.done_text)
        v.addSpacing(12)
        row = QHBoxLayout()
        again = QPushButton(self.AGAIN)
        again.clicked.connect(lambda: self.show_compose(keep_text=False))
        self.retry_btn = QPushButton(self.BACK)
        self.retry_btn.setProperty("variant", "quiet")
        self.retry_btn.clicked.connect(lambda: self.show_compose(keep_text=True))
        row.addWidget(again)
        row.addWidget(self.retry_btn)
        row.addStretch(1)
        v.addLayout(row)
        v.addStretch(1)
        return w

    def apply_tokens(self, tokens: dict) -> None:
        self.tokens = tokens
        body_font = QFont(theme.TEXT_FONT)
        body_font.setPointSizeF(10.5)
        self.s_body.setFont(body_font)
        self.setStyleSheet(theme.TASK_QSS.format(**tokens))

    # ------------------------------------------------------------ estados
    def show_compose(self, keep_text: bool = True, error: str | None = None) -> None:
        self.tick.stop()
        self.proposal = None
        if not keep_text:
            self.task.clear()
        self.title.setText(self.TITLE)
        self.error.setText(error or "")
        self.error.setVisible(bool(error))
        self.refresh_info()
        self.stack.setCurrentIndex(0)
        self.task.setFocus()

    def refresh_info(self) -> None:
        who, wait = self.info()
        self.wait_max = wait
        if who:
            self.who.setText(f"Redacta {who}. Espera máxima: {self._fmt(wait)}.")
        else:
            self.who.setText("No hay ninguna IA elegida: configúrala en Proveedores de IA.")
        self._on_task_changed()

    def show_working(self, text: str) -> None:
        self.title.setText(self.TITLE)
        self.asked.setText(text)
        self.started_at = time.monotonic()
        self.stack.setCurrentIndex(1)
        self._on_tick()
        self.tick.start()

    def show_proposal(self, p: dict) -> None:
        self.proposal = p
        args = p["args"]
        self.title.setText(self.REVIEW_TITLE)
        warns = [WARNINGS.get(w, w) for w in p.get("warnings", [])]
        self.warn.setText("\n".join(warns))
        self.warn.setVisible(bool(warns))
        self.s_to.setText(args["to"])
        self.s_subject.setText(args["subject"])
        self.s_body.setPlainText(args["body"])
        self.a_op.setText(describe(p))
        self.blocked = bool(BLOCKING & set(p.get("warnings", [])))
        self.approve_text = ("Aprobar y abrir" if p["operation"] == "mail.open_compose"
                             else "Aprobar borrador")
        self.a_to.setText(args["to"])
        self.a_origin.setText("Tú" if args.get("origin") == "user" else "La IA")
        self.a_sha.setText(p["sha256"][:16])
        self.approve_btn.setEnabled(False)
        self.reject_btn.setEnabled(True)
        self.unlock_at = time.monotonic() + APPROVE_DELAY
        self.stack.setCurrentIndex(2)
        self.s_body.verticalScrollBar().setValue(0)
        self._on_tick()
        self.tick.start()

    def show_done(self, head: str, text: str, *, retry: bool = False) -> None:
        self.tick.stop()
        self.proposal = None
        self.title.setText(self.TITLE)
        self.done_head.setText(head)
        self.done_text.setText(text)
        self.retry_btn.setVisible(retry)
        self.stack.setCurrentIndex(3)

    # ------------------------------------------------------------ resultados
    def on_task_done(self, kind: str, body: dict) -> None:
        if kind == "pending_added":
            self.show_proposal(body)
        else:
            self.show_compose(keep_text=True, error=explain(body.get("code", kind)))

    def on_approval_done(self, kind: str, body: dict) -> None:
        # La señal es común a varias pantallas: solo responde la que aprobó.
        if self.awaiting is None or body.get("proposal_id") != self.awaiting:
            return
        self.awaiting = None
        if kind == "executed" and body.get("ok") and body.get("code") == "opened":
            where = compose_links.LABELS.get(self.last_via or "", "tu correo")
            self.show_done(f"Abierto en {where}",
                           "Revísalo allí y pulsa Enviar cuando quieras. Automato no lo ha "
                           "enviado. El texto queda en el historial del navegador.")
        elif kind == "executed" and body.get("ok"):
            self.show_done("Borrador creado", "Está en tus borradores de Gmail. Revísalo allí "
                           "antes de enviarlo.")
        elif kind == "executed" and body.get("code") == "not_implemented":
            self.show_done("Aprobado, pero aún no se ha creado",
                           "La aprobación es válida, pero la conexión con Gmail todavía no "
                           "existe (llega en la Fase 4). No se ha creado nada.")
        else:
            self.show_done("No se ha creado", f"Automato no ha completado la operación "
                           f"(motivo: {body.get('code', kind)}). No se ha creado nada.")

    # ------------------------------------------------------------ acciones
    def _send(self) -> None:
        text = self.task.toPlainText().strip()
        if not text:
            self.show_compose(error="Escribe primero qué correo necesitas.")
            return
        self.show_working(text)
        self.submit.emit(text)

    def _approve(self) -> None:
        if self.proposal is None or time.monotonic() < self.unlock_at or self.blocked:
            return
        if self.proposal["expires"] <= time.time():
            self._expired()
            return
        pid = self.proposal["proposal_id"]
        self.approve_btn.setEnabled(False)
        self.reject_btn.setEnabled(False)
        self.tick.stop()
        self.a_expires.setText("Firmando y entregando…")
        self.awaiting = pid
        self.last_via = self.proposal["args"].get("via")
        self.approve.emit(pid)

    def _reject(self) -> None:
        if self.proposal is None:
            return
        pid = self.proposal["proposal_id"]
        self.reject.emit(pid)
        self.show_done("Rechazado", "No se ha creado nada.", retry=True)

    def _expired(self) -> None:
        self.show_done("Caducado", "Pasaron 5 minutos sin aprobarlo, así que la propuesta ya "
                       "no vale. No se ha creado nada.", retry=True)

    # ------------------------------------------------------------ reloj
    @staticmethod
    def _fmt(seconds: float) -> str:
        s = max(0, int(seconds))
        return f"{s // 60} min {s % 60:02d} s" if s >= 60 else f"{s} s"

    def _on_tick(self) -> None:
        page = self.stack.currentIndex()
        if page == 1:
            el = time.monotonic() - self.started_at
            self.elapsed.setText(f"Lleva {self._fmt(el)}. Como máximo, {self._fmt(self.wait_max)}.")
        elif page == 2 and self.proposal is not None:
            left = self.proposal["expires"] - time.time()
            if left <= 0:
                self._expired()
                return
            self.a_expires.setText(f"Caduca en {int(left) // 60}:{int(left) % 60:02d} si no "
                                   "decides.")
            lock = self.unlock_at - time.monotonic()
            if self.blocked:
                self.approve_btn.setEnabled(False)
                self.approve_btn.setText("No se puede aprobar")
            elif lock > 0:
                self.approve_btn.setEnabled(False)
                self.approve_btn.setText(f"{self.approve_text} ({int(lock) + 1})")
            elif not self.approve_btn.isEnabled() and self.reject_btn.isEnabled():
                self.approve_btn.setEnabled(True)
                self.approve_btn.setText(self.approve_text)

    def _on_task_changed(self) -> None:
        n = len(self.task.toPlainText())
        self.count.setText(f"{n} de {MAX_TASK_CHARS} caracteres")
        who, _ = self.info()
        self.send_btn.setEnabled(bool(who) and 0 < n <= MAX_TASK_CHARS)
