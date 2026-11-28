"""Carga segura de PySide6 (solo en el proceso del Supervisor).

Reglas:
* PySide6 se carga SOLO desde paths.GUI_LIBS_DIR, que instala
  tools/setup_gui.py (hashes y firmas verificados) y deja un manifiesto.
* Antes de importar Qt se eliminan las variables de entorno QT_*/QML*: con
  ellas se podría cambiar la plataforma, cargar plugins de otras rutas o
  activar depuración remota de QML.
* La ruta de plugins se fija a la carpeta instalada antes de crear la
  aplicación.
* Fase 5 (paso 4): en CADA arranque, antes de importar Qt, se comprueba el
  SHA-256 de todo el código de la carpeta (dll, pyd, exe, py...) con el RECORD
  de los wheels, cuyo propio SHA-256 está fijado aquí. Un archivo de código que
  no esté en el RECORD (p. ej., un plugin añadido) se rechaza. Los __pycache__
  se borran y no se vuelven a crear: Python se fía de un .pyc por la fecha y
  el tamaño del .py, no por su contenido.
"""
from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import os
import shutil
import sys
from pathlib import Path

from core import paths
from core.i18n import t


class QtUnavailable(RuntimeError):
    pass


_ENV_PREFIXES = ("QT_", "QML", "QV4_", "QSG_")

# SHA-256 de los RECORD de los wheels de PySide6 6.12.0 (instalados por
# tools/setup_gui.py desde wheels con SHA-256 fijado). Cambian con la versión.
RECORD_SHA256 = {
    "pyside6_essentials-6.12.0.dist-info/RECORD":
        "8a82c1c5f1b0ee78b4925f26a94d0afb46a096fb0104608f25897ad08213c553",
    "shiboken6-6.12.0.dist-info/RECORD":
        "110309bd873d926f515b2278bcc7573f53bfaed2f333524acfee92ef2328ea9e",
}
# Lo que Windows, Python o Qt pueden cargar como código o configuración.
CODE_SUFFIXES = frozenset({".dll", ".pyd", ".exe", ".py", ".pyc", ".pyo", ".pth", ".conf"})


def scrub_qt_env(environ=os.environ) -> list[str]:
    removed = [k for k in environ if k.upper().startswith(_ENV_PREFIXES)]
    for k in removed:
        del environ[k]
    return sorted(removed)


def check_install(folder: Path = paths.GUI_LIBS_DIR) -> dict:
    manifest = folder / "automato_manifest.json"
    if not manifest.is_file():
        raise QtUnavailable(
            t("No está instalada la interfaz gráfica (falta {manifest}). "
              "Instálela con: python -I tools\\setup_gui.py", manifest=manifest))
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise QtUnavailable(t("Manifiesto de la interfaz ilegible: {exc}", exc=exc)) from exc
    if data.get("pyside6_version") != paths.PYSIDE6_VERSION:
        raise QtUnavailable(
            t("Versión de PySide6 instalada ({instalada}) distinta de la esperada "
              "({esperada}). Reinstálela con tools\\setup_gui.py",
              instalada=data.get("pyside6_version"), esperada=paths.PYSIDE6_VERSION))
    return data


def _expected_code(folder: Path, records: dict[str, str]) -> dict[str, tuple[str, int]]:
    expected: dict[str, tuple[str, int]] = {}
    for rel, pinned in records.items():
        try:
            raw = (folder / rel).read_bytes()
        except OSError:
            raise QtUnavailable(t("Falta {rel} en la interfaz instalada", rel=rel)) from None
        if hashlib.sha256(raw).hexdigest() != pinned:
            raise QtUnavailable(t("{rel} no coincide con el instalado. Reinstale la interfaz.",
                                  rel=rel))
        for row in csv.reader(io.StringIO(raw.decode("utf-8"))):
            if len(row) != 3 or not row[1]:
                continue   # la línea del propio RECORD no lleva hash
            name = row[0].replace("\\", "/")
            if "__pycache__/" in name or Path(name).suffix.lower() not in CODE_SUFFIXES:
                continue
            alg, _, digest = row[1].partition("=")
            if alg != "sha256":
                raise QtUnavailable(t("{rel}: algoritmo inesperado", rel=rel))
            expected[name.lower()] = (digest, int(row[2]))
    return expected


def verify_code(folder: Path = paths.GUI_LIBS_DIR, records: dict[str, str] = RECORD_SHA256) -> int:
    """Comprueba el código de `folder` con los RECORD. Devuelve cuántos archivos.

    Lanza QtUnavailable si falta, sobra o ha cambiado algún archivo de código."""
    expected = _expected_code(folder, records)
    for cache in [p for p in folder.rglob("__pycache__") if p.is_dir()]:
        shutil.rmtree(cache)
    seen = 0
    for p in folder.rglob("*"):
        if p.suffix.lower() not in CODE_SUFFIXES or not p.is_file():
            continue
        rel = p.relative_to(folder).as_posix()
        want = expected.get(rel.lower())
        if want is None:
            raise QtUnavailable(t("Archivo de código no esperado en la interfaz: {rel}", rel=rel))
        digest, size = want
        if p.stat().st_size != size:
            raise QtUnavailable(t("Archivo de la interfaz modificado: {rel}", rel=rel))
        with open(p, "rb") as fh:
            got = hashlib.file_digest(fh, "sha256").digest()
        if base64.urlsafe_b64encode(got).rstrip(b"=").decode("ascii") != digest:
            raise QtUnavailable(t("Archivo de la interfaz modificado: {rel}", rel=rel))
        seen += 1
    if seen != len(expected):
        raise QtUnavailable(t("Faltan archivos de la interfaz. Reinstálela con "
                              "tools\\setup_gui.py"))
    return seen


def load(folder: Path = paths.GUI_LIBS_DIR):
    """Importa PySide6 desde `folder` y devuelve el módulo QtWidgets."""
    check_install(folder)
    verify_code(folder)
    # Sin .pyc en la carpeta de Qt: ver verify_code().
    sys.dont_write_bytecode = True
    root = folder.resolve()
    preloaded = sys.modules.get("PySide6")
    if preloaded is not None and not Path(preloaded.__file__).resolve().is_relative_to(root):
        raise QtUnavailable(t("PySide6 ya estaba cargado desde otra carpeta"))
    scrub_qt_env()
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    import PySide6
    from PySide6 import QtCore, QtGui, QtWidgets  # noqa: F401
    for mod in (PySide6, QtCore, QtGui, QtWidgets):
        if not Path(mod.__file__).resolve().is_relative_to(root):
            raise QtUnavailable(t("{modulo} se cargó desde fuera de {root}",
                                  modulo=mod.__name__, root=root))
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
