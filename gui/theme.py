"""Tema visual de Automato: sigue el modo claro u oscuro de Windows.

Idea: una "cadena de custodia" sobria. Tinta azul fría sobre papel frío,
rotulación técnica (Bahnschrift, incluida en Windows) para los títulos y
Segoe UI Variable para el texto. Los colores de estado son los únicos vivos.
Sin fuentes ni recursos externos.
"""
from __future__ import annotations

from pathlib import Path

# El tomate dorado es el único elemento cálido de la interfaz: todo lo demás
# es tinta azul fría. Aparece solo como icono de la ventana y en el raíl.
LOGO = Path(__file__).resolve().parent / "assets" / "automato.png"

TOKENS = {
    "light": {
        "bg": "#EEF1F4", "rail": "#E3E8ED", "surface": "#FFFFFF", "line": "#C9D1DA",
        "ink": "#1B2633", "ink2": "#566475", "muted": "#8E99A6",
        "accent": "#2847C9", "accent_hover": "#1F39A6", "on_accent": "#FFFFFF",
        "ok": "#1E8455", "warn": "#A86E12", "fail": "#B9372A", "idle": "#9AA5B1",
        "fail_bg": "#F8E3E0", "warn_bg": "#FAF0DD",
    },
    "dark": {
        "bg": "#141A21", "rail": "#10151B", "surface": "#1C242D", "line": "#33404D",
        "ink": "#E4E9EF", "ink2": "#9BA9B8", "muted": "#64717F",
        "accent": "#7C94FF", "accent_hover": "#9AAEFF", "on_accent": "#0E1420",
        "ok": "#4CC28B", "warn": "#E2A84B", "fail": "#F07A6E", "idle": "#5D6A78",
        "fail_bg": "#3A2224", "warn_bg": "#352C1C",
    },
}

DISPLAY_FONT = "Bahnschrift"
TEXT_FONT = "Segoe UI Variable Text"

QSS = """
QMainWindow, QWidget#content {{ background: {bg}; }}
QWidget#rail {{ background: {rail}; }}
QLabel {{ color: {ink}; }}
QLabel[role="brand"] {{ font-family: "{display}"; font-size: 15pt; font-weight: 600;
    color: {ink}; padding: 2px 0 0 0; }}
QLabel[role="h1"] {{ font-family: "{display}"; font-size: 21pt; font-weight: 600; }}
QLabel[role="lead"] {{ color: {ink2}; font-size: 10.5pt; }}
QLabel[role="muted"] {{ color: {ink2}; }}
QLabel[role="key"] {{ color: {ink2}; }}
QLabel[role="banner"] {{ background: {fail_bg}; color: {fail}; padding: 10px 12px;
    border-left: 3px solid {fail}; }}
QPushButton {{ background: {accent}; color: {on_accent}; border: 2px solid {accent};
    padding: 7px 18px; font-weight: 600; border-radius: 3px; }}
QPushButton:hover {{ background: {accent_hover}; border-color: {accent_hover}; }}
QPushButton:focus {{ border-color: {ink}; }}
QPushButton:disabled {{ background: {line}; border-color: {line}; color: {muted}; }}
QToolTip {{ background: {surface}; color: {ink}; border: 1px solid {line}; }}
QPushButton[variant="quiet"] {{ background: transparent; color: {accent};
    border: 2px solid {line}; }}
QPushButton[variant="quiet"]:hover {{ border-color: {accent}; background: transparent; }}
QPushButton[variant="quiet"]:focus {{ border-color: {ink}; }}
QPushButton[variant="danger"] {{ background: transparent; color: {fail};
    border: 2px solid {line}; }}
QPushButton[variant="danger"]:hover {{ border-color: {fail}; background: transparent; }}
QPushButton[variant="danger"]:focus {{ border-color: {ink}; }}
QPushButton[variant="quiet"]:disabled, QPushButton[variant="danger"]:disabled {{
    color: {muted}; background: transparent; border-color: {line}; }}
QLineEdit, QSpinBox {{ background: {surface}; color: {ink}; border: 1px solid {line};
    padding: 5px 7px; border-radius: 3px; selection-background-color: {accent};
    selection-color: {on_accent}; }}
QLineEdit:focus, QSpinBox:focus {{ border: 1px solid {accent}; }}
QPlainTextEdit {{ background: {surface}; color: {ink}; border: 1px solid {line};
    padding: 6px; selection-background-color: {accent}; selection-color: {on_accent}; }}
QPlainTextEdit:focus {{ border: 1px solid {accent}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {line}; border-radius: 3px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {muted}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QCheckBox, QRadioButton {{ color: {ink}; spacing: 8px; }}
QDialog {{ background: {bg}; }}
QFrame[role="divider"] {{ background: {line}; max-width: 1px; min-width: 1px; }}
QLabel[role="h2"] {{ font-family: "{display}"; font-size: 15pt; font-weight: 600; }}
QLabel[role="h3"] {{ font-family: "{display}"; font-size: 11.5pt; font-weight: 600; }}
QLabel[role="note"] {{ color: {ink2}; font-size: 9pt; }}
QLabel[role="ok"] {{ color: {ok}; font-weight: 600; }}
QLabel[role="warn"] {{ color: {warn}; font-weight: 600; }}
QLabel[role="info"] {{ background: {surface}; color: {ink}; padding: 9px 12px;
    border-left: 3px solid {accent}; }}
"""

