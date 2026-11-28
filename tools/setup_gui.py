"""Instala PySide6-Essentials para la interfaz gráfica (Fase 3).

Uso (desde la raíz del proyecto, en una terminal normal de Windows):
    python -I tools/setup_gui.py

Qué hace:
1. Descarga SOLO desde files.pythonhosted.org (PyPI) los dos paquetes fijados
   (PySide6-Essentials y shiboken6), con tamaño y SHA-256 fijados en este
   archivo. Si algo no coincide, aborta sin instalar nada.
2. Extrae cada .whl (un zip) en un directorio de preparación nuevo, rechazando
   rutas absolutas, "..", enlaces, nombres repetidos y carpetas de nivel
   superior no esperadas, con límites de tamaño (contra bombas zip).
   No usa pip ni ejecuta nada de lo descargado durante la instalación.
3. Exige que cada .dll/.pyd/.exe tenga firma Authenticode válida de
   The Qt Company Oy o de Microsoft Corporation. Si alguno falla, aborta.
4. Comprueba en un proceso aparte que QtCore, QtGui y QtWidgets se importan
   desde la carpeta instalada, y mide el espacio en disco.
5. Mueve el resultado a %LOCALAPPDATA%\\Automato\\gui-libs\\pyside6-<versión>
   con la ACL restrictiva de Automato y escribe automato_manifest.json.

Solo lo usa el Supervisor (Python del sistema). Nunca el AI Worker.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import paths  # noqa: E402
from core import winsec  # noqa: E402
from core.i18n import t  # noqa: E402
from gui import qt_loader  # noqa: E402

ALLOWED_URL_PREFIX = "https://files.pythonhosted.org/packages/"
# Firmantes admitidos (comparación exacta, como los escribe el certificado).
ALLOWED_SIGNERS = ("The QT Company Oy", "Microsoft Corporation")


@dataclass(frozen=True)
class Wheel:
    name: str
    url: str
    size: int
    sha256: str
    top_level: frozenset[str]  # carpetas de primer nivel permitidas
    max_unpacked: int          # bytes descomprimidos como máximo
    max_members: int

    @property
    def filename(self) -> str:
        return self.url.rsplit("/", 1)[1]


# Datos verificados en pypi.org/pypi/<paquete>/json el 2026-11-24.
_V = paths.PYSIDE6_VERSION
WHEELS = (
    Wheel(
        name="shiboken6",
        url=("https://files.pythonhosted.org/packages/2a/b6/"
             "bee97e7a2edeab72aafabb46ee5adc939790a638d107860b4cad7a20e407/"
             f"shiboken6-{_V}-cp310-abi3-win_amd64.whl"),
        size=1_265_476,
        sha256="a1906cb8116869178c64b6bab52623bbc8b4ceed7b30bfc3c9aa0f6e67f6438e",
        top_level=frozenset({"shiboken6", f"shiboken6-{_V}.dist-info"}),
        max_unpacked=20 * 1024 * 1024,
        max_members=500,
    ),
    Wheel(
        name="PySide6-Essentials",
        url=("https://files.pythonhosted.org/packages/03/61/"
             "9a7e32a37b224f68506785bfb0f288d516098ec71681782d72b695a6c95d/"
             f"pyside6_essentials-{_V}-cp310-abi3-win_amd64.whl"),
        size=82_153_795,
        sha256="c9a95102aa23c1f86516a30d5a9be37552d324eee7e567eb7508973f1218cb42",
        top_level=frozenset({"PySide6", f"pyside6_essentials-{_V}.dist-info"}),
        max_unpacked=400 * 1024 * 1024,
        max_members=5000,
    ),
)

_WIN_RESERVED = {"con", "prn", "aux", "nul",
                 *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


class InstallError(RuntimeError):
    pass


def sha256_file(path: Path) -> str:
    sha = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            sha.update(chunk)
    return sha.hexdigest()


def download(wheel: Wheel, dest: Path, opener=urllib.request.urlopen) -> None:
    """Descarga con tamaño máximo exacto y verifica el SHA-256 fijado."""
    if not wheel.url.startswith(ALLOWED_URL_PREFIX):
        raise InstallError(t("URL de descarga no permitida"))
    sha = hashlib.sha256()
    size = 0
    with opener(wheel.url, timeout=60) as resp, open(dest, "wb") as out:
        final = resp.geturl() if hasattr(resp, "geturl") else wheel.url
        if not final.startswith(ALLOWED_URL_PREFIX):
            raise InstallError(t("La descarga fue redirigida fuera de PyPI"))
        while True:
            chunk = resp.read(1 << 16)
            if not chunk:
                break
            size += len(chunk)
            if size > wheel.size:
                raise InstallError(t("{file}: mayor de lo esperado; abortado", file=wheel.filename))
            sha.update(chunk)
            out.write(chunk)
    check_file(wheel, dest, size=size, digest=sha.hexdigest())


def check_file(wheel: Wheel, path: Path, *, size: int | None = None,
               digest: str | None = None) -> None:
    size = path.stat().st_size if size is None else size
    digest = sha256_file(path) if digest is None else digest
    if size != wheel.size:
        raise InstallError(t("{file}: tamaño {size}, se esperaba {expected}", file=wheel.filename, size=size, expected=wheel.size))
    if digest != wheel.sha256:
        raise InstallError(t("{file}: SHA-256 no coincide ({digest})", file=wheel.filename, digest=digest))


def _check_member(name: str, info: zipfile.ZipInfo, allowed_top: frozenset[str]) -> PurePosixPath:
    if "\\" in name or ":" in name or "\x00" in name:
        raise InstallError(t("Nombre no permitido en el paquete: {name}", name=repr(name)))
    p = PurePosixPath(name)
    if p.is_absolute() or not p.parts or any(part in ("", ".", "..") for part in p.parts):
        raise InstallError(t("Ruta sospechosa en el paquete: {name}", name=repr(name)))
    for part in p.parts:
        if part.split(".")[0].lower() in _WIN_RESERVED or part.endswith((" ", ".")):
            raise InstallError(t("Nombre reservado de Windows en el paquete: {name}", name=repr(name)))
    if p.parts[0] not in allowed_top:
        raise InstallError(t("Carpeta no esperada en el paquete: {name}", name=repr(p.parts[0])))
    mode = info.external_attr >> 16
    if stat.S_ISLNK(mode):
        raise InstallError(t("Enlace simbólico en el paquete: {name}", name=repr(name)))
    return p


def safe_extract(zip_path: Path, dest: Path, wheel: Wheel) -> int:
    """Extrae el .whl en dest tras validar todo el índice. Devuelve los bytes."""
    dest_resolved = dest.resolve()
    with zipfile.ZipFile(zip_path) as zf:
        infos = zf.infolist()
        if len(infos) > wheel.max_members:
            raise InstallError(t("{file}: demasiados archivos ({n})", file=wheel.filename, n=len(infos)))
        total = sum(i.file_size for i in infos)
        if total > wheel.max_unpacked:
            raise InstallError(t("{file}: demasiado grande descomprimido ({n})", file=wheel.filename, n=total))
        seen: set[str] = set()
        plan: list[tuple[zipfile.ZipInfo, Path]] = []
        for info in infos:
            rel = _check_member(info.filename, info, wheel.top_level)
            key = str(rel).lower()  # Windows no distingue mayúsculas
            if key in seen:
                raise InstallError(t("Nombre repetido en el paquete: {name}", name=repr(info.filename)))
            seen.add(key)
            target = (dest / Path(*rel.parts)).resolve()
            if not target.is_relative_to(dest_resolved):
                raise InstallError(t("Ruta fuera del destino: {name}", name=repr(info.filename)))
            plan.append((info, target))
        written = 0
        for info, target in plan:
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(target, "xb") as out:
                while True:
                    chunk = src.read(1 << 20)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > wheel.max_unpacked:
                        raise InstallError(t("{file}: excede el tamaño declarado", file=wheel.filename))
                    out.write(chunk)
    return written


def signature_report(folder: Path) -> list[dict]:
    """Estado Authenticode de cada .dll/.pyd/.exe (sin juzgarlo)."""
    literal = str(folder).replace("'", "''")
    script = (
        "$ErrorActionPreference='Stop';"
        f"$root='{literal}';"
        "Get-ChildItem -LiteralPath $root -Recurse -File | "
        "Where-Object { $_.Extension -in '.exe','.dll','.pyd' } | "
        "ForEach-Object { $s = Get-AuthenticodeSignature -LiteralPath $_.FullName; "
        "[pscustomobject]@{file=$_.FullName.Substring($root.Length+1); "
        "status=[string]$s.Status; signer=[string]$s.SignerCertificate.Subject} } | "
        "ConvertTo-Json -Compress"
    )
    res = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True, text=True, timeout=900,
    )
    if res.returncode != 0:
        raise InstallError(t("No se pudo consultar las firmas: {err}", err=res.stderr.strip()))
    data = json.loads(res.stdout or "[]")
    return [data] if isinstance(data, dict) else data


def summarize_signatures(items: list[dict]) -> dict:
    by_status: dict[str, int] = {}
    signers: dict[str, int] = {}
    for it in items:
        by_status[it["status"]] = by_status.get(it["status"], 0) + 1
        if it["status"] == "Valid":
            signers[it["signer"]] = signers.get(it["signer"], 0) + 1
    return {"total": len(items), "by_status": by_status, "valid_signers": signers,
            "not_valid": sorted(it["file"] for it in items if it["status"] != "Valid")}


def check_signatures(items: list[dict]) -> None:
    """Aborta si algún ejecutable no está firmado por un firmante admitido."""
    if not items:
        raise InstallError(t("No se encontraron ejecutables que verificar"))
    bad = [it["file"] for it in items if it["status"] != "Valid"
           or not any(f"O={s}," in it["signer"] + "," for s in ALLOWED_SIGNERS)]
    if bad:
        raise InstallError(t("Firmas no válidas o de otro firmante: {files}", files=sorted(bad)[:10]))


_SMOKE = r"""
import json, sys
from pathlib import Path
root = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(root))
import PySide6
from PySide6 import QtCore, QtGui, QtWidgets
for mod in (PySide6, QtCore, QtGui, QtWidgets):
    if not Path(mod.__file__).resolve().is_relative_to(root):
        raise SystemExit("cargado desde fuera de la carpeta: " + mod.__name__)
