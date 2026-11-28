"""Pantalla "Pedir a la IA": petición, espera, revisión con aprobación y resultado.

Diseño: el borrador se presenta como una hoja (Para, Asunto, cuerpo) y, a su
lado, la columna "Lo que apruebas" con la operación, el destinatario, la
huella del contenido y la caducidad. El botón de aprobar empieza bloqueado
unos segundos (contra el clic accidental) y nunca es el botón por defecto.

SEGURIDAD: todo lo que escribe la IA se muestra en texto plano
(QPlainTextEdit de solo lectura y etiquetas Qt.PlainText).
"""
from __future__ import annotations

import math
import time

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFont, QTextOption
from PySide6.QtWidgets import (QFormLayout, QFrame, QHBoxLayout, QPlainTextEdit, QPushButton,
                               QStackedWidget, QVBoxLayout, QWidget)

from core import compose_links
from core.i18n import N_, t, tn
from core.result_texts import gui_text
from gui import theme
from gui.attachments_box import (ATTACHMENT_ERRORS, BUSY_TEXT, NOTE_AI, AttachmentsBox,
                                 human_size, translate)
from gui.widgets import SendingLine, label

APPROVE_DELAY = 3          # segundos con el botón de aprobar bloqueado
MAX_TASK_CHARS = 8000      # igual que config/defaults.json (el Bridge lo vuelve a comprobar)

OPERATIONS = {
    "gmail.create_draft": N_("Crear un borrador en Gmail. No se envía nada."),
    "gmail.send": N_("Enviar este correo desde tu cuenta de Gmail. No se puede deshacer."),
}
OPERATION_AUTO = N_("Enviar este correo desde tu cuenta de Gmail cuando llegue a cero, salvo "
                    "que pulses Deshacer.")
SEND_WARNING = N_("Se ENVIARÁ al aprobar, desde tu cuenta de Gmail. No se puede deshacer.")
AUTO_NOTE = N_("Modo sin aprobación activo. Puedes cambiarlo en Ajustes.")
HELD_PREFIX = N_("Este correo no se envía solo. ")
LATE_TEXT = N_("Demasiado tarde: ya se está enviando")

# Nombres de los datos que el Bridge rellena solo, en palabras del usuario.
FILLED_NAMES = {"name": N_("nombre"), "company": N_("empresa"), "role": N_("cargo")}
# Resultados en los que no se sabe si el correo salió: no se ofrece repetir.
UNCERTAIN = frozenset({"gmail_unavailable", "gmail_send_uncertain"})

# Tras estos fallos la copia congelada ya no vale: hay que volver a adjuntar.
RESET_ATTACHMENTS = frozenset({"attachment_missing", "attachment_mismatch"})

NOTHING = {"gmail.send": N_("No se ha enviado nada."),
           "mail.open_compose": N_("No se ha abierto nada.")}
NOT_DONE = {"gmail.send": N_("No se ha enviado"), "mail.open_compose": N_("No se ha abierto")}


def nothing(op: str) -> str:
    return t(NOTHING.get(op, N_("No se ha creado nada.")))


def review_form(p: dict) -> str:
    """Forma de la pantalla de revisión: draft | approve | auto | held."""
    if p.get("operation") != "gmail.send":
        return "draft"
    kind = (p.get("send_decision") or {}).get("kind")
    if kind == "auto_send_scheduled":
        return "auto"
    if kind == "auto_send_held":
        return "held"
    return "approve"


def count_text(n: int) -> str:
    return tn("1 adjunto", "{n} adjuntos", n)


def describe(p: dict, auto: bool = False) -> str:
    """Qué hará exactamente la aprobación, en palabras del usuario."""
    atts = p["args"].get("attachments")
    n = len(atts) if isinstance(atts, list) else 0
    if n and p["operation"] == "gmail.create_draft":
        return t("Crear un borrador en Gmail con {count}. No se envía nada.", count=count_text(n))
    if n and p["operation"] == "gmail.send":
        if auto:
            return t(OPERATION_AUTO) + " " + t("Lleva {count}.", count=count_text(n))
        return t("Enviar este correo desde tu cuenta de Gmail, con {count}. No se puede "
                 "deshacer.", count=count_text(n))
    if auto and p["operation"] == "gmail.send":
        return t(OPERATION_AUTO)
    if p["operation"] == "mail.open_compose":
        via = p["args"].get("via", "")
        text = t("Abrir el correo en {where} para que lo revises y pulses Enviar. Automato no "
                 "lo envía.", where=t(compose_links.LABELS.get(via, via)))
        if via in compose_links.UNDOCUMENTED:
            text += " " + t("Este enlace no está documentado oficialmente; si deja de funcionar, "
                            "elige otra opción en Ajustes.")
        return text
    return t(OPERATIONS.get(p["operation"], p["operation"]))

