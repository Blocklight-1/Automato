"""Pantalla "Ajustes".

Diseño: una sola columna, sin tarjetas. Cada apartado es un título y una
frase que dice qué controla, y debajo sus controles. Un único botón principal
("Guardar enlaces"): es el único cambio de seguridad y reinicia Automato.
"""
from __future__ import annotations

import os
import subprocess
import threading

from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog,
                               QFrame, QGridLayout, QHBoxLayout, QLineEdit, QPushButton,
                               QRadioButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget)

from connectors.gmail import oauth
from connectors.gmail.cli import (AUTO_ALL_DISCLAIMER, AUTO_MANUAL_NOTE, CODE_TEXT, MODE_TEXT,
                                  STATE_TEXT, TIPS)
from core import i18n, paths
from core.i18n import N_, t
from core.permissions import GMAIL_DAILY_HARD_CAP, SEND_MODES
from gui.providers_page import ask
from gui.settings import Settings, SettingsError
from gui.widgets import label

# Cada idioma, escrito en su propio idioma (no se traduce).
LANGUAGE_NAMES = {"es": "Español", "en": "English"}

CREATE_NEW_CONSOLE = 0x00000010
COLUMN = 680   # ancho máximo del texto (unos 80-90 caracteres)

VIA_OPTIONS = (
    ("gmail_web", N_("Gmail en el navegador"),
     N_("Predeterminado. Google no documenta oficialmente este enlace.")),
    ("outlook_web", N_("Outlook en el navegador"),
     N_("Para cuentas de Microsoft 365. Microsoft no documenta oficialmente este enlace.")),
    ("mailto", N_("Tu programa de correo"),
     N_("Outlook, Thunderbird o el que tengas como predeterminado en Windows. Usa el "
        "estándar mailto.")),
    ("gmail_draft", N_("Borrador en Gmail (con tu cuenta conectada)"),
     N_("Automato usa tu cuenta para dejar el correo en Borradores o enviarlo, según lo que "
        "elijas en «Qué pasa al aprobar».")),
)
DRAFT_DISABLED_NOTE = N_("Conecta tu cuenta arriba.")

# Enlaces de la guía: CONSTANTES. Es lo único que Automato abre desde Ajustes.
GOOGLE_CLOUD_URL = "https://console.cloud.google.com/auth/overview/personal"
GOOGLE_API_URL = "https://console.cloud.google.com/apis/enableflow;apiid=gmail.googleapis.com"
GOOGLE_SCOPE = "https://www.googleapis.com/auth/gmail.compose"
GOOGLE_PERMISSIONS_URL = "https://myaccount.google.com/permissions"
OPENABLE_URLS = (GOOGLE_CLOUD_URL, GOOGLE_PERMISSIONS_URL)

# Los pasos llevan {cloud}, {api} y {scope}: se rellenan con las constantes al mostrarlos.
GUIDE_STEPS = (
    N_("Entra en {cloud} con tu cuenta y crea el proyecto en Personal mode."),
    N_("Crea un cliente de tipo «Aplicación de escritorio». Copia el ID y descarga el JSON: "
       "el secreto solo se muestra una vez."),
    N_("Habilita la API de Gmail: {api}"),
    N_("En «Acceso a los datos», añade el permiso {scope}"),
    N_("Vuelve aquí, pega el ID y el secreto y pulsa «Conectar con Google»."),
)
CLIPBOARD_NOTE = N_("El historial del portapapeles de Windows (Win+V) no se puede vaciar "
                    "desde Automato.")
SAVED = N_("Guardado. Se aplica en el siguiente correo.")
RESUME_OFF_RESTART = N_("La clave ya se ha borrado de este equipo, pero los procesos de "
                        "Automato la siguen aceptando hasta que se reinicien.\n\n¿Reiniciarlos "
                        "ahora? (Recomendado.) Los lotes en marcha quedarán en pausa y tendrás "
                        "que volver a aprobarlos.")
# Fase 6 (E2): opción con riesgo, como el modo "todo sin aprobación".
RESUME_WARNING = N_("Si lo activas, la clave que firma los lotes se guarda en el Administrador "
                    "de credenciales de Windows para poder reanudarlos al abrir Automato.\n\n"
                    "Riesgo: un programa que se ejecute con tu usuario de Windows podría leerla "
                    "y firmar lotes en tu nombre. Con la opción apagada, la clave solo vive en "
                    "la memoria de Automato mientras está abierto.\n\n¿Activarlo?")
LIMITS_NOTE = N_("Un error podría enviar muchos correos antes de que lo veas.")
ATTACH_TYPES = N_("Se admiten PDF, JPG, PNG, TXT, CSV, DOCX, XLSX y PPTX, sin macros.")
ATTACH_MB = 25
AUTO_ALL_LINE = N_("Modo sin aprobación activo: se envía sin que lo revises.")


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def _role(lab, role: str) -> None:
    lab.setProperty("role", role)
    lab.style().unpolish(lab)
    lab.style().polish(lab)


def _default_open(url: str) -> None:
    os.startfile(url)   # noqa: S606 - solo recibe las URL constantes de arriba


