"""Aviso de responsabilidad del primer arranque y datos de autoría (Fase 6, paso 1).

Decisión del usuario (2026-11-27): Automato es open source (Apache-2.0), se
ofrece sin garantías y cada usuario es el único responsable de lo que haga con
él. El aviso se acepta una vez por versión del texto: si el texto cambia, se
sube TERMS_VERSION y se vuelve a pedir.
"""
from __future__ import annotations

from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QPushButton, QVBoxLayout

from core.i18n import N_, t
from gui.widgets import label

TERMS_VERSION = "2026-11-27"

AUTHOR = "Blocklight"
AUTHOR_GITHUB = "Blocklight-1"
# Vacío hasta que exista el repositorio público (no se inventa la dirección).
REPO_URL = ""

TERMS_TITLE = N_("Antes de empezar")
TERMS_PARAGRAPHS = (
    N_("Automato es software libre y gratuito, con licencia Apache 2.0. "
       "Se ofrece tal cual, sin garantías de ningún tipo."),
    N_("Tú eres el único responsable de lo que hagas con Automato: de los correos que "
       "envíes, de a quién se los envíes y de cumplir las leyes que te apliquen, como el "
       "RGPD o la LSSI si envías comunicaciones comerciales. Su autor no responde de los "
       "daños que cause su uso, hasta donde lo permita la ley."),
    N_("Por defecto, ningún correo sale sin tu aprobación."),
)
TERMS_CHECK = N_("He leído el aviso y uso Automato bajo mi responsabilidad")
TERMS_ACCEPT = N_("Aceptar y empezar")
TERMS_QUIT = N_("Salir")


# Aviso de marcas (2026-11-28): nombrar productos ajenos para decir con qué es
# compatible Automato es un uso descriptivo; el aviso deja claro que no hay
# relación con sus dueños. También en README y NOTICE.
TRADEMARKS = N_("Microsoft, Excel, Outlook y Windows son marcas de Microsoft Corporation. "
                "Google y Gmail son marcas de Google LLC. NVIDIA es una marca de NVIDIA "
                "Corporation. Anthropic es una marca de Anthropic, PBC. Thunderbird es una "
                "marca de la Mozilla Foundation. Automato es un proyecto independiente y no "
                "está afiliado, patrocinado ni respaldado por ninguna de ellas.")


def about_text() -> str:
    text = t("Creado por {autor} (GitHub: {github}). Licencia Apache 2.0: puedes "
             "usarlo, cambiarlo y compartirlo, siempre que conserves el archivo NOTICE con "
             "la atribución al creador original. Se ofrece sin garantías y lo usas bajo tu "
             "responsabilidad.", autor=AUTHOR, github=AUTHOR_GITHUB)
    if REPO_URL:
        text += t(" Repositorio original: {url}", url=REPO_URL)
    return text + "\n\n" + t(TRADEMARKS)


class TermsDialog(QDialog):
    """"Salir" es el botón por defecto; "Aceptar" no se habilita hasta marcar la casilla."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Automato")
        self.setModal(True)
        v = QVBoxLayout(self)
        v.setContentsMargins(22, 20, 22, 18)
        v.setSpacing(10)
        v.addWidget(label(t(TERMS_TITLE), "h2"))
        for i, text in enumerate(TERMS_PARAGRAPHS):
            p = label(t(text), "muted" if i == len(TERMS_PARAGRAPHS) - 1 else None, wrap=True)
            p.setMinimumWidth(460)
            v.addWidget(p)
        v.addSpacing(4)
        self.checkbox = QCheckBox(t(TERMS_CHECK))
        v.addWidget(self.checkbox)
        row = QHBoxLayout()
        row.addStretch(1)
        self.quit_btn = QPushButton(t(TERMS_QUIT))
        self.quit_btn.setProperty("variant", "quiet")
        self.ok_btn = QPushButton(t(TERMS_ACCEPT))
        self.ok_btn.setEnabled(False)
        row.addWidget(self.quit_btn)
        row.addWidget(self.ok_btn)
        v.addLayout(row)
        self.quit_btn.setDefault(True)
        self.ok_btn.setAutoDefault(False)
        self.checkbox.toggled.connect(self.ok_btn.setEnabled)
        self.quit_btn.clicked.connect(self.reject)
        self.ok_btn.clicked.connect(self.accept)


def ensure_terms(settings, dialog_factory=TermsDialog) -> bool:
    """True si el aviso vigente ya estaba aceptado o se acepta ahora."""
    if settings.ui().get("terms_version") == TERMS_VERSION:
        return True
    dlg = dialog_factory()
    if dlg.exec() != QDialog.Accepted or not dlg.checkbox.isChecked():
        return False
    settings.accept_terms(TERMS_VERSION)
    return True
