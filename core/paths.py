"""Rutas de Automato.

Separación deliberada:
- CODE_ROOT: el código (C:\\dev\\Automato). Sin secretos ni datos de ejecución.
- Datos de ejecución en %LOCALAPPDATA%\\Automato (fuera de OneDrive, no se sincroniza).
- RUNTIME_DIR: Python embebido que usa el AI Worker dentro del AppContainer.

Las pruebas usan un DataPaths propio en un directorio temporal para no tocar
los datos reales.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

CODE_ROOT = Path(__file__).resolve().parent.parent

PYTHON_EMBED_VERSION = "3.14.5"
PYTHON_EMBED_NAME = f"python-{PYTHON_EMBED_VERSION}-embed-amd64"


def local_appdata() -> Path:
    value = os.environ.get("LOCALAPPDATA")
    if not value:
        raise RuntimeError("LOCALAPPDATA no está definido")
    return Path(value)


APP_HOME = local_appdata() / "Automato"
RUNTIME_DIR = APP_HOME / "runtime" / PYTHON_EMBED_NAME
RUNTIME_PYTHON = RUNTIME_DIR / "python.exe"

# Interfaz gráfica (Fase 3): PySide6-Essentials, solo para el Supervisor.
# Nunca se añade al Python embebido del AI Worker. Ver tools/setup_gui.py.
PYSIDE6_VERSION = "6.12.0"
GUI_LIBS_DIR = APP_HOME / "gui-libs" / f"pyside6-{PYSIDE6_VERSION}"

# Nombre del perfil AppContainer de producción. Las pruebas usan otro nombre
# para que los permisos concedidos a los fixtures de prueba no alcancen
# nunca al contenedor de producción.
PRODUCTION_APPCONTAINER = "Automato.AIWorker"


@dataclass(frozen=True)
class DataPaths:
    """Directorios de datos de una instancia (producción o prueba)."""

    root: Path

    @property
    def audit_dir(self) -> Path:
        return self.root / "audit"

    @property
    def config_dir(self) -> Path:
        return self.root / "config"

    @property
    def state_dir(self) -> Path:
        return self.root / "state"

    @property
    def logs_dir(self) -> Path:
        return self.root / "logs"

    @property
    def connector_dir(self) -> Path:
        # Datos privados del conector (en la Fase 4: token OAuth cifrado).
        return self.root / "connector"

    @property
    def attachments_dir(self) -> Path:
        # Paso 5: copias congeladas de los adjuntos (<sha256>), de corta vida.
        return self.root / "attachments"

    @property
    def tables_dir(self) -> Path:
        # Fase 6 (paso 3): tablas guardadas, cifradas con DPAPI (core/table_store.py).
        return self.root / "tables"

    @property
    def batches_dir(self) -> Path:
        # Fase 6 (paso 4b): estado de los lotes, cifrado (core/batch_store.py).
        return self.root / "batches"

    @property
    def policy_file(self) -> Path:
        return self.config_dir / "policy.json"

    def all_dirs(self) -> list[Path]:
        return [self.root, self.audit_dir, self.config_dir, self.state_dir,
                self.logs_dir, self.connector_dir, self.attachments_dir, self.tables_dir,
                self.batches_dir]


def production_data() -> DataPaths:
    return DataPaths(APP_HOME / "data")