TASK_ERRORS = {
    "provider:timeout": N_("El modelo no respondió a tiempo. Si razona antes de contestar, "
                           "súbele el tiempo en Proveedores de IA, en Respuestas."),
    "provider:max_tokens_reached": N_("El modelo se quedó sin tokens antes de terminar. Súbelos "
                                      "en Proveedores de IA, en Respuestas."),
    "provider:empty_content": N_("El modelo respondió sin texto. Prueba otra vez u otro modelo."),
    "provider:content_filtered": N_("El filtro de contenido del proveedor bloqueó la respuesta."),
    "provider:rate_limited": N_("El proveedor está limitando las peticiones. Espera un momento."),
    "provider:unauthorized": N_("El proveedor rechaza la clave. Cámbiala en Proveedores de IA."),
    "provider:connection_failed": N_("No se pudo conectar con el proveedor. Revisa tu conexión."),
    "rate_limited_minute": N_("Has llegado al límite de peticiones por minuto. Espera un poco."),
    "rate_limited_day": N_("Has llegado al límite de peticiones de hoy (Proveedores de IA)."),
    "model_output_invalid": N_("El modelo no devolvió un borrador con el formato esperado. "
                               "Prueba otra vez u otro modelo."),
    "no_recipient": N_("Tu texto no incluye la dirección de correo del destinatario. "
                       "Escríbela, por ejemplo ana@empresa.es."),
    "recipient_not_in_task": N_("La IA propuso un destinatario que no aparece en tu texto. Por "
                                "seguridad se ha descartado."),
    "link_not_allowed": N_("El texto contiene un enlace y los enlaces están bloqueados."),
    "link_scheme_not_allowed": N_("El texto contiene un enlace y los enlaces están bloqueados."),
    "invisible_char": N_("El texto contiene caracteres invisibles, que están bloqueados."),
    "daily_limit_reached": N_("Has llegado al número máximo de borradores de hoy."),
    "too_many_pending": N_("Hay demasiadas propuestas esperando tu decisión."),
    "too_many_proposals": N_("La IA hizo demasiados intentos con esta petición."),
    "task_too_long": N_("La petición es demasiado larga (máximo {max} caracteres)."),
    "worker_unavailable": N_("La IA no está disponible ahora mismo. Mira el estado en Inicio."),
    "worker_stopped": N_("La IA se detuvo mientras redactaba. Prueba otra vez."),
    "no_provider_configured": N_("No hay ninguna IA elegida. Configúrala en Proveedores de IA."),
    "api_key_missing": N_("Falta la clave del proveedor. Guárdala en Proveedores de IA."),
    "timeout": N_("La IA no terminó a tiempo. Prueba otra vez."),
    "bad_email": N_("La dirección del destinatario no es válida. Escribe una sola dirección, "
                    "como ana@empresa.es."),
    "recipient_blocked": N_("Ese dominio está bloqueado en las reglas de seguridad."),
    "recipient_not_allowed": N_("Ese dominio no está entre los permitidos en las reglas de "
                                "seguridad."),
    "empty_text": N_("El asunto y el texto no pueden estar vacíos."),
    "forbidden_char": N_("Hay caracteres no permitidos (de control). Quítalos y vuelve a probar."),
    "newline_not_allowed": N_("El destinatario y el asunto deben ir en una sola línea."),
    "bad_length": N_("Algún campo es demasiado largo o demasiado corto."),
    "code_detected": N_("El texto contiene algo que parece código (HTML, scripts u órdenes) y "
                        "está bloqueado."),
    "manual_timeout": N_("Automato no respondió a tiempo al comprobar el correo. Prueba otra vez."),
    "too_long_for_link": N_("El correo es demasiado largo para abrirlo con un enlace. Acórtalo."),
    "send_decision_timeout": N_("Automato no pudo confirmar cómo se enviaría este correo. Por "
                                "seguridad se ha descartado: no se ha enviado nada."),
    "bad_delivery": N_("La opción para abrir el correo no es válida. Revísala en Ajustes."),
}
TASK_ERRORS.update(ATTACHMENT_ERRORS)