# El menú lleva su propia hoja: la de la aplicación no colorea el interior de
# la lista (comprobado con Qt 6.12 y el estilo Fusion).
NAV_QSS = """
QListWidget {{ border: none; background: {rail}; outline: none; font-size: 10.5pt; }}
QListWidget::item {{ padding: 9px 14px; color: {ink2}; border-left: 3px solid transparent; }}
QListWidget::item:hover {{ color: {ink}; }}
QListWidget::item:selected {{ color: {ink}; background: {bg}; border-left: 3px solid {accent}; }}
QListWidget::item:disabled {{ color: {muted}; }}
"""

# Listas dentro de las páginas (proveedores, modelos).
LIST_QSS = """
QListWidget {{ border: 1px solid {line}; background: {surface}; outline: none; }}
QListWidget::item {{ padding: 7px 10px; color: {ink}; border-left: 3px solid transparent; }}
QListWidget::item:selected {{ background: {bg}; color: {ink}; border-left: 3px solid {accent}; }}
QListWidget:focus {{ border: 1px solid {accent}; }}
"""

# Columna de proveedores: sin caja, se lee como una lista de la página.
COLUMN_QSS = """
QListWidget {{ border: none; background: transparent; outline: none; }}
QListWidget::item {{ padding: 8px 10px; color: {ink2}; border-left: 3px solid transparent; }}
QListWidget::item:selected {{ background: {surface}; color: {ink}; border-left: 3px solid {accent}; }}
QListWidget::item:hover {{ color: {ink}; }}
"""


# Pantalla "Pedir a la IA": la hoja del borrador.
TASK_QSS = """
QFrame#sheet {{ background: {surface}; border: 1px solid {line};
    border-left: 3px solid {accent}; }}
QFrame#rule {{ background: {line}; border: none; }}
QPlainTextEdit#sheetbody {{ background: {surface}; color: {ink}; border: none; padding: 0; }}
QLineEdit#sheetfield {{ border: none; border-bottom: 1px solid {line};
    background: {surface}; padding: 4px 0; border-radius: 0; }}
QLineEdit#sheetfield:focus {{ border-bottom: 1px solid {accent}; }}
QPlainTextEdit#sheetbody:focus {{ border: none; }}
QLabel[role="subject"] {{ font-family: "{display}"; font-size: 13pt; font-weight: 600; }}
QLabel[role="warnbox"] {{ background: {warn_bg}; color: {ink}; padding: 9px 12px;
    border-left: 3px solid {warn}; }}
""".replace("{display}", DISPLAY_FONT)


def scheme_of(app) -> str:
    from PySide6.QtCore import Qt
    return "dark" if app.styleHints().colorScheme() == Qt.ColorScheme.Dark else "light"


def apply(app, scheme: str | None = None) -> dict:
    """Aplica paleta, hoja de estilo y fuentes. Devuelve los tokens usados."""
    from PySide6.QtGui import QColor, QFont, QPalette
    t = TOKENS[scheme or scheme_of(app)]
    app.setStyle("Fusion")  # respeta la paleta propia en claro y oscuro
    pal = QPalette()
    roles = {
        QPalette.Window: t["bg"], QPalette.WindowText: t["ink"], QPalette.Base: t["surface"],
        QPalette.AlternateBase: t["rail"], QPalette.Text: t["ink"],
        QPalette.Button: t["surface"], QPalette.ButtonText: t["ink"],
        QPalette.Highlight: t["accent"], QPalette.HighlightedText: t["on_accent"],
        QPalette.ToolTipBase: t["surface"], QPalette.ToolTipText: t["ink"],
        QPalette.PlaceholderText: t["muted"], QPalette.Link: t["accent"],
        # Bordes de casillas y botones de opción (Fusion): visibles en ambos temas.
        QPalette.Light: t["line"], QPalette.Midlight: t["line"], QPalette.Mid: t["muted"],
        QPalette.Dark: t["muted"], QPalette.Shadow: t["bg"],
    }
    for role, color in roles.items():
        pal.setColor(role, QColor(color))
    pal.setColor(QPalette.Disabled, QPalette.Text, QColor(t["muted"]))
    pal.setColor(QPalette.Disabled, QPalette.WindowText, QColor(t["muted"]))
    app.setPalette(pal)
    font = QFont(TEXT_FONT)
    font.setPointSizeF(10)
    app.setFont(font)
    app.setStyleSheet(QSS.format(display=DISPLAY_FONT, **t))
    return t