class AutoAllDialog(QDialog):
    """Aviso completo del modo sin aprobación. Cancelar es el botón por defecto
    y "Activar" no se habilita hasta marcar la casilla."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(t("Envío sin aprobación"))
        self.setModal(True)
        head, _, rest = t(AUTO_ALL_DISCLAIMER).partition("\n")
        v = QVBoxLayout(self)
        v.setContentsMargins(22, 20, 22, 18)
        v.setSpacing(10)
        v.addWidget(label(head.replace("⚠", "").strip(), "h2"))
        body = label(rest.replace("\n", " "), wrap=True)
        body.setMinimumWidth(440)
        v.addWidget(body)
        self.checkbox = QCheckBox(t("Entiendo que se enviarán correos que no habré revisado"))
        v.addWidget(self.checkbox)
        row = QHBoxLayout()
        row.addStretch(1)
        self.cancel_btn = QPushButton(t("Cancelar"))
        self.cancel_btn.setProperty("variant", "quiet")
        self.ok_btn = QPushButton(t("Activar envío sin aprobación"))
        self.ok_btn.setProperty("variant", "danger")
        self.ok_btn.setEnabled(False)
        row.addWidget(self.cancel_btn)
        row.addWidget(self.ok_btn)
        v.addLayout(row)
        self.cancel_btn.setDefault(True)
        self.ok_btn.setAutoDefault(False)
        self.checkbox.toggled.connect(self.ok_btn.setEnabled)
        self.cancel_btn.clicked.connect(self.reject)
        self.ok_btn.clicked.connect(self.accept)

CHAIN_NAMES = {"supervisor": N_("Supervisor"), "bridge": N_("Revisión"),
               "connector": N_("Conector"), "gateway": N_("Salida a internet"),
               "config": N_("Configuración")}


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
    sending_changed = Signal()       # modo, límites o pausa (sin reiniciar)
    # Cuenta de Gmail: la app los conecta con el controlador (hilo propio).
    gmail_status_requested = Signal()
    gmail_connect_requested = Signal(str, str)     # ID de cliente, secreto
    gmail_cancel_requested = Signal()
    gmail_disconnect_requested = Signal()

    def __init__(self, settings: Settings, tokens: dict, verify=None, open_terminal=None,
                 open_url=None):
        super().__init__()
        self.settings = settings
        self.verify = verify            # función que devuelve las filas de auditoría
        self.open_terminal = open_terminal or self._open_terminal
        self.open_url = open_url or _default_open
        self._ask = ask                 # las pruebas lo sustituyen
        self._gmail_info: dict | None = None   # última respuesta del conector
        self._gmail_op: str | None = None      # checking | connecting | disconnecting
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
        self.v.addWidget(label(t("Ajustes"), "h1"))
        lead = label(t("Cómo trabaja Automato. Los cambios de seguridad quedan apuntados en el "
                       "registro y Automato se reinicia en unos segundos para aplicarlos."),
                     "lead", wrap=True)
        self.v.addWidget(lead)
        self.notice = label("", "info", wrap=True)
        self.notice.hide()
        self.v.addWidget(self.notice)
        self.error = label("", "banner", wrap=True)
        self.error.hide()
        self.v.addWidget(self.error)
        self._build_language()
        self._build_gmail()
        self._build_delivery()
        self._build_sending()
        self._build_profile()
        self._build_links()
        self._build_attachments()
        self._build_batches()
        self._build_audit()
        self._build_advanced()
        self._build_about()
        self.v.addStretch(1)
        self.audit_signals = _AuditSignals()
        self.audit_signals.done.connect(self._show_audit)
        self.reload()
        self._render_gmail()

    # ------------------------------------------------------------ montaje
    def _section(self, title: str, text: str) -> None:
        self.v.addSpacing(22)
        self.v.addWidget(label(title, "h2"))
        self.v.addWidget(label(text, "muted", wrap=True))
        self.v.addSpacing(4)

    def _option(self, widget: QWidget, note: str) -> None:
        self.v.addWidget(widget)
        n = label(note, "note", wrap=True)
        n.setContentsMargins(28, 0, 0, 4)
        self.v.addWidget(n)
        return n

    def _build_delivery(self) -> None:
        self._section(t("Dónde se abre el correo aprobado"),
                      t("Después de aprobarlo, Automato lo abre ya preparado y tú pulsas "
                        "Enviar. El texto queda en el historial del navegador."))
        self.via_group = QButtonGroup(self)
        self.via_buttons = {}
        for key, title, note in VIA_OPTIONS:
            title, note = t(title), t(note)
            r = QRadioButton(title)
            r.setProperty("via", key)
            self.via_group.addButton(r)
            self.via_buttons[key] = r
            n = self._option(r, note)
            if key == "gmail_draft":
                self.draft_note, self.draft_note_text = n, note
        self.via_group.buttonClicked.connect(self._save_via)

    def _build_language(self) -> None:
        # El título va en los dos idiomas a propósito: quien tenga la app en un
        # idioma que no lee tiene que poder encontrar esta sección.
        self._section("Idioma / Language",
                      t("Idioma de la ventana y de la terminal. Se aplica al cerrar y volver "
                        "a abrir Automato."))
        self.lang_group = QButtonGroup(self)
        self.lang_buttons = {}
        system = LANGUAGE_NAMES[i18n.system_language()]
        options = (("auto", t("Automático (como Windows: {language})", language=system)),
                   ("es", LANGUAGE_NAMES["es"]), ("en", LANGUAGE_NAMES["en"]))
        for key, title in options:
            r = QRadioButton(title)
            r.setProperty("language", key)
            self.lang_group.addButton(r)
            self.lang_buttons[key] = r
            self.v.addWidget(r)
        self.lang_group.buttonClicked.connect(self._save_language)

    def _build_gmail(self) -> None:
        self._section(t("Cuenta de Gmail"),
                      t("Opcional. Con la cuenta conectada, Automato puede dejar el correo en "
                        "Borradores o enviarlo."))
        self.gmail_line = label(t("Comprobando…"), "h3", wrap=True)
        self.v.addWidget(self.gmail_line)
        self.gmail_error = label("", "banner", wrap=True)
        self.gmail_error.hide()
        self.v.addWidget(self.gmail_error)
        # Formulario (sin conectar o con el permiso invalidado)
        self.gmail_form = QWidget()
        f = QVBoxLayout(self.gmail_form)
        f.setContentsMargins(0, 4, 0, 0)
        f.setSpacing(6)
        f.addWidget(label(t("ID de cliente"), "key"))
        self.client_id = QLineEdit()
        self.client_id.setPlaceholderText("123456-abc.apps.googleusercontent.com")
        self.client_id.setAccessibleName(t("ID de cliente de Google"))
        f.addWidget(self.client_id)
        f.addWidget(label(t("Secreto del cliente"), "key"))
        self.secret = QLineEdit()
        self.secret.setEchoMode(QLineEdit.Password)
        self.secret.setAccessibleName(t("Secreto del cliente de Google"))
        f.addWidget(self.secret)
        prow = QHBoxLayout()
        self.paste_btn = QPushButton(t("Pegar y vaciar el portapapeles"))
        self.paste_btn.setProperty("variant", "quiet")
        self.paste_btn.clicked.connect(self._paste_secret)
        prow.addWidget(self.paste_btn)
        prow.addStretch(1)
        f.addLayout(prow)
        f.addWidget(label(t(CLIPBOARD_NOTE), "note", wrap=True))
        self.v.addWidget(self.gmail_form)
        brow = QHBoxLayout()
        brow.setContentsMargins(0, 8, 0, 0)
        self.connect_btn = QPushButton(t("Conectar con Google"))
        self.connect_btn.clicked.connect(self._connect_gmail)
        self.cancel_btn = QPushButton(t("Cancelar conexión"))
        self.cancel_btn.setProperty("variant", "quiet")
        self.cancel_btn.clicked.connect(lambda: self.gmail_cancel_requested.emit())
        self.disconnect_btn = QPushButton(t("Desconectar"))
        self.disconnect_btn.setProperty("variant", "danger")
        self.disconnect_btn.clicked.connect(self._disconnect_gmail)
        self.recheck_btn = QPushButton(t("Volver a comprobar"))
        self.recheck_btn.setProperty("variant", "quiet")
        self.recheck_btn.clicked.connect(self.request_gmail_status)
        for b in (self.connect_btn, self.cancel_btn, self.disconnect_btn, self.recheck_btn):
            brow.addWidget(b)
        brow.addStretch(1)
        self.v.addLayout(brow)
        # Guía plegable
        self.v.addSpacing(8)
        self.guide_toggle = QPushButton()
        self.guide_toggle.setProperty("variant", "quiet")
        self.guide_toggle.setCheckable(True)
        self.guide_toggle.toggled.connect(self._toggle_guide)
        grow = QHBoxLayout()
        grow.addWidget(self.guide_toggle)
        grow.addStretch(1)
        self.v.addLayout(grow)
        self.guide = QWidget()
        g = QVBoxLayout(self.guide)
        g.setContentsMargins(28, 4, 0, 0)
        g.setSpacing(6)
        for i, step in enumerate(GUIDE_STEPS, 1):    # es una secuencia real: numerada
            step = t(step, cloud=GOOGLE_CLOUD_URL, api=GOOGLE_API_URL, scope=GOOGLE_SCOPE)
            g.addWidget(label(f"{i}. {step}", wrap=True))
        g.addWidget(label(t("Personal mode funciona solo con tu cuenta y no necesita "
                            "verificación de Google."), "muted", wrap=True))
        orow = QHBoxLayout()
        self.open_cloud_btn = QPushButton(t("Abrir Google Cloud"))
        self.open_cloud_btn.setProperty("variant", "quiet")
        self.open_cloud_btn.clicked.connect(lambda: self._open(GOOGLE_CLOUD_URL))
        self.open_perms_btn = QPushButton(t("Abrir los permisos de mi cuenta de Google"))
        self.open_perms_btn.setProperty("variant", "quiet")
        self.open_perms_btn.clicked.connect(lambda: self._open(GOOGLE_PERMISSIONS_URL))
        orow.addWidget(self.open_cloud_btn)
        orow.addWidget(self.open_perms_btn)
        orow.addStretch(1)
        g.addLayout(orow)
        self.v.addWidget(self.guide)
        self._toggle_guide(False)

    def _build_sending(self) -> None:
        self._section(t("Qué pasa al aprobar"),
                      t("Solo se aplica con la vía «Borrador en Gmail». Los cambios valen "
                        "desde el siguiente correo, sin reiniciar."))
        self.sending_box = QWidget()
        sv = QVBoxLayout(self.sending_box)
        sv.setContentsMargins(0, 0, 0, 0)
        sv.setSpacing(4)
        self.mode_group = QButtonGroup(self)
        self.mode_buttons = {}
        for mode in SEND_MODES:
            r = QRadioButton(_cap(t(MODE_TEXT[mode])))
            r.setProperty("mode", mode)
            self.mode_group.addButton(r)
            self.mode_buttons[mode] = r
            sv.addWidget(r)
            if mode == "draft":
                n = label(t("Recomendado: tú revisas y envías."), "note", wrap=True)
                n.setContentsMargins(28, 0, 0, 4)
                sv.addWidget(n)
        self.mode_group.buttonClicked.connect(self._save_mode)
        self.auto_all_line = label(t(AUTO_ALL_LINE), "warn", wrap=True)
        self.auto_all_line.hide()
        sv.addWidget(self.auto_all_line)
        self.auto_manual_note = label(t(AUTO_MANUAL_NOTE), "note", wrap=True)
        self.auto_manual_note.hide()
        sv.addWidget(self.auto_manual_note)
        sv.addSpacing(8)
        sv.addWidget(label(t("Límites"), "h3"))
        lrow = QHBoxLayout()
        self.max_hour = self._spin(1000)
        self.max_day = self._spin(GMAIL_DAILY_HARD_CAP)
        # 0 no es "sin límite": el tope fijo de Gmail se aplica siempre.
        self.max_day.setSpecialValueText(t("Máximo ({tope})", tope=GMAIL_DAILY_HARD_CAP))
        self.undo = QSpinBox()
        self.undo.setRange(0, 120)
        self.undo.setKeyboardTracking(False)
        self.max_hour.setAccessibleName(t("Límite por hora"))
        self.max_day.setAccessibleName(t("Límite por día"))
        self.undo.setAccessibleName(t("Margen para deshacer en segundos"))
        for text, w in ((t("Por hora"), self.max_hour), (t("Por día"), self.max_day),
                        (t("Margen para deshacer (s)"), self.undo)):
            lrow.addWidget(label(text, "key"))
            lrow.addWidget(w)
            lrow.addSpacing(10)
        lrow.addStretch(1)
        sv.addLayout(lrow)
        self.max_hour.valueChanged.connect(lambda n: self._save_sending(max_per_hour=n))
        self.max_day.valueChanged.connect(lambda n: self._save_sending(max_per_day=n))
        self.undo.valueChanged.connect(lambda n: self._save_sending(undo_seconds=n))
        self.limits_note = label(t(LIMITS_NOTE), "warn", wrap=True)
        self.limits_note.hide()
        sv.addWidget(self.limits_note)
        sv.addWidget(label(t(TIPS), "muted", wrap=True))
        sv.addSpacing(8)
        prow = QHBoxLayout()
        self.pause_btn = QPushButton(t("Pausar envíos automáticos"))
        self.pause_btn.setProperty("variant", "quiet")
        self.pause_btn.clicked.connect(self._toggle_pause)
        self.pause_state = label(t("En pausa"), "warn")
        self.pause_state.hide()
        prow.addWidget(self.pause_btn)
        prow.addWidget(self.pause_state)
        prow.addStretch(1)
        sv.addLayout(prow)
        self.v.addWidget(self.sending_box)

    @staticmethod
    def _spin(top: int) -> QSpinBox:
        s = QSpinBox()
        s.setRange(0, top)
        s.setSpecialValueText(t("Sin límite"))
        s.setKeyboardTracking(False)
        return s

    def _build_profile(self) -> None:
        self._section(t("Tus datos"),
                      t("Para rellenar solos marcadores como [TU NOMBRE] o [EMPRESA] en los "
                        "correos de la IA."))
        self.fill_check = QCheckBox(t("Rellenar [TU NOMBRE], [EMPRESA]… en los correos de la IA"))
        self.v.addWidget(self.fill_check)
        self.p_fields = {}
        for key, text in (("name", t("Nombre")), ("company", t("Empresa")),
                          ("role", t("Cargo"))):
            row = QHBoxLayout()
            row.setContentsMargins(28, 2, 0, 0)
            e = QLineEdit()
            e.setMaxLength(80)
            e.setAccessibleName(text)
            self.p_fields[key] = e
            row.addWidget(label(text, "key"))
            row.addWidget(e, 1)
            row.addStretch(1)
            self.v.addLayout(row)
        self.v.addWidget(label(t("Solo se usan en los correos que redacta la IA. No se envían "
                                 "a la IA."), "note", wrap=True))
        self.save_profile_btn = QPushButton(t("Guardar"))
        self.save_profile_btn.clicked.connect(self._save_profile)
        r = QHBoxLayout()
        r.setContentsMargins(0, 8, 0, 0)
        r.addWidget(self.save_profile_btn)
        r.addStretch(1)
        self.v.addLayout(r)

    def _build_about(self) -> None:
        from gui.legal import about_text
        self._section(t("Acerca de Automato"), about_text())

    def _build_links(self) -> None:
        self._section(t("Enlaces en el texto del correo"),
                      t("Bloqueados por defecto. Un enlace inventado o colado en el texto de la "
                        "IA es la forma más habitual de engaño (phishing)."))
        self.user_links = QCheckBox(t("Permitir enlaces en los correos que escribes tú"))
        self._option(self.user_links, t("Cualquier dirección que empiece por https://."))
        self.ai_links = QCheckBox(t("Permitir enlaces en los correos de la IA"))
        self._option(self.ai_links, t("Solo a los dominios de la lista de abajo."))
        row = QHBoxLayout()
        row.setContentsMargins(28, 2, 0, 0)
        self.domains = QLineEdit()
        self.domains.setPlaceholderText(t("miempresa.es, proveedor.com"))
        self.domains.setAccessibleName(t("Dominios permitidos para la IA"))
        row.addWidget(label(t("Dominios"), "key"))
        row.addWidget(self.domains, 1)
        row.addStretch(1)
        self.v.addLayout(row)
        self.save_links_btn = QPushButton(t("Guardar enlaces"))
        self.save_links_btn.clicked.connect(self._save_links)
        brow = QHBoxLayout()
        brow.setContentsMargins(0, 10, 0, 0)
        brow.addWidget(self.save_links_btn)
        brow.addStretch(1)
        self.v.addLayout(brow)

    def _build_attachments(self) -> None:
        self._section(t("Archivos adjuntos"),
                      t("Solo funcionan con la vía «Borrador en Gmail». Con las otras vías, "
                        "adjunta el archivo a mano en tu correo antes de pulsar Enviar."))
        self.attachments = QCheckBox(t("Permitir adjuntos"))
        self._option(self.attachments, t("Eliges tú cada archivo: la IA nunca lo ve. Apagado "
                                         "por defecto."))
        self.att_zip = QCheckBox(t("Permitir archivos ZIP"))
        self._option(self.att_zip, t("Sin contraseña, sin programas dentro y sin otros archivos "
                                     "comprimidos."))
        self.att_auto = QCheckBox(t("Los correos con adjuntos pueden enviarse solos en los "
                                    "modos automáticos"))
        self._option(self.att_auto, t("Si está apagado, un correo con adjuntos espera siempre "
                                      "tu aprobación."))
        self.att_types = label("", "muted", wrap=True)
        self.v.addWidget(self.att_types)
        self.attachments.clicked.connect(
            lambda on: self._save_attachments(enabled=bool(on)))
        self.att_zip.clicked.connect(lambda on: self._save_attachments(allow_zip=bool(on)))
        self.att_auto.clicked.connect(
            lambda on: self._save_attachments(allow_auto_send=bool(on)))

    def _build_batches(self) -> None:
        self._section(t("Envíos por lotes"),
                      t("Cómo se comportan los lotes que apruebas en \"Envíos por lotes\". "
                        "Los valores de partida son los recomendados."))
        self.b_draft = QCheckBox(t("Los lotes pueden enviar aunque el modo sea "
                                   "\"solo borradores\""))
        self._option(self.b_draft, t("Apagado: con ese modo, un lote solo crea borradores."))
        self.b_resume = QCheckBox(t("Al abrir Automato, reanudar los lotes sin volver a "
                                    "aprobarlos"))
        self._option(self.b_resume, t("Apagado: lo pendiente espera a que lo apruebes de nuevo. "
                                      "Encenderlo guarda en este equipo la clave que firma los "
                                      "lotes; se aplica la próxima vez que abras Automato."))
        self.b_resume.clicked.connect(self._toggle_resume)
        self.b_links = QCheckBox(t("Permitir enlaces dentro de las celdas de una tabla"))
        self._option(self.b_links, t("Apagado: si una columna que usa la plantilla trae un "
                                     "enlace, esa fila no se envía. El texto de las celdas "
                                     "viene del archivo, no de ti."))
        self.b_links.clicked.connect(lambda on: self._save_batches(allow_cell_links=bool(on)))
        self.b_draftlimit = QCheckBox(t("Los borradores de un lote cuentan para el límite "
                                        "diario de borradores"))
        self._option(self.b_draftlimit, t("Apagado: un lote es una lista que apruebas tú, y "
                                          "crea todos sus borradores. El tope de 400 envíos al "
                                          "día se aplica siempre."))
        self.b_draftlimit.clicked.connect(
            lambda on: self._save_batches(drafts_use_daily_limit=bool(on)))
        self.b_draft.clicked.connect(lambda on: self._save_batches(send_in_draft_mode=bool(on)))
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(6)
        self.b_fail = self._spin(50)
        self.b_fail.setMinimum(1)
        self.b_margin = self._spin(600)
        self.b_margin.setSpecialValueText(t("Sin margen"))
        self.b_keep = self._spin(365)
        self.b_keep.setSpecialValueText(t("No guardar (se borra al terminar)"))
        self.b_ai = self._spin(5000)
        self.b_ai.setMinimum(1)
        self.b_limit = QComboBox()
        self.b_limit.addItem(t("Esperan a que haya hueco"), "wait")
        self.b_limit.addItem(t("Se saltan"), "skip")
        rows = ((t("Pausar el lote tras estos fallos seguidos"), self.b_fail),
                (t("Margen antes del primer envío (s)"), self.b_margin),
                (t("Filas que no caben en el límite por hora o día"), self.b_limit),
                (t("Días que se guarda un lote terminado"), self.b_keep),
                (t("Filas que la IA redacta como máximo por lote"), self.b_ai))
        for i, (text, w) in enumerate(rows):
            grid.addWidget(label(text, "key"), i, 0)
            grid.addWidget(w, i, 1)
        grid.setColumnStretch(2, 1)
        self.v.addLayout(grid)
        self.v.addWidget(label(t("Si Google avisa de que se ha alcanzado un límite, el lote "
                                 "se pausa al momento. Un correo que falla no se reintenta "
                                 "solo."), "note", wrap=True))
        self.b_fail.valueChanged.connect(lambda n: self._save_batches(pause_after_failures=n))
        self.b_margin.valueChanged.connect(lambda n: self._save_batches(start_margin_seconds=n))
        self.b_keep.valueChanged.connect(lambda n: self._save_batches(keep_days=n))
        self.b_ai.valueChanged.connect(lambda n: self._save_batches(ai_max_rows=n))
        self.b_limit.currentIndexChanged.connect(
            lambda _i: self._save_batches(over_limit=self.b_limit.currentData()))

    def _toggle_resume(self, on: bool) -> None:
        if on and not self._ask(self, t("Reanudar sin aprobar"), t(RESUME_WARNING),
                                t("Activar"), danger=True):
            self.reload_batches()
            return
        self._save_batches(resume_without_approval=bool(on))
        # Revisión del paso 8: el conector recibió la clave al arrancar y la acepta
        # hasta reiniciar. Se propone reiniciar ya (recomendado) o más tarde.
        if not on and self._ask(self, t("Anular la clave"), t(RESUME_OFF_RESTART),
                                t("Reiniciar ahora"), no=t("Más tarde")):
            self.links_changed.emit("batch_key")

    def reload_batches(self) -> None:
        try:
            b = self.settings.batches()
        except Exception:  # noqa: BLE001 - política ilegible: lo muestra reload_sending
            return
        widgets = (self.b_draft, self.b_resume, self.b_fail, self.b_margin, self.b_keep,
                   self.b_ai, self.b_limit, self.b_links, self.b_draftlimit)
        for w in widgets:
            w.blockSignals(True)
        self.b_draft.setChecked(b["send_in_draft_mode"])
        self.b_resume.setChecked(b["resume_without_approval"])
        self.b_links.setChecked(b["allow_cell_links"])
        self.b_draftlimit.setChecked(b["drafts_use_daily_limit"])
        self.b_fail.setValue(b["pause_after_failures"])
        self.b_margin.setValue(b["start_margin_seconds"])
        self.b_keep.setValue(b["keep_days"])
        self.b_ai.setValue(b["ai_max_rows"])
        self.b_limit.setCurrentIndex(max(0, self.b_limit.findData(b["over_limit"])))
        for w in widgets:
            w.blockSignals(False)

    def _save_batches(self, **changes) -> None:
        try:
            changed = self.settings.set_batches(**changes)
        except SettingsError as e:
            self.reload_batches()
            self.fail(str(e))
            return
        self.reload_batches()
        if changed:
            self.say(t(SAVED))

    def _build_audit(self) -> None:
        self._section(t("Registro de seguridad"),
                      t("Automato apunta lo que ocurre, sin el contenido de tus correos, en "
                        "registros encadenados. Comprobarlos detecta si alguien los ha "
                        "modificado."))
        self.audit_btn = QPushButton(t("Comprobar registros"))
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
        self._section(t("Avanzado"), t("Para diagnóstico. No hace falta para el uso normal."))
        self.show_adv = QCheckBox(t("Mostrar opciones avanzadas"))
        self.show_adv.toggled.connect(self._toggle_advanced)
        self.v.addWidget(self.show_adv)
        self.adv = QWidget()
        av = QVBoxLayout(self.adv)
        av.setContentsMargins(28, 6, 0, 0)
        av.setSpacing(6)
        av.addWidget(label(t("Terminal de comandos"), "h3"))
        av.addWidget(label(
            t("Abre PowerShell en la carpeta de Automato para usar los comandos. Para "
              "ver la ayuda con todos ellos, escribe python -I main.py help. Los comandos "
              "arrancan sus propios procesos: mejor con la ventana de Automato cerrada."),
            "muted", wrap=True))
        self.term_btn = QPushButton(t("Abrir terminal"))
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
        self.lang_buttons[ui["language"]].setChecked(True)
        self.reload_sending()
        self.reload_profile()
        self.reload_attachments()
        self.reload_batches()
        self.show_adv.blockSignals(True)
        self.show_adv.setChecked(ui["show_advanced"])
        self.show_adv.blockSignals(False)
        self.adv.setVisible(ui["show_advanced"])
        try:
            links = self.settings.links()
        except Exception as e:  # noqa: BLE001 - política ilegible
            self.fail(t("No se pudo leer la política de seguridad ({error}).", error=e))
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

    # ------------------------------------------------------------ Gmail
    def request_gmail_status(self) -> None:
        if self._gmail_op in ("connecting", "disconnecting"):
            return
        self._gmail_op = "checking"
        self._render_gmail()
        self.gmail_status_requested.emit()

    def on_gmail_state(self, info: dict) -> None:
        """Respuesta del conector (la llama el controlador)."""
        self._gmail_info = dict(info)
        state = info.get("state")
        self._gmail_op = "connecting" if state == "connecting" else None
        self._show_gmail_error(info.get("code"))
        self._render_gmail()
        # Sin cuenta, la vía "Borrador en Gmail" no sirve: se vuelve a Gmail web.
        if state in ("disconnected", "reconnect_needed") \
                and self.settings.delivery() == "gmail_draft":
            try:
                self.settings.set_ui(delivery="gmail_web")
            except SettingsError as e:
                self.fail(str(e))
                return
            self.reload()
            self.say(t("Sin cuenta conectada, los correos aprobados se abrirán en Gmail en "
                       "el navegador."))

    def on_gmail_refused(self, code: str) -> None:
        """El conector o el Supervisor rechazaron iniciar la conexión."""
        self._gmail_op = None
        self._show_gmail_error(code or "internal_error")
        self._render_gmail()

    def _show_gmail_error(self, code) -> None:
        if code:
            self.gmail_error.setText(t(CODE_TEXT[code]) if code in CODE_TEXT
                                     else t("Error: {code}", code=code))
            self.gmail_error.show()
        else:
            self.gmail_error.hide()

    def _render_gmail(self) -> None:
        op = self._gmail_op
        state = (self._gmail_info or {}).get("state")
        account = (self._gmail_info or {}).get("account")
        if op == "connecting":
            text, role = t("Conectando… Mira tu navegador (hasta 5 minutos)"), "warn"
        elif op == "disconnecting":
            text, role = t("Desconectando…"), "muted"
        elif op == "checking" or state is None:
            text, role = t("Comprobando…"), "muted"
        elif state == "connected":
            text, role = (t("Conectada: {cuenta}", cuenta=account) if account
                          else t("Conectada")), "ok"
        else:
            text = _cap(t(STATE_TEXT[state]) if state in STATE_TEXT else str(state))
            role = "warn" if state in ("reconnect_needed", "unavailable") else "muted"
        self.gmail_line.setText(text)
        _role(self.gmail_line, role)
        idle = op is None
        show_form = idle and state in ("disconnected", "reconnect_needed")
        self.gmail_form.setVisible(show_form)
        self.connect_btn.setVisible(show_form)
        self.connect_btn.setEnabled(idle)
        self.paste_btn.setEnabled(idle)
        self.cancel_btn.setVisible(op == "connecting")
        self.disconnect_btn.setVisible(idle and state == "connected")
        self.recheck_btn.setVisible(idle and state == "unavailable")
        # La vía "Borrador en Gmail" solo con la cuenta conectada.
        connected = state == "connected"
        self.via_buttons["gmail_draft"].setEnabled(connected)
        self.draft_note.setText(self.draft_note_text if connected else t(DRAFT_DISABLED_NOTE))
        self._relayout()

    def _paste_secret(self) -> None:
        clip = QApplication.clipboard()
        text = clip.text().strip()
        if not oauth.valid_client_secret(text):
            self._show_gmail_error("bad_client_secret")
            return
        self.secret.setText(text)
        clip.clear()
        self.gmail_error.hide()
        self._relayout()

    def _connect_gmail(self) -> None:
        if self._gmail_op is not None:
            return
        cid = self.client_id.text().strip()
        if not oauth.valid_client_id(cid):
            self._show_gmail_error("bad_client_id")
            self._relayout()
            return
        secret = self.secret.text().strip()
        self.secret.clear()          # el secreto no se queda en el campo
        if not oauth.valid_client_secret(secret):
            self._show_gmail_error("bad_client_secret")
            self._relayout()
            return
        self.gmail_error.hide()
        self._gmail_op = "connecting"
        self._render_gmail()
        self.gmail_connect_requested.emit(cid, secret)

    def _disconnect_gmail(self) -> None:
        if self._gmail_op is not None:
            return
        if not self._ask(self, t("Desconectar Gmail"),
                         t("Se revocará el permiso en Google y se borrará el token de este "
                           "equipo."), t("Desconectar"), danger=True):
            return
        self._gmail_op = "disconnecting"
        self._render_gmail()
        self.gmail_disconnect_requested.emit()

    def _toggle_guide(self, on: bool) -> None:
        self.guide.setVisible(on)
        self.guide_toggle.setText(("▾ " if on else "▸ ") +
                                  t("Cómo crear tu cliente en Google Cloud (5 minutos)"))
        self._relayout()

    def _open(self, url: str) -> None:
        if url not in OPENABLE_URLS:      # nunca se abre nada que no sea constante
            return
        try:
            self.open_url(url)
        except OSError:
            self.fail(t("No se pudo abrir el navegador. Copia la dirección a mano: {url}", url=url))

    # ------------------------------------------------------------ envío
    def reload_sending(self) -> None:
        try:
            s = self.settings.sending()
        except Exception as e:  # noqa: BLE001 - política ilegible
            self.sending_box.setEnabled(False)
            self.fail(t("No se pudo leer la política de seguridad ({error}).", error=e))
            return
        self.mode_buttons[s["mode"]].setChecked(True)
        for spin, key in ((self.max_hour, "max_per_hour"), (self.max_day, "max_per_day"),
                          (self.undo, "undo_seconds")):
            spin.blockSignals(True)
            spin.setValue(s[key])
            spin.blockSignals(False)
        self.pause_btn.setText(t("Reanudar envíos automáticos") if s["paused"]
                               else t("Pausar envíos automáticos"))
        self.pause_state.setVisible(s["paused"])
        self.auto_all_line.setVisible(s["mode"] == "auto_all")
        self.auto_manual_note.setVisible(s["mode"] == "auto_manual")
        self.limits_note.setVisible(s["max_per_hour"] == 0 or s["max_per_day"] == 0)
        self.sending_box.setEnabled(self.settings.delivery() == "gmail_draft")
        self._relayout()

    def refresh_sending(self) -> None:
        """Otra pantalla (Inicio) cambió el modo o la pausa."""
        self.reload_sending()

    def _save_sending(self, **changes) -> bool:
        try:
            changed = self.settings.set_sending(**changes)
        except SettingsError as e:
            self.reload_sending()
            self.fail(str(e))
            return False
        self.reload_sending()
        if changed:
            self.say(t(SAVED))
            self.sending_changed.emit()
        return True

    def _save_mode(self, button) -> None:
        mode = button.property("mode")
        if mode == "auto_all" and self.settings.sending()["mode"] != "auto_all":
            if not self._confirm_auto_all():
                self.reload_sending()      # el radio vuelve al modo anterior
                return
        self._save_sending(mode=mode)

    def _confirm_auto_all(self) -> bool:
        dlg = AutoAllDialog(self)
        ok = dlg.exec() == QDialog.Accepted and dlg.checkbox.isChecked()
        dlg.deleteLater()
        return ok

    def _toggle_pause(self) -> None:
        try:
            paused = self.settings.sending()["paused"]
        except Exception as e:  # noqa: BLE001
            self.fail(str(e))
            return
        self._save_sending(paused=not paused)

    # ------------------------------------------------------------ adjuntos
    def reload_attachments(self) -> None:
        try:
            a = self.settings.attachments()
        except Exception as e:  # noqa: BLE001 - política ilegible
            for w in (self.attachments, self.att_zip, self.att_auto):
                w.setEnabled(False)
            self.fail(t("No se pudo leer la política de seguridad ({error}).", error=e))
            return
        for box, key in ((self.attachments, "enabled"), (self.att_zip, "allow_zip"),
                         (self.att_auto, "allow_auto_send")):
            box.blockSignals(True)
            box.setChecked(a[key])
            box.blockSignals(False)
        self.attachments.setEnabled(True)
        self.att_zip.setEnabled(a["enabled"])
        self.att_auto.setEnabled(a["enabled"])
        self.att_types.setText(t(ATTACH_TYPES) +
                               (" " + t("También ZIP.") if a["allow_zip"] else "") +
                               " " + t("Hasta {mb} MB en total.", mb=ATTACH_MB))

    def _save_attachments(self, **changes) -> None:
        try:
            changed = self.settings.set_attachments(**changes)
        except SettingsError as e:
            self.reload_attachments()
            self.fail(str(e))
            return
        self.reload_attachments()
        self.say(t(SAVED) if changed else t("No había cambios que guardar."))

    # ------------------------------------------------------------ tus datos
    def reload_profile(self) -> None:
        try:
            p = self.settings.profile()
        except Exception as e:  # noqa: BLE001
            self.fail(t("No se pudo leer la política de seguridad ({error}).", error=e))
            return
        self.fill_check.setChecked(p["fill_placeholders"])
        for key, e in self.p_fields.items():
            e.setText(p[key])

    def _save_profile(self) -> None:
        try:
            changed = self.settings.set_profile(
                fill_placeholders=self.fill_check.isChecked(),
                **{k: e.text().strip() for k, e in self.p_fields.items()})
        except SettingsError as e:
            self.fail(str(e))
            return
        self.reload_profile()
        self.say(t(SAVED) if changed else t("No había cambios que guardar."))

    # ------------------------------------------------------------ acciones
    def _save_language(self, button) -> None:
        choice = button.property("language")
        try:
            self.settings.set_ui(language=choice)
        except SettingsError as e:
            self.fail(str(e))
            return
        if i18n.resolve(choice) == i18n.language():
            self.say(t("Idioma guardado."))
        else:
            self.say(t("Idioma guardado. Cierra y vuelve a abrir Automato para verlo."))

    def _save_via(self, button) -> None:
        via = button.property("via")
        try:
            self.settings.set_ui(delivery=via)
        except SettingsError as e:
            self.fail(str(e))
            return
        self.sending_box.setEnabled(via == "gmail_draft")
        if via == "gmail_draft":
            self.say(t("A partir de ahora, Automato usará tu cuenta de Gmail al aprobar."))
            return
        title = t(dict((k, name) for k, name, _ in VIA_OPTIONS)[via])
        if i18n.language() == "es":      # la frase en español lleva el nombre en minúsculas
            title = title.lower()
        self.say(t("A partir de ahora, los correos aprobados se abren en {via}.", via=title))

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
            self.say(t("No había cambios que guardar."))
            return
        self.say(t("Enlaces guardados. Automato se reinicia para aplicarlos."))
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
        self.audit_result.setText(t("Comprobando…"))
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
            self.audit_result.setText(t("No se pudo comprobar ({tipo}).", tipo=rows.__class__.__name__))
            return
        if rows is None:
            self.audit_result.setText(t("Aún no hay registros."))
            return
        lines, bad = [], False
        for r in rows:
            name = t(CHAIN_NAMES[r["chain"]]) if r["chain"] in CHAIN_NAMES else r["chain"]
            if r["status"] == "ok":
                lines.append(t("{name}: correcto ({n} entradas)", name=name, n=r["count"]))
            elif r["status"] == "missing":
                lines.append(t("{name}: todavía sin registro", name=name))
            else:
                bad = True
                lines.append(t("{name}: MODIFICADO O DAÑADO ({error})",
                               name=name, error=r["error"]))
        head = (t("Atención: algún registro no cuadra. Puede que alguien lo haya modificado.")
                if bad else t("Todos los registros están íntegros."))
        self.audit_result.setProperty("role", "banner" if bad else "")
        self.audit_result.style().unpolish(self.audit_result)
        self.audit_result.style().polish(self.audit_result)
        self.audit_result.setText(head + "\n" + "\n".join(lines))
        self._relayout()

    @staticmethod
    def _open_terminal() -> None:
        subprocess.Popen(["powershell.exe", "-NoExit"], cwd=str(paths.CODE_ROOT),
                         creationflags=CREATE_NEW_CONSOLE, close_fds=True)