print(json.dumps({"pyside6": PySide6.__version__, "qt": QtCore.qVersion()}))
"""


def smoke_test(folder: Path) -> dict:
    """Importa QtCore/QtGui/QtWidgets en otro proceso (sin crear ventanas)."""
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("QT_", "QML", "PYTHON"))}
    # -B: no deja __pycache__ dentro de la carpeta que se va a instalar.
    res = subprocess.run([sys.executable, "-I", "-B", "-c", _SMOKE, str(folder)],
                         capture_output=True, text=True, timeout=120, env=env)
    if res.returncode != 0:
        raise InstallError(t("La prueba de importación falló: {err}", err=res.stderr.strip()[-500:]))
    return json.loads(res.stdout.strip().splitlines()[-1])


def folder_size(folder: Path) -> tuple[int, int]:
    total = files = 0
    for p in folder.rglob("*"):
        if p.is_file():
            total += p.stat().st_size
            files += 1
    return total, files


def build(staging: Path, downloads: Path, wheels_dir: Path | None = None,
          log=print) -> dict:
    """Descarga/verifica, extrae y comprueba en staging. Devuelve el manifiesto."""
    staging.mkdir()
    for wheel in WHEELS:
        local = downloads / wheel.filename
        if wheels_dir is not None:
            shutil.copyfile(wheels_dir / wheel.filename, local)
            check_file(wheel, local)
        else:
            log(t("Descargando {url}", url=wheel.url))
            download(wheel, local)
        log(t("  {file}: tamaño y SHA-256 correctos", file=wheel.filename))
        n = safe_extract(local, staging, wheel)
        log(t("  extraído ({n} bytes)", n=f"{n:,}"))
    log(t("Verificando firmas Authenticode (puede tardar)..."))
    items = signature_report(staging)
    check_signatures(items)
    sigs = summarize_signatures(items)
    log(t("  {n} ejecutables firmados por Qt o Microsoft", n=sigs["total"]))
    log(t("Comprobando que QtCore, QtGui y QtWidgets se importan..."))
    smoke = smoke_test(staging)
    if smoke["pyside6"] != paths.PYSIDE6_VERSION:
        raise InstallError(t("Versión inesperada: {version}", version=smoke["pyside6"]))
    log(t("  PySide6 {pyside}, Qt {qt}", pyside=smoke["pyside6"], qt=smoke["qt"]))
    # Fase 5 (paso 4): la misma comprobación que se hace en cada arranque.
    try:
        n = qt_loader.verify_code(staging)
    except qt_loader.QtUnavailable as exc:
        raise InstallError(t("Comprobación del código: {err}", err=exc)) from exc
    log(t("  {n} archivos de código coinciden con el RECORD fijado", n=n))
    size, files = folder_size(staging)
    return {
        "pyside6_version": paths.PYSIDE6_VERSION,
        "installed": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "wheels": [{"name": w.name, "url": w.url, "size": w.size, "sha256": w.sha256}
                   for w in WHEELS],
        "disk_bytes": size, "files": files,
        "import_check": smoke, "signatures": sigs,
    }


def main() -> int:
    # Esta herramienta ya importa core (solo biblioteca estándar): idioma de Ajustes.
    from core import i18n
    i18n.init(paths.production_data().config_dir)
    redirected = winsec.appdata_redirection(paths.APP_HOME)
    if redirected:
        print(t("ERROR: AppData está redirigida a {redirected} (terminal de una app "
                "empaquetada). Ejecute este script desde una terminal normal de Windows.",
                redirected=redirected))
        return 2
    target = paths.GUI_LIBS_DIR
    if (target / "automato_manifest.json").exists():
        print(t("PySide6 ya instalado en {path}", path=target))
        return 0
    if target.exists():
        print(t("ERROR: {path} existe pero está incompleto. Bórrelo y repita.", path=target))
        return 1
    paths.APP_HOME.mkdir(parents=True, exist_ok=True)
    winsec.restrict_to_owner(paths.APP_HOME)
    target.parent.mkdir(parents=True, exist_ok=True)

    try:
        with tempfile.TemporaryDirectory(dir=paths.APP_HOME, prefix="dl-") as tmp:
            tmp_path = Path(tmp)
            staging = tmp_path / "staging"
            manifest = build(staging, tmp_path)
            (staging / "automato_manifest.json").write_text(
                json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
            shutil.move(str(staging), str(target))
    except InstallError as exc:
        print(t("ERROR: {err}", err=exc) + "\n" + t("No se ha instalado nada."))
        return 1
    # Igual que en setup_runtime.py: la carpeta temporal trae su propia ACL.
    winsec.reset_acl_tree(target)
    mb = manifest["disk_bytes"] / (1024 * 1024)
    print(t("PySide6 instalado en {path}: {mb} MB en {n} archivos.", path=target,
            mb=f"{mb:.1f}", n=manifest["files"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
