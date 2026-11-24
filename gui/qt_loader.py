"""Carga segura de PySide6 (solo en el proceso del Supervisor).

Reglas:
* PySide6 se carga SOLO desde paths.GUI_LIBS_DIR, que instala
  tools/setup_gui.py (hashes y firmas verificados) y deja un manifiesto.
* Antes de importar Qt se eliminan las variables de entorno QT_*/QML*: con
  ellas se podría cambiar la plataforma, cargar plugins de otras rutas o
  activar depuración remota de QML.
* La ruta de plugins se fija a la carpeta instalada antes de crear la
  aplicación.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from core import paths


class QtUnavailable(RuntimeError):
    pass


_ENV_PREFIXES = ("QT_", "QML", "QV4_", "QSG_")


def scrub_qt_env(environ=os.environ) -> list[str]:
    removed = [k for k in environ if k.upper().startswith(_ENV_PREFIXES)]
    for k in removed:
        del environ[k]
    return sorted(removed)


def check_install(folder: Path = paths.GUI_LIBS_DIR) -> dict:
    manifest = folder / "automato_manifest.json"
    if not manifest.is_file():
        raise QtUnavailable(
            f"No está instalada la interfaz gráfica (falta {manifest}). "
            "Instálela con: python -I tools\\setup_gui.py")
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise QtUnavailable(f"Manifiesto de la interfaz ilegible: {exc}") from exc
    if data.get("pyside6_version") != paths.PYSIDE6_VERSION:
        raise QtUnavailable(
            f"Versión de PySide6 instalada ({data.get('pyside6_version')}) distinta de la "
            f"esperada ({paths.PYSIDE6_VERSION}). Reinstálela con tools\\setup_gui.py")
    return data


def load(folder: Path = paths.GUI_LIBS_DIR):
    """Importa PySide6 desde `folder` y devuelve el módulo QtWidgets."""
    check_install(folder)
    root = folder.resolve()
    preloaded = sys.modules.get("PySide6")
    if preloaded is not None and not Path(preloaded.__file__).resolve().is_relative_to(root):
        raise QtUnavailable("PySide6 ya estaba cargado desde otra carpeta")
    scrub_qt_env()
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    import PySide6
    from PySide6 import QtCore, QtGui, QtWidgets  # noqa: F401
    for mod in (PySide6, QtCore, QtGui, QtWidgets):
        if not Path(mod.__file__).resolve().is_relative_to(root):
            raise QtUnavailable(f"{mod.__name__} se cargó desde fuera de {root}")
    lock_plugin_paths(root)
    return QtWidgets


def lock_plugin_paths(root: Path = paths.GUI_LIBS_DIR) -> None:
    """Deja como única ruta de plugins la de la carpeta instalada.

    Se llama antes y después de crear QApplication: al crearla, Qt añade la
    carpeta del ejecutable (C:\\Python314, solo escribible por administradores).
    El plugin de plataforma se carga durante esa creación; los demás, después.
    """
    from PySide6 import QtCore
    QtCore.QCoreApplication.setLibraryPaths([str(root.resolve() / "PySide6" / "plugins")])
