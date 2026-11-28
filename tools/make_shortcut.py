"""Crea el acceso directo "Automato" en el escritorio del usuario.

Uso (terminal normal):  python -I tools\\make_shortcut.py

Abre la interfaz sin consola: pythonw.exe -I main.py, con el icono del tomate.
Usa el objeto COM WScript.Shell de Windows a través de PowerShell; las rutas
se pasan como variables de entorno, nunca dentro del texto del script.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import i18n, paths  # noqa: E402  (solo biblioteca estándar)
from core.i18n import t  # noqa: E402
PYTHONW = Path(sys.executable).with_name("pythonw.exe")
ICON = ROOT / "gui" / "assets" / "automato.ico"

SCRIPT = (
    "$ErrorActionPreference='Stop';"
    "$d=[Environment]::GetFolderPath('Desktop');"
    "$s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $d 'Automato.lnk'));"
    "$s.TargetPath=$env:AUT_TARGET; $s.Arguments='-I main.py';"
    "$s.WorkingDirectory=$env:AUT_ROOT; $s.IconLocation=$env:AUT_ICON;"
    "$s.Description='Automato'; $s.Save(); Write-Output (Join-Path $d 'Automato.lnk')"
)


def main() -> int:
    i18n.init(paths.production_data().config_dir)
    for p in (PYTHONW, ICON, ROOT / "main.py"):
        if not p.is_file():
            print(t("ERROR: no existe {path}", path=p))
            return 1
    env = dict(os.environ, AUT_TARGET=str(PYTHONW), AUT_ROOT=str(ROOT), AUT_ICON=str(ICON))
    res = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", SCRIPT],
                         capture_output=True, text=True, env=env, timeout=60)
    if res.returncode != 0:
        print(f"ERROR: {res.stderr.strip()}")
        return 1
    print(t("Acceso directo creado: {path}", path=res.stdout.strip()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