def attachment_lines(atts) -> str:
    """Una entrada por adjunto para "Lo que apruebas". Texto plano: el nombre del
    archivo es un dato no fiable."""
    out = []
    for a in atts if isinstance(atts, list) else []:
        out.append(t("{name}\n{size} · {type} · huella {sha}", name=a["name"],
                     size=human_size(a["size"]), type=str(a["type"]).upper(),
                     sha=a["sha256"][:12]))
    return "\n\n".join(out)

WARNINGS = {
    "possible_prompt_injection": N_("El texto contiene frases típicas para manipular a la IA "
                                    "(\"ignora las instrucciones\", \"ya aprobado\"...). Léelo con "
                                    "atención."),
    "mixed_scripts": N_("Hay palabras que mezclan alfabetos distintos: podrían imitar a otras."),
    "placeholders_to_fill": N_("Hay datos entre corchetes, como [TU NOMBRE], que tendrás que "
                               "rellenar antes de enviar el correo."),
    "connector_unavailable": N_("La conexión con Gmail no está disponible ahora mismo."),
    "too_long_for_link": N_("Este correo es demasiado largo para abrirlo con un enlace (unos "
                            "2 000 caracteres una vez codificado). No se puede aprobar así: "
                            "acórtalo y vuelve a intentarlo."),
}

BLOCKING = frozenset({"too_long_for_link"})


def _tr(text: str) -> str:
    return translate(text, max=MAX_TASK_CHARS)


