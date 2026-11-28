"""Ventana principal: navegación lateral y página de inicio con el estado."""
from __future__ import annotations

import time

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QFormLayout, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QMainWindow, QPushButton, QStackedWidget, QVBoxLayout,
                               QWidget)

from core.i18n import N_, t
from gui import theme
from gui.widgets import CustodyChain, SendingLine, Station, label

GATEWAY_TEXT = {
    "ready": ("ok", N_("Conectada a {provider}")),
    "no_provider_configured": ("warn", N_("Sin proveedor de IA. Añádelo en Proveedores de IA.")),
    "api_key_missing": ("warn",
                        N_("Falta la clave de {provider}. Guárdala en Proveedores de IA.")),
}


def stations_from_status(st: dict | None, error: str | None = None
                         ) -> tuple[list[Station], Station]:
    """Traduce el estado del Supervisor a los eslabones de la cadena."""
    starting = t("Arrancando…")
    ai = Station(t("IA"), t("Redacta sin red, sin archivos y sin tus claves"), "idle", starting)
    bridge = Station(t("Revisión"), t("Comprueba cada propuesta antes de enseñártela"),
                     "idle", starting)
    you = Station(t("Tú"), t("Lees el correo y decides si se aprueba"), "idle", starting)
    out = Station(t("Tu correo"), t("Solo abre los correos que has aprobado"), "idle", starting)
    net = Station(t("Salida a internet"),
                  t("La única pieza con red: habla con tu proveedor de IA"), "idle", starting)
    chain = [ai, bridge, you, out]
    if error is not None:
        for s in (*chain, net):
            s.state, s.detail = "fail", t("Detenido")
        return chain, net
    if st is None:
        return chain, net
    bridge.state, bridge.detail = "ok", t("En marcha")
    w = st.get("worker", {})
    if w.get("state") == "running":
        ai.state, ai.detail = "ok", t("Aislada y en espera")
    else:
        ai.state = "fail"
        ai.detail = t("No disponible ({estado})", estado=w.get("state", t("desconocido")))
    pending = st.get("pending")
    you.state = "ok"
    you.detail = (t("{n} propuesta(s) esperan tu decisión", n=pending) if pending
                  else t("Nada pendiente de aprobar"))
    c = st.get("connector", {})
    if c.get("up"):
        out.state, out.detail = "ok", t("En marcha")
    else:
        out.state, out.detail = "fail", t("Detenido")
    gw = st.get("gateway", {})
    if not gw.get("up"):
        net.state, net.detail = "fail", t("Detenida")
    else:
        known = GATEWAY_TEXT.get(gw.get("status"))
        if known is None:
            net.state, net.detail = "warn", t("Estado: {estado}", estado=gw.get("status"))
        else:
            net.state = known[0]
            net.detail = t(known[1], provider=gw.get("provider") or t("el proveedor"))
    return chain, net


# (clave, texto del menú, título, frase de la página vacía, activo)
PAGES = (
    ("home", N_("Inicio"), N_("Estado de Automato"), None, True),
    ("task", N_("Pedir a la IA"), N_("Pedir un correo a la IA"),
     N_("Describe el correo que necesitas y para quién. La IA lo redacta, Automato lo "
        "revisa y tú decides si se aprueba. Esta pantalla llega en el siguiente paso."), True),
    ("manual", N_("Escribir correo"), N_("Escribir un correo"),
     N_("Escribe tú el correo, sin IA. Pasará por las mismas comprobaciones y la misma "
        "aprobación. Esta pantalla llega pronto."), True),
    ("providers", N_("Proveedores de IA"), N_("Proveedores de IA"),
     N_("Elige la compañía de IA, el modelo y los límites, y guarda tu clave. Mientras "
        "tanto, puedes usar los comandos provider en la terminal."), True),
    ("batches", N_("Envíos por lotes"), N_("Envíos por lotes"), None, True),
    ("settings", N_("Ajustes"), N_("Ajustes"),
     N_("Enlaces, adjuntos, dónde se abre el correo y opciones avanzadas. "
        "Esta pantalla llega pronto."), True),
)


CLOSE_WAIT_SECONDS = 15.0     # cuánto se espera a un envío en vuelo al cerrar

SCHEDULED_ASK = N_("Hay un envío programado. Si cierras, se cancela y no se envía.")
FINISHING_TEXT = N_("Terminando el envío…")
UNCERTAIN_CLOSE = N_("El envío no terminó a tiempo y su resultado es incierto. Revisa "
                     "Enviados y Borradores en Gmail antes de repetirlo.")


