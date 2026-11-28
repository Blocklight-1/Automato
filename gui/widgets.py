"""Piezas de la interfaz.

SEGURIDAD: todas las etiquetas se crean con `label()`, que fija Qt.PlainText.
Qt interpreta HTML de forma automática en QLabel; con texto plano, un texto
de la IA o del proveedor nunca puede mostrar enlaces ni formato engañoso.
Las pruebas recorren la ventana y comprueban que no hay ninguna etiqueta en
otro formato. Los tooltips sí interpretan HTML: solo llevan texto fijo.
"""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSizePolicy, QWidget

from core.i18n import t
from gui import theme


def label(text: str = "", role: str | None = None, *, wrap: bool = False) -> QLabel:
    lab = QLabel()
    lab.setTextFormat(Qt.PlainText)
    lab.setTextInteractionFlags(Qt.NoTextInteraction)
    lab.setText(text)
    lab.setWordWrap(wrap)
    if role:
        lab.setProperty("role", role)
    return lab


class SendingLine(QWidget):
    """Estado de los envíos automáticos y botón Pausar/Reanudar. Lo comparten
    Inicio, "Pedir a la IA" y "Escribir correo". Lee y escribe la política con
    `settings` (sending()/set_sending(paused=...)). Con `only_auto`, solo se
    ve si el modo es sin aprobación o si está en pausa."""
    changed = Signal()       # la pausa cambió: el resto de pantallas se refrescan

    def __init__(self, settings, *, only_auto: bool = False, parent=None):
        super().__init__(parent)
        self.settings, self.only_auto = settings, only_auto
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.line = label("", "muted", wrap=True)
        self.line.setMaximumWidth(520)
        self.btn = QPushButton(t("Pausar envíos automáticos"))
        self.btn.setProperty("variant", "quiet")
        self.btn.clicked.connect(self.toggle)
        row.addWidget(self.line)
        row.addWidget(self.btn)
        row.addStretch(1)
        self.refresh()

    def _set_role(self, role: str) -> None:
        self.line.setProperty("role", role)
        self.line.style().unpolish(self.line)
        self.line.style().polish(self.line)

    def refresh(self) -> None:
        from connectors.gmail.cli import MODE_TEXT
        if self.settings is None:
            self.line.setText("")
            self.btn.hide()
            self.setVisible(not self.only_auto)
            return
        try:
            s = self.settings.sending()
        except Exception:  # noqa: BLE001 - política ilegible: se avisa en Ajustes
            self.line.setText(t("Envío: no se pudo leer la política de seguridad."))
            self.btn.hide()
            self.setVisible(True)
            return
        text = t("Envío: {mode}", mode=t(MODE_TEXT[s["mode"]]).split(" — ")[0])
        if s["paused"]:
            text += t(". En pausa: no se enviará nada automáticamente.")
        self.line.setText(text)
        self._set_role("warn" if s["paused"] else "muted")
        self.btn.setText(t("Reanudar envíos automáticos") if s["paused"]
                         else t("Pausar envíos automáticos"))
        auto = s["mode"] in ("auto_manual", "auto_all")
        self.btn.setVisible(s["paused"] or auto)
        self.setVisible(not self.only_auto or s["paused"] or auto)

    def toggle(self) -> None:
        try:
            paused = self.settings.sending()["paused"]
            self.settings.set_sending(paused=not paused)
        except Exception as e:  # noqa: BLE001 - SettingsError u otro: se muestra en la línea
            self.line.setText(t("No se pudo cambiar la pausa: {error}", error=e))
            return
        self.refresh()
        self.changed.emit()


@dataclass
class Station:
    title: str    # qué es, en palabras del usuario
    role: str     # qué hace
    state: str    # ok | warn | fail | idle
    detail: str   # estado en una frase corta