def explain(code: str) -> str:
    code = str(code)
    if code in TASK_ERRORS:
        return _tr(TASK_ERRORS[code])
    base = code.split("@")[0]
    if base.startswith("code_detected"):
        return _tr(TASK_ERRORS["code_detected"])
    base = base.split(":")[-1]
    if base in TASK_ERRORS:
        return _tr(TASK_ERRORS[base])
    return t("No se ha podido preparar (motivo: {code}).", code=code)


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
    undo = Signal(str)            # proposal_id: Deshacer un envío programado
    attach_stage = Signal(str)    # ruta de un archivo que el usuario quiere adjuntar
    attach_discard = Signal(str)  # huella de un adjunto que quitó

    TITLE = N_("Pedir un correo a la IA")
    REVIEW_TITLE = N_("Revisa el borrador")
    REVIEW_LEAD = N_("Lee el borrador. Si lo apruebas, Automato lo firma y lo entrega tal cual: "
                     "nadie puede cambiarlo después.")
    REVIEW_TITLE_SEND = N_("Revisa el correo antes de enviarlo")
    REVIEW_LEAD_SEND = N_("Lee el correo. Si lo apruebas, Automato lo firma y lo envía tal cual: "
                          "nadie puede cambiarlo después.")
    REVIEW_TITLE_AUTO = N_("Se enviará automáticamente")
    REVIEW_LEAD_AUTO = N_("Tu modo de envío no pide aprobación: el correo sale solo al llegar a "
                          "cero. Pulsa Deshacer si no quieres enviarlo.")
    AGAIN = N_("Pedir otro correo")
    ASKED = N_("Tu petición")
    BACK = N_("Volver a mi petición")
    TAG = "task"                  # a qué pantalla responde el controlador al preparar adjuntos
    ATTACH_NOTE = NOTE_AI

    def __init__(self, info, tokens: dict, settings=None):
        """`info()` devuelve (texto del proveedor activo o None, espera máxima en s)."""
        super().__init__()
        self.info, self.tokens = info, tokens
        self.form = "draft"
        self.send_deadline = 0.0
        self.undo_state: str | None = None      # None | "pending" | "late"
        self.result_ctx = {"op": "gmail.create_draft", "auto": False}
        self.proposal: dict | None = None
        self.reset_attachments = False
        self.started_at = 0.0
        self.wait_max = 0
        v = QVBoxLayout(self)
        v.setContentsMargins(44, 34, 44, 30)
        v.setSpacing(10)
        self.title = label(t(self.TITLE), "h1")
        self.awaiting: str | None = None
        self.blocked = False
        self.approve_text = t("Aprobar borrador")
        self.last_via: str | None = None
        v.addWidget(self.title)
        self.sending_line = SendingLine(settings, only_auto=True)
        v.addWidget(self.sending_line)
        self.settings = settings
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
        lead = label(t("Describe qué necesitas y para quién. Escribe tú la dirección del "
                       "destinatario: la IA solo puede usar direcciones que aparezcan en tu "
                       "texto."), "lead", wrap=True)
        lead.setMaximumWidth(640)
        v.addWidget(lead)
        self.error = label("", "banner", wrap=True)
        self.error.setMaximumWidth(720)
        self.error.hide()
        v.addWidget(self.error)
        self.task = QPlainTextEdit()
        self.task.setPlaceholderText(
            t("Por ejemplo: Escribe a ana.garcia@empresa.es para pedirle el presupuesto de la "
              "reforma del local antes del viernes. Tono cordial."))
        self.task.setAccessibleName(t("Petición para la IA"))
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
        v.addWidget(self._make_attachments())
        brow = QHBoxLayout()
        self.send_btn = QPushButton(t("Pedir borrador"))
        self.send_btn.clicked.connect(self._send)
        brow.addWidget(self.send_btn)
        brow.addStretch(1)
        v.addLayout(brow)
        v.addStretch(1)
        return w

    def _make_attachments(self) -> AttachmentsBox:
        box = self.att_box = AttachmentsBox(self.settings, self.ATTACH_NOTE)
        box.stage_requested.connect(self.attach_stage)
        box.discard_requested.connect(self.attach_discard)
        return box

    def attachments(self) -> list[dict]:
        """Metadatos de los adjuntos elegidos, para enviarlos con la petición."""
        return self.att_box.current()

    def on_attachment_staged(self, tag: str, path: str, meta: dict) -> None:
        if tag == self.TAG:
            self.att_box.on_staged(path, meta)

    def on_attachment_failed(self, tag: str, path: str, code: str) -> None:
        if tag == self.TAG:
            self.att_box.on_failed(path, code)

    def _build_working(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 8, 0, 0)
        v.setSpacing(8)
        self.working_head = label(t("La IA está redactando"), "h2")
        v.addWidget(self.working_head)
        self.elapsed = label("", "muted")
        v.addWidget(self.elapsed)
        v.addSpacing(14)
        v.addWidget(label(t(self.ASKED), "h3"))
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
        self.review_lead = label(t(self.REVIEW_LEAD), "lead", wrap=True)
        self.review_lead.setMaximumWidth(640)
        v.addWidget(self.review_lead)
        self.send_warn = label(t(SEND_WARNING), "banner", wrap=True)
        self.send_warn.setMaximumWidth(760)
        v.addWidget(self.send_warn)
        self.held_box = label("", "warnbox", wrap=True)
        self.held_box.setMaximumWidth(760)
        v.addWidget(self.held_box)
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
        head.addRow(label(t("Para"), "key"), self.s_to)
        head.addRow(label(t("Asunto"), "key"), self.s_subject)
        sv.addLayout(head)
        rule = QFrame()
        rule.setObjectName("rule")
        rule.setFixedHeight(1)
        sv.addSpacing(6)
        sv.addWidget(rule)
        sv.addSpacing(4)
        self.s_body = _sheet_text()
        self.s_body.setObjectName("sheetbody")
        self.s_body.setAccessibleName(t("Cuerpo del borrador"))
        sv.addWidget(self.s_body, 1)
        body.addWidget(self.sheet, 1)
        # --- lo que apruebas
        side = QWidget()
        side.setFixedWidth(250)
        cv = QVBoxLayout(side)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(6)
        self.a_head = label(t("Lo que apruebas"), "h3")
        cv.addWidget(self.a_head)
        self.a_op = label("", wrap=True)
        cv.addWidget(self.a_op)
        cv.addSpacing(6)
        cv.addWidget(label(t("Destinatario"), "key"))
        self.a_to = label("", wrap=True)
        cv.addWidget(self.a_to)
        cv.addSpacing(6)
        cv.addWidget(label(t("Lo escribió"), "key"))
        self.a_origin = label("")
        cv.addWidget(self.a_origin)
        self.a_filled = label("", "note", wrap=True)
        cv.addWidget(self.a_filled)
        self.a_att_head = label(t("Adjuntos"), "key")
        cv.addWidget(self.a_att_head)
        self.a_att = label("", wrap=True)
        cv.addWidget(self.a_att)
        cv.addSpacing(6)
        cv.addWidget(label(t("Huella del contenido"), "key"))
        self.a_sha = label("")
        cv.addWidget(self.a_sha)
        self.a_sha_note = label(t("Identifica este texto exacto. Si cambiara una sola letra, "
                                  "la aprobación dejaría de valer."), "note", wrap=True)
        cv.addWidget(self.a_sha_note)
        cv.addSpacing(6)
        self.a_expires = label("", "muted", wrap=True)
        cv.addWidget(self.a_expires)
        self.a_count = label("", "h2", wrap=True)
        cv.addWidget(self.a_count)
        self.auto_note = label(t(AUTO_NOTE), "warn", wrap=True)
        cv.addWidget(self.auto_note)
        cv.addSpacing(12)
        self.approve_btn = QPushButton(t("Aprobar borrador"))
        self.approve_btn.setAutoDefault(False)
        self.approve_btn.setDefault(False)
        self.approve_btn.clicked.connect(self._approve)
        cv.addWidget(self.approve_btn)
        self.undo_btn = QPushButton(t("Deshacer (no enviar)"))
        self.undo_btn.setAutoDefault(False)
        self.undo_btn.setDefault(False)
        self.undo_btn.clicked.connect(self._undo)
        cv.addWidget(self.undo_btn)
        self.reject_btn = QPushButton(t("Rechazar"))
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
        again = QPushButton(t(self.AGAIN))
        again.clicked.connect(lambda: self.show_compose(keep_text=False))
        self.retry_btn = QPushButton(t(self.BACK))
        self.retry_btn.setProperty("variant", "quiet")
        self.retry_btn.clicked.connect(self._back)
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
            self.att_box.clear(discard=True)
        self.title.setText(t(self.TITLE))
        self.error.setText(error or "")
        self.error.setVisible(bool(error))
        self.refresh_info()
        self.stack.setCurrentIndex(0)
        self.task.setFocus()

    def refresh_info(self) -> None:
        self.att_box.refresh()
        who, wait = self.info()
        self.wait_max = wait
        if who:
            self.who.setText(t("Redacta {who}. Espera máxima: {wait}.", who=who, wait=self._fmt(wait)))
        else:
            self.who.setText(t("No hay ninguna IA elegida: configúrala en Proveedores de IA."))
        self._on_task_changed()

    def show_working(self, text: str) -> None:
        self.title.setText(t(self.TITLE))
        self.asked.setText(text)
        self.started_at = time.monotonic()
        self.stack.setCurrentIndex(1)
        self._on_tick()
        self.tick.start()

    def show_proposal(self, p: dict) -> None:
        self.proposal = p
        args = p["args"]
        op = p["operation"]
        form = self.form = review_form(p)
        auto, send = form == "auto", op == "gmail.send"
        self.undo_state = None
        self.result_ctx = {"op": op, "auto": auto}
        if auto:
            self.title.setText(t(self.REVIEW_TITLE_AUTO))
            self.review_lead.setText(t(self.REVIEW_LEAD_AUTO))
        elif send:
            self.title.setText(t(self.REVIEW_TITLE_SEND))
            self.review_lead.setText(t(self.REVIEW_LEAD_SEND))
        else:
            self.title.setText(t(self.REVIEW_TITLE))
            self.review_lead.setText(t(self.REVIEW_LEAD))
        warns = [t(WARNINGS.get(w, w)) for w in p.get("warnings", [])]
        self.warn.setText("\n".join(warns))
        self.warn.setVisible(bool(warns))
        self.send_warn.setVisible(form in ("approve", "held"))
        held = form == "held"
        if held:
            code = (p.get("send_decision") or {}).get("code")
            self.held_box.setText(t(HELD_PREFIX) + (gui_text(code) or t("motivo: {code}", code=code)))
        self.held_box.setVisible(held)
        self.s_to.setText(args["to"])
        self.s_subject.setText(args["subject"])
        self.s_body.setPlainText(args["body"])
        self.a_head.setText(t("Lo que se enviará") if auto else t("Lo que apruebas"))
        self.a_op.setText(describe(p, auto))
        self.blocked = bool(BLOCKING & set(p.get("warnings", [])))
        self.approve_text = (t("Aprobar y abrir") if op == "mail.open_compose"
                             else t("Aprobar y enviar") if send else t("Aprobar borrador"))
        self.a_to.setText(args["to"])
        self.a_origin.setText(t("Tú") if args.get("origin") == "user" else t("La IA"))
        filled = p.get("filled")
        names = [t(FILLED_NAMES[n]) for n in filled
                 if isinstance(n, str) and n in FILLED_NAMES] if isinstance(filled, list) else []
        self.a_filled.setText(t("Rellenado con tus datos ({names})", names=", ".join(names))
                              if names else "")
        self.a_filled.setVisible(bool(names))
        atts = attachment_lines(args.get("attachments"))
        self.a_att.setText(atts)
        self.a_att_head.setVisible(bool(atts))
        self.a_att.setVisible(bool(atts))
        self.a_sha.setText(p["sha256"][:16])
        self.a_expires.setVisible(not auto)
        self.a_count.setVisible(auto)
        self.auto_note.setVisible(auto)
        self.approve_btn.setVisible(not auto)
        self.reject_btn.setVisible(not auto)
        self.undo_btn.setVisible(auto)
        self.approve_btn.setEnabled(False)
        self.reject_btn.setEnabled(True)
        self.undo_btn.setEnabled(auto)
        self.undo_btn.setText(t("Deshacer (no enviar)"))
        self.unlock_at = time.monotonic() + APPROVE_DELAY
        if auto:
            seconds = (p.get("send_decision") or {}).get("seconds") or 0
            self.send_deadline = time.monotonic() + float(seconds)
            self.awaiting = p["proposal_id"]    # el resultado llega sin pulsar nada
        self.stack.setCurrentIndex(2)
        self.s_body.verticalScrollBar().setValue(0)
        self._on_tick()
        self.tick.start()

    def show_done(self, head: str, text: str, *, retry: bool = False) -> None:
        self.tick.stop()
        self.proposal = None
        self.undo_state = None
        self.title.setText(t(self.TITLE))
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
        op, auto = self.result_ctx["op"], self.result_ctx["auto"]
        code = body.get("code")
        if kind == "rejected":
            if auto:
                self.show_done(t("Envío cancelado"), t("No se ha enviado nada."), retry=True)
            else:
                self.show_done(t("Rechazado"), nothing(op), retry=True)
            return
        if kind == "pending_expired":
            self._expired()
            return
        if kind == "error" and code == "result_unknown":
            # Se entregó, pero no llegó respuesta: no se sabe si salió.
            code = {"gmail.send": "gmail_send_uncertain",
                    "gmail.create_draft": "gmail_unavailable"}.get(op, code)
        if kind == "executed" and body.get("ok"):
            if code == "opened":
                where = t(compose_links.LABELS.get(self.last_via or "", N_("tu correo")))
                self.show_done(t("Abierto en {where}", where=where),
                               t("Revísalo allí y pulsa Enviar cuando quieras. Automato no lo ha "
                                 "enviado. El texto queda en el historial del navegador."))
            elif code == "sent":
                if auto:
                    self.show_done(t("Correo enviado automáticamente"),
                                   t("Salió al acabar el margen para deshacer. Lo tienes en "
                                     "Enviados de Gmail."))
                else:
                    self.show_done(t("Correo enviado"), t("Gmail lo ha aceptado. Lo tienes en "
                                                   "Enviados de Gmail."))
            elif code in (None, "", "draft_created"):
                self.show_done(t("Borrador creado"), t("Está en tus borradores de Gmail. Revísalo "
                                                 "allí antes de enviarlo."))
            else:
                self.show_done(t("Hecho"), gui_text(code) or t("Operación completada ({code}).", code=code))
            return
        code = code or kind
        self.reset_attachments = code in RESET_ATTACHMENTS
        text = gui_text(code)
        if code in UNCERTAIN:
            self.show_done(t("Resultado incierto"), text)       # sin "Volver": evita duplicarlo
        else:
            self.show_done(t(NOT_DONE.get(op, N_("No se ha creado"))),
                           text or t("Automato no ha completado la operación (motivo: {code}). "
                                     "{nothing}", code=code, nothing=nothing(op)), retry=True)

    def on_undo_done(self, proposal_id: str, ok: bool) -> None:
        if self.form != "auto" or self.awaiting is None or proposal_id != self.awaiting:
            return
        if ok:
            self.awaiting = None
            self.show_done(t("Envío cancelado"), t("No se ha enviado nada."), retry=True)
        else:
            self.undo_state = "late"
            self.undo_btn.setEnabled(False)
            self.a_count.setText(t(LATE_TEXT))

    # ------------------------------------------------------------ acciones
    def _back(self) -> None:
        """"Volver": se conserva lo escrito y los adjuntos, salvo si su copia ya no vale."""
        if self.reset_attachments:
            self.reset_attachments = False
            self.att_box.clear(discard=True)
        self.show_compose(keep_text=True)

    def _send(self) -> None:
        text = self.task.toPlainText().strip()
        if not text:
            self.show_compose(error=t("Escribe primero qué correo necesitas."))
            return
        if self.att_box.busy():
            self.show_compose(error=t(BUSY_TEXT))
            return
        self.show_working(text)
        self.submit.emit(text)

    def _approve(self) -> None:
        if (self.proposal is None or self.form == "auto" or self.blocked
                or time.monotonic() < self.unlock_at):
            return      # en el envío automático no existe la aprobación
        if self.proposal["expires"] <= time.time():
            self._expired()
            return
        pid = self.proposal["proposal_id"]
        self.approve_btn.setEnabled(False)
        self.reject_btn.setEnabled(False)
        self.tick.stop()
        self.a_expires.setText(t("Firmando y entregando…"))
        self.awaiting = pid
        self.last_via = self.proposal["args"].get("via")
        self.approve.emit(pid)

    def _undo(self) -> None:
        if (self.proposal is None or self.form != "auto" or self.undo_state is not None
                or time.monotonic() >= self.send_deadline):
            return
        self.undo_state = "pending"
        self.undo_btn.setEnabled(False)
        self.a_count.setText(t("Cancelando…"))
        self.undo.emit(self.proposal["proposal_id"])

    def _reject(self) -> None:
        if self.proposal is None:
            return
        pid = self.proposal["proposal_id"]
        op = self.proposal["operation"]
        self.reject.emit(pid)
        self.show_done(t("Rechazado"), nothing(op), retry=True)

    def _expired(self) -> None:
        op = self.proposal["operation"] if self.proposal else self.result_ctx["op"]
        self.show_done(t("Caducado"), t("Pasaron 5 minutos sin aprobarlo, así que la propuesta ya "
                                        "no vale.") + " " + nothing(op), retry=True)

    # ------------------------------------------------------------ reloj
    @staticmethod
    def _fmt(seconds: float) -> str:
        s = max(0, int(seconds))
        return f"{s // 60} min {s % 60:02d} s" if s >= 60 else f"{s} s"

    def _on_tick(self) -> None:
        page = self.stack.currentIndex()
        if page == 1:
            el = time.monotonic() - self.started_at
            self.elapsed.setText(t("Lleva {elapsed}. Como máximo, {max}.", elapsed=self._fmt(el),
                                   max=self._fmt(self.wait_max)))
        elif page == 2 and self.proposal is not None and self.form == "auto":
            # Solo dibuja: el temporizador real es del Supervisor.
            left = self.send_deadline - time.monotonic()
            if left > 0:
                if self.undo_state is None:
                    n = math.ceil(left)
                    self.a_count.setText(t("Se envía en {time}", time=f"{n // 60}:{n % 60:02d}"))
            else:
                self.undo_btn.setEnabled(False)
                if self.undo_state is None:
                    self.a_count.setText(t("Enviando…"))
        elif page == 2 and self.proposal is not None:
            left = self.proposal["expires"] - time.time()
            if left <= 0:
                self._expired()
                return
            self.a_expires.setText(t("Caduca en {time} si no decides.",
                                     time=f"{int(left) // 60}:{int(left) % 60:02d}"))
            lock = self.unlock_at - time.monotonic()
            if self.blocked:
                self.approve_btn.setEnabled(False)
                self.approve_btn.setText(t("No se puede aprobar"))
            elif lock > 0:
                self.approve_btn.setEnabled(False)
                self.approve_btn.setText(f"{self.approve_text} ({int(lock) + 1})")
            elif not self.approve_btn.isEnabled() and self.reject_btn.isEnabled():
                self.approve_btn.setEnabled(True)
                self.approve_btn.setText(self.approve_text)

    def _on_task_changed(self) -> None:
        n = len(self.task.toPlainText())
        self.count.setText(t("{n} de {max} caracteres", n=n, max=MAX_TASK_CHARS))
        who, _ = self.info()
        self.send_btn.setEnabled(bool(who) and 0 < n <= MAX_TASK_CHARS)