class MainWindow(QMainWindow):
    refresh_requested = Signal()
    retry_requested = Signal()

    def __init__(self, tokens: dict, provider_service=None, task_info=None, settings=None,
                 verify_audit=None):
        super().__init__()
        self._settings = settings
        self.providers_page = None
        self.settings_page = None
        self.task_page = None
        self.manual_page = None
        self.batches_page = None
        self._close_hooks = None            # (scheduled, cancel, in_flight), desde build()
        self._close_ok = False              # ya se decidió cerrar de verdad
        self.close_wait_seconds = CLOSE_WAIT_SECONDS
        self._clock = time.monotonic
        self._close_started = 0.0
        self._close_timer = QTimer(self)
        self._close_timer.setInterval(250)
        self._close_timer.timeout.connect(self._check_in_flight)
        self.setWindowTitle("Automato")
        self.resize(1040, 660)
        self.setMinimumSize(860, 560)
        root = QWidget()
        lay = QHBoxLayout(root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self._build_rail())
        self.stack = QStackedWidget()
        self.stack.setObjectName("content")
        lay.addWidget(self.stack, 1)
        self.setCentralWidget(root)
        self.pages: dict[str, QWidget] = {}
        for key, _menu, title, empty, _on in PAGES:
            title = t(title)
            empty = t(empty) if empty else empty
            if key == "home":
                page = self._build_home(title)
            elif key == "task" and task_info is not None:
                from gui.task_page import TaskPage
                page = self.task_page = TaskPage(task_info, tokens, settings)
            elif key == "manual" and task_info is not None:
                from gui.manual_page import ManualPage
                page = self.manual_page = ManualPage(tokens, settings)
            elif key == "settings" and settings is not None:
                from gui.settings_page import SettingsPage
                page = self.settings_page = SettingsPage(settings, tokens, verify_audit)
            elif key == "batches" and settings is not None:
                from gui.batches_page import BatchesPage
                from gui.batches_service import TablesService
                page = self.batches_page = BatchesPage(TablesService(settings), tokens)
            elif key == "providers" and provider_service is not None:
                from gui.providers_page import ProvidersPage
                page = self.providers_page = ProvidersPage(provider_service, tokens)
            else:
                page = self._build_empty(title, empty)
            self.pages[key] = page
            self.stack.addWidget(page)
        if self.manual_page is not None and self.batches_page is not None:
            self.manual_page.set_contacts(self.batches_page.service)
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.nav.currentRowChanged.connect(self._on_page)
        if self.settings_page is not None:
            self.settings_page.sending_changed.connect(self.refresh_sending)
        for page in (self.task_page, self.manual_page):
            if page is not None:
                page.sending_line.changed.connect(self._on_pause_changed)
        self.nav.setCurrentRow(0)
        self.refresh_sending()
        self.apply_tokens(tokens)
        self.show_starting()

    # ------------------------------------------------------------ montaje
    def _build_rail(self) -> QWidget:
        rail = QWidget()
        rail.setObjectName("rail")
        rail.setFixedWidth(216)
        v = QVBoxLayout(rail)
        v.setContentsMargins(0, 22, 0, 16)
        v.setSpacing(18)
        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(17, 0, 0, 0)
        brand_row.setSpacing(9)
        if theme.LOGO.is_file():
            mark = QLabel()
            mark.setTextFormat(Qt.PlainText)
            mark.setAccessibleName(t("Logotipo de Automato"))
            ratio = self.devicePixelRatioF() or 1.0
            pm = QPixmap(str(theme.LOGO)).scaled(int(30 * ratio), int(30 * ratio),
                                                 Qt.KeepAspectRatio, Qt.SmoothTransformation)
            pm.setDevicePixelRatio(ratio)
            mark.setPixmap(pm)
            brand_row.addWidget(mark)
        brand_row.addWidget(label("Automato", "brand"))
        brand_row.addStretch(1)
        v.addLayout(brand_row)
        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        self.nav.setAccessibleName(t("Secciones"))
        for key, menu, _t, _e, enabled in PAGES:
            item = QListWidgetItem(t(menu))
            item.setData(Qt.UserRole, key)
            if not enabled:
                item.setFlags(item.flags() & ~Qt.ItemIsEnabled & ~Qt.ItemIsSelectable)
                item.setToolTip(t("Llegará en una fase posterior."))
            self.nav.addItem(item)
        v.addWidget(self.nav, 1)
        foot = label(t("Automato nunca envía: tú apruebas y tú pulsas Enviar."), "muted",
                     wrap=True)
        foot.setContentsMargins(17, 0, 14, 0)
        v.addWidget(foot)
        return rail

    def _page(self, title: str) -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(44, 34, 44, 30)
        v.setSpacing(10)
        v.addWidget(label(title, "h1"))
        return page, v

    def _build_empty(self, title: str, text: str | None) -> QWidget:
        page, v = self._page(title)
        body = label(text or "", "lead", wrap=True)
        body.setMaximumWidth(560)
        v.addWidget(body)
        v.addStretch(1)
        return page

    def _build_home(self, title: str) -> QWidget:
        page, v = self._page(title)
        self.lead = label("", "lead", wrap=True)
        self.lead.setMaximumWidth(620)
        v.addWidget(self.lead)
        self.banner = label("", "banner", wrap=True)
        self.banner.setMaximumWidth(720)
        self.banner.hide()
        v.addWidget(self.banner)
        v.addSpacing(18)
        self.chain = CustodyChain()
        self.chain.setMinimumHeight(262)
        v.addWidget(self.chain)
        form = QFormLayout()
        form.setHorizontalSpacing(24)
        form.setVerticalSpacing(6)
        form.setLabelAlignment(Qt.AlignLeft)
        self.f_provider = label("—")
        self.f_policy = label("—")
        self.f_checked = label("—")
        form.addRow(label(t("Proveedor y modelo"), "key"), self.f_provider)
        form.addRow(label(t("Reglas de seguridad"), "key"), self.f_policy)
        form.addRow(label(t("Última comprobación"), "key"), self.f_checked)
        v.addLayout(form)
        v.addSpacing(8)
        self.home_sending = SendingLine(self._settings)
        self.home_sending.changed.connect(self._on_pause_changed)
        self.send_line = self.home_sending.line
        self.send_pause_btn = self.home_sending.btn
        v.addWidget(self.home_sending)
        v.addSpacing(8)
        row = QHBoxLayout()
        self.check_btn = QPushButton(t("Comprobar ahora"))
        self.failed = False
        self.check_btn.clicked.connect(
            lambda: (self.retry_requested if self.failed else self.refresh_requested).emit())
        row.addWidget(self.check_btn)
        row.addStretch(1)
        v.addLayout(row)
        v.addStretch(1)
        return page

    def refresh_sending(self) -> None:
        """Líneas de envío (Inicio y pantallas de correo): modo y pausa."""
        self.home_sending.refresh()
        for page in (self.task_page, self.manual_page):
            if page is not None:
                page.sending_line.refresh()

    def _on_pause_changed(self) -> None:
        self.refresh_sending()
        if self.settings_page is not None:
            self.settings_page.refresh_sending()

    def _on_page(self, row: int) -> None:
        w = self.stack.widget(row)
        if w is self.pages.get("home") or w is self.task_page or w is self.manual_page:
            self.refresh_sending()
        if self.settings_page is not None and w is self.settings_page:
            self.settings_page.request_gmail_status()
        # Al entrar en "Pedir a la IA", refrescar qué proveedor redacta.
        if self.task_page is not None and self.stack.widget(row) is self.task_page                 and self.task_page.stack.currentIndex() == 0:
            self.task_page.refresh_info()
        if self.manual_page is not None and w is self.manual_page \
                and self.manual_page.stack.currentIndex() == 0:
            self.manual_page.refresh_info()

    # ------------------------------------------------------------ cierre
    def set_close_hooks(self, scheduled, cancel, in_flight) -> None:
        """`scheduled()` -> ids con envío programado; `cancel(id)` -> bool;
        `in_flight()` -> ids aprobados o programados sin resultado."""
        self._close_hooks = (scheduled, cancel, in_flight)

    def _notify_uncertain(self) -> None:
        from PySide6.QtWidgets import QMessageBox
        box = QMessageBox(self)
        box.setWindowTitle(t("Resultado incierto"))
        box.setTextFormat(Qt.PlainText)
        box.setText(t(UNCERTAIN_CLOSE))
        box.setIcon(QMessageBox.Warning)
        box.addButton(t("Entendido"), QMessageBox.AcceptRole)
        box.exec()

    def _finish_close(self) -> None:
        self._close_timer.stop()
        self._close_ok = True
        self.close()

    def closeEvent(self, event) -> None:
        if self._close_ok or self._close_hooks is None:
            self._close_timer.stop()
            event.accept()
            return
        if self._close_timer.isActive():      # ya esperando a que termine el envío
            event.ignore()
            return
        scheduled, cancel, in_flight = self._close_hooks
        try:
            pending = list(scheduled())
        except Exception:  # noqa: BLE001 - sin datos fiables, se trata como si no hubiera
            pending = []
        if pending:
            from gui.providers_page import ask
            if not ask(self, t("Envío programado"), t(SCHEDULED_ASK),
                       t("Cancelar envío y cerrar"), danger=True, no=t("Seguir abierto")):
                event.ignore()
                return
            for pid in pending:
                try:
                    cancel(pid)
                except Exception:  # noqa: BLE001 - si ya salió, queda "en vuelo" y se espera
                    pass
        try:
            flying = bool(in_flight())
        except Exception:  # noqa: BLE001
            flying = False
        if not flying:
            event.accept()
            return
        event.ignore()
        self.statusBar().showMessage(t(FINISHING_TEXT))
        self._close_started = self._clock()
        self._close_timer.start()

    def _check_in_flight(self) -> None:
        try:
            flying = bool(self._close_hooks[2]())
        except Exception:  # noqa: BLE001
            flying = False
        if not flying:
            self._finish_close()
        elif self._clock() - self._close_started >= self.close_wait_seconds:
            self._close_timer.stop()
            self._notify_uncertain()
            self._finish_close()

    # ------------------------------------------------------------ estado
    def apply_tokens(self, tokens: dict) -> None:
        self.chain.set_tokens(tokens)
        self.nav.setStyleSheet(theme.NAV_QSS.format(**tokens))
        if self.providers_page is not None:
            self.providers_page.apply_tokens(tokens)
        if self.task_page is not None:
            self.task_page.apply_tokens(tokens)
        if self.manual_page is not None:
            self.manual_page.apply_tokens(tokens)
        if self.batches_page is not None:
            self.batches_page.apply_tokens(tokens)

    def show_starting(self) -> None:
        self.lead.setText(t("Poniendo en marcha las piezas de Automato…"))
        self.banner.hide()
        self.failed = False
        self.check_btn.setText(t("Comprobar ahora"))
        self.check_btn.setEnabled(False)
        self.chain.set_state(*stations_from_status(None))

    def show_checking(self) -> None:
        self.check_btn.setEnabled(False)
        self.lead.setText(t("Comprobando cada pieza…"))

    def show_status(self, st: dict) -> None:
        self.banner.hide()
        self.failed = False
        self.check_btn.setText(t("Comprobar ahora"))
        self.check_btn.setEnabled(True)
        chain, net = stations_from_status(st)
        self.chain.set_state(chain, net)
        problems = [s for s in (*chain, net) if s.state == "fail"]
        self.lead.setText(
            t("Hay piezas detenidas. Cierra Automato y vuelve a abrirlo.") if problems else
            t("Todo en marcha. Cada correo pasa por estos pasos, en este orden, "
              "y nada sale sin tu aprobación."))
        gw = st.get("gateway", {})
        self.f_provider.setText(
            t("{proveedor}, {modelo}", proveedor=gw["provider"], modelo=gw["model"])
            if gw.get("provider") else t("Sin configurar"))
        sha = st.get("policy_sha256", "")
        self.f_policy.setText(t("Cargadas (huella {huella})", huella=sha[:12]) if sha
                              else t("Sin datos"))
        self.f_checked.setText(t("Hoy a las {hora}", hora=time.strftime("%H:%M:%S")))

    def show_error(self, message: str) -> None:
        self.failed = True
        self.check_btn.setText(t("Reintentar"))
        self.check_btn.setEnabled(True)
        self.chain.set_state(*stations_from_status(None, error=message))
        self.lead.setText(t("Automato no ha podido arrancar."))
        for f in (self.f_provider, self.f_policy, self.f_checked):
            f.setText("—")
        self.banner.setText(message)
        self.banner.show()

    def show_lost(self) -> None:
        self.show_error(t("Un proceso interno se ha detenido y Automato ha dejado de "
                          "funcionar de forma segura. Pulsa Reintentar para ponerlo en marcha "
                          "de nuevo."))