class CustodyChain(QWidget):
    """La cadena de custodia: IA → Revisión → Tú → Gmail, con la salida a
    internet colgando de la revisión. Es información, no decoración: cada
    nodo muestra el estado real de su proceso. Se dibuja con QPainter
    (drawText no interpreta HTML)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.stations: list[Station] = []
        self.branch: Station | None = None
        self.tokens = theme.TOKENS["light"]
        self.setMinimumHeight(250)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setAccessibleName(t("Cadena de custodia"))

    def set_tokens(self, tokens: dict) -> None:
        self.tokens = tokens
        self.update()

    def set_state(self, stations: list[Station], branch: Station | None) -> None:
        self.stations, self.branch = stations, branch
        parts = [f"{s.title}: {s.detail}" for s in stations]
        if branch:
            parts.append(f"{branch.title}: {branch.detail}")
        self.setAccessibleDescription(". ".join(parts))
        self.update()

    # ------------------------------------------------------------ dibujo
    def _fonts(self):
        title = QFont(theme.DISPLAY_FONT)
        title.setPointSizeF(13)
        title.setWeight(QFont.DemiBold)
        small = QFont(theme.TEXT_FONT)
        small.setPointSizeF(9)
        body = QFont(theme.TEXT_FONT)
        body.setPointSizeF(9.5)
        body.setWeight(QFont.DemiBold)
        return title, small, body

    def _node(self, p: QPainter, c: QPointF, state: str) -> None:
        t = self.tokens
        color = QColor(t.get(state, t["idle"]))
        p.setPen(QPen(color, 2))
        p.setBrush(QColor(t["bg"]))
        p.drawEllipse(c, 11, 11)
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        if state == "fail":
            pen = QPen(color, 2.4)
            pen.setCapStyle(Qt.RoundCap)
            p.setPen(pen)
            p.drawLine(QPointF(c.x() - 4, c.y() - 4), QPointF(c.x() + 4, c.y() + 4))
            p.drawLine(QPointF(c.x() - 4, c.y() + 4), QPointF(c.x() + 4, c.y() - 4))
        elif state != "idle":
            p.drawEllipse(c, 6, 6)

    def _text(self, p, x, y, w, station: Station, fonts, compact: bool = False) -> None:
        t = self.tokens
        title, small, body = fonts
        p.setFont(title)
        p.setPen(QColor(t["ink"]))
        p.drawText(QRectF(x, y, w, 22), Qt.AlignLeft | Qt.TextSingleLine, station.title)
        p.setFont(small)
        p.setPen(QColor(t["ink2"]))
        role = p.boundingRect(QRectF(x, y + 23, w, 34), Qt.AlignLeft | Qt.TextWordWrap,
                              station.role)
        p.drawText(QRectF(x, y + 23, w, 34), Qt.AlignLeft | Qt.TextWordWrap, station.role)
        detail_y = role.bottom() + 4 if compact else y + 58
        p.setFont(body)
        p.setPen(QColor(t.get(station.state, t["ink2"])) if station.state in ("fail", "warn")
                 else QColor(t["ink"]))
        p.drawText(QRectF(x, detail_y, w, 36), Qt.AlignLeft | Qt.TextWordWrap, station.detail)

    def paintEvent(self, _event) -> None:
        if not self.stations:
            return
        t = self.tokens
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        fonts = self._fonts()
        n = len(self.stations)
        left, top = 12.0, 18.0
        step = (self.width() - left - 24) / n
        centers = [QPointF(left + 11 + i * step, top) for i in range(n)]
        # Tramos entre nodos: continuos si ambos extremos están en marcha.
        for a, b, sa, sb in zip(centers, centers[1:], self.stations, self.stations[1:]):
            live = sa.state in ("ok", "warn") and sb.state in ("ok", "warn")
            pen = QPen(QColor(t["ink2"] if live else t["line"]), 2)
            if not live:
                pen.setStyle(Qt.DashLine)
            p.setPen(pen)
            p.drawLine(QPointF(a.x() + 15, a.y()), QPointF(b.x() - 15, b.y()))
            # punta de flecha: el sentido en que viaja una propuesta
            tip = QPointF(b.x() - 16, b.y())
            p.drawLine(tip, QPointF(tip.x() - 6, tip.y() - 4))
            p.drawLine(tip, QPointF(tip.x() - 6, tip.y() + 4))
        for c, s in zip(centers, self.stations):
            self._node(p, c, s.state)
            self._text(p, c.x() - 11, c.y() + 22, step - 24, s, fonts)
        if self.branch is not None and n >= 2:
            # La salida a internet cuelga de la revisión (índice 1).
            c = centers[1]
            y = top + 140
            pen = QPen(QColor(t["line"]), 2, Qt.DotLine)
            p.setPen(pen)
            p.drawLine(QPointF(c.x(), c.y() + 112), QPointF(c.x(), y - 14))
            bc = QPointF(c.x(), y)
            self._node(p, bc, self.branch.state)
            self._text(p, bc.x() + 22, y - 10, step * 2 - 40, self.branch, fonts, compact=True)
        p.end()
