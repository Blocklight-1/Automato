"""Instala el Python embebido oficial que usa el AI Worker.

Uso (desde la raíz del proyecto):
    python -I tools/setup_runtime.py

Qué hace:
1. Crea %LOCALAPPDATA%\\Automato con ACL restrictiva (solo el usuario y SYSTEM).
2. Descarga python-<ver>-embed-amd64.zip SOLO desde https://www.python.org.
3. Lo extrae en un directorio de preparación nuevo y vacío.
4. Verifica la firma Authenticode de TODOS los ejecutables (.exe/.dll/.pyd):
   deben estar firmados y ser válidos, por la Python Software Foundation o por
   Microsoft (vcruntime). Si alguno falla, se aborta y no se instala nada.
5. Mueve el resultado a %LOCALAPPDATA%\\Automato\\runtime\\<nombre>.

No ejecuta nada de lo descargado: la verificación usa Get-AuthenticodeSignature.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import paths  # noqa: E402
from core import winsec  # noqa: E402
from core.i18n import t  # noqa: E402

URL = (f"https://www.python.org/ftp/python/{paths.PYTHON_EMBED_VERSION}/"
       f"{paths.PYTHON_EMBED_NAME}.zip")
MAX_DOWNLOAD = 50 * 1024 * 1024
ALLOWED_SIGNERS = ("Python Software Foundation", "Microsoft Corporation")


def download(url: str, dest: Path) -> str:
    if not url.startswith("https://www.python.org/"):
        raise RuntimeError(t("URL de descarga no permitida"))
    sha = hashlib.sha256()
    size = 0
    with urllib.request.urlopen(url, timeout=60) as resp, open(dest, "wb") as out:
        while True:
            chunk = resp.read(65536)
            if not chunk:
                break
            size += len(chunk)
            if size > MAX_DOWNLOAD:
                raise RuntimeError(t("Descarga mayor de lo esperado; abortado"))
            sha.update(chunk)
            out.write(chunk)
    return sha.hexdigest()


def verify_signatures(folder: Path) -> list[dict]:
    # La ruta la genera este script (tempfile), pero se escapa igualmente.
    literal = str(folder).replace("'", "''")
    script = (
        "$ErrorActionPreference='Stop';"
        f"Get-ChildItem -LiteralPath '{literal}' -Recurse -File | "
        "Where-Object { $_.Extension -in '.exe','.dll','.pyd' } | "
        "ForEach-Object { $s = Get-AuthenticodeSignature -LiteralPath $_.FullName; "
        "[pscustomobject]@{file=$_.Name; status=[string]$s.Status; "
        "signer=[string]$s.SignerCertificate.Subject} } | ConvertTo-Json -Compress"
    )
    res = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True, text=True, timeout=300,
    )
    if res.returncode != 0:
        raise RuntimeError(t("Verificación de firmas falló: {err}", err=res.stderr.strip()))
    out = res.stdout
    data = json.loads(out)
    if isinstance(data, dict):
        data = [data]
    bad = [d for d in data if d["status"] != "Valid"
           or not any(f"O={s}" in d["signer"] or f"CN={s}" in d["signer"] for s in ALLOWED_SIGNERS)]
    if not data:
        raise RuntimeError(t("No se encontraron ejecutables que verificar"))
    if bad:
        raise RuntimeError(t("Firmas no válidas: {files}", files=[d["file"] for d in bad]))
    return data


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
    if paths.RUNTIME_PYTHON.exists():
        print(t("Runtime ya instalado en {path}", path=paths.RUNTIME_DIR))
        return 0
    paths.APP_HOME.mkdir(parents=True, exist_ok=True)
    winsec.restrict_to_owner(paths.APP_HOME)
    runtime_parent = paths.RUNTIME_DIR.parent
    runtime_parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(dir=paths.APP_HOME, prefix="dl-") as tmp:
        tmp_path = Path(tmp)
        zip_path = tmp_path / f"{paths.PYTHON_EMBED_NAME}.zip"
        print(t("Descargando {url}", url=URL))
        digest = download(URL, zip_path)
        print(t("SHA-256: {digest} ({size} bytes)", digest=digest, size=zip_path.stat().st_size))
        staging = tmp_path / "staging"
        staging.mkdir()
        with zipfile.ZipFile(zip_path) as zf:
            for member in zf.namelist():
                target = (staging / member).resolve()
                if not str(target).startswith(str(staging.resolve())):
                    raise RuntimeError(t("Ruta sospechosa dentro del zip"))
            zf.extractall(staging)
        results = verify_signatures(staging)
        print(t("Firmas verificadas: {n} ejecutables válidos", n=len(results)))
        (staging / "automato_manifest.json").write_text(json.dumps({
            "source": URL, "sha256": digest,
            "signatures": results,
        }, indent=2), encoding="utf-8")
        shutil.move(str(staging), str(paths.RUNTIME_DIR))
    # La carpeta temporal de Python 3.13+ lleva su propia ACL (incluye
    # Administradores y Derechos de propietario) y se conserva al mover. Se
    # restablece para que todo herede la ACL restrictiva de %LOCALAPPDATA%\Automato.
    # Los permisos de lectura del AppContainer los vuelve a conceder el Supervisor.
    winsec.reset_acl_tree(paths.RUNTIME_DIR)
    print(t("Runtime instalado en {path}", path=paths.RUNTIME_DIR))
    return 0


if __name__ == "__main__":
    sys.exit(main())
