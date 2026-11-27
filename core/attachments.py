"""Adjuntos (Fase 4, paso 5): tipos permitidos, comprobación del contenido y
copia congelada.

SEGURIDAD:
* El archivo lo elige SIEMPRE el usuario (diálogo del Supervisor). La IA no
  puede proponer adjuntos, ni ve su nombre ni su contenido.
* El tipo se decide por el CONTENIDO, no solo por la extensión: un .exe
  renombrado a .pdf se rechaza. Las dos deben coincidir.
* Office solo sin macros (sin vbaProject.bin ni tipos "macroEnabled").
* ZIP (solo si el usuario lo activa): sin contraseña, sin archivos de los
  tipos que Gmail bloquea y sin otros archivos comprimidos dentro. Solo se
  lee el índice; nunca se descomprime nada.
* Copia congelada: se lee el archivo UNA vez, se comprueba y se guarda en
  data/attachments/<sha256>. Lo que se aprueba, se firma y se envía es esa
  copia; cambiar el original después no afecta. Por los canales internos solo
  viajan el nombre, el tamaño, el tipo y la huella.
* Limitación honesta: no se analiza el contenido en busca de malware. Un PDF
  o una imagen válidos pueden ser maliciosos; Gmail los analiza al enviarlos.
"""
from __future__ import annotations

import hashlib
import io
import os
import re
import unicodedata
import zipfile
import zlib
from pathlib import Path

from core import validation as v

# Gmail, cuentas personales: 25 MB de adjuntos (support.google.com/mail/answer/6584).
MAX_TOTAL_BYTES = 25 * 1024 * 1024
MAX_FILES = 20                       # sin límite documentado: tope prudente de interfaz
MAX_NAME = 120
MAX_ZIP_ENTRIES = 2000

# extensión -> tipo MIME que se envía
TYPES = {
    "pdf": "application/pdf",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "txt": "text/plain",
    "csv": "text/csv",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "zip": "application/zip",
}
OPTIONAL_TYPES = frozenset({"zip"})   # desactivados por defecto (Ajustes)
_OOXML_DIR = {"docx": "word/", "xlsx": "xl/", "pptx": "ppt/"}

# Tipos que Gmail bloquea (support.google.com/mail/answer/6590, 2026-11-26),
# más archivos comprimidos anidados, que tampoco se admiten dentro de un ZIP.
GMAIL_BLOCKED = frozenset("""
ade adp apk appx appxbundle bat cab chm cmd com cpl diagcab diagcfg diagpkg dll dmg
ex ex_ exe hta img ins iso isp jar jnlp js jse lib lnk mde mjs msc msi msix msixbundle
msp mst nsh pif ps1 scr sct shb sys vb vbe vbs vhd vxd wsc wsf wsh xll
""".split())
NESTED_ARCHIVES = frozenset("zip rar 7z gz tgz bz2 tbz xz txz tar zst cab arj lz lzh "
                            "ace z".split())

_SHA = re.compile(r"[0-9a-f]{64}")
_NAME_FORBIDDEN = re.compile(r'[\\/:*?"<>|\x00-\x1f\x7f]')

ATTACHMENT_SCHEMA = v.Obj(required={
    "name": v.Str(min_len=3, max_len=MAX_NAME),
    "size": v.Int(min_value=1, max_value=MAX_TOTAL_BYTES),
    "type": v.Str(min_len=3, max_len=8),
    "sha256": v.Str(min_len=64, max_len=64, pattern=_SHA),
})
ATTACHMENTS_SCHEMA = v.Array(item=ATTACHMENT_SCHEMA, max_items=MAX_FILES)


class AttachmentError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def extension(name: str) -> str:
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def clean_name(name: str) -> str:
    """Nombre seguro para la cabecera del correo y la pantalla. Lanza
    AttachmentError si no se puede usar tal cual."""
    if type(name) is not str:
        raise AttachmentError("bad_name")
    name = unicodedata.normalize("NFC", os.path.basename(name.replace("\\", "/"))).strip()
    if not 3 <= len(name) <= MAX_NAME or name.startswith(".") or name.endswith("."):
        raise AttachmentError("bad_name")
    if _NAME_FORBIDDEN.search(name):
        raise AttachmentError("bad_name")
    try:
        v.check_text_chars(name, multiline=False, path="$.name")
    except v.ValidationError:
        raise AttachmentError("bad_name") from None
    if extension(name) not in TYPES:
        raise AttachmentError("type_not_allowed")
    return name


def _is_text(data: bytes) -> bool:
    if b"\x00" in data:
        return False
    for enc in ("utf-8-sig", "cp1252"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        return False
    return not any(ord(c) < 32 and c not in "\t\r\n\f" for c in text)


def _zip(data: bytes) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, ValueError, OSError, NotImplementedError, EOFError):
        raise AttachmentError("content_mismatch") from None


def _check_ooxml(data: bytes, ext: str) -> None:
    if not data.startswith(b"PK\x03\x04"):
        raise AttachmentError("content_mismatch")
    with _zip(data) as z:
        infos = z.infolist()
        if len(infos) > MAX_ZIP_ENTRIES:
            raise AttachmentError("archive_too_complex")
        names = [i.filename.replace("\\", "/") for i in infos]
        if "[Content_Types].xml" not in names:
            raise AttachmentError("content_mismatch")
        if not any(n.startswith(_OOXML_DIR[ext]) for n in names):
            raise AttachmentError("content_mismatch")
        if any(i.flag_bits & 0x1 for i in infos):
            raise AttachmentError("archive_encrypted")
        if any(n.lower().endswith("vbaproject.bin") for n in names):
            raise AttachmentError("macros_not_allowed")
        try:
            # Fase 5 (2e): z.read() descomprime la entrada ENTERA antes de recortar
            # (bomba ZIP). Se lee en streaming y como mucho 1 MB.
            with z.open("[Content_Types].xml") as fh:
                ctypes = fh.read(1024 * 1024)
        except (zipfile.BadZipFile, KeyError, OSError, RuntimeError, ValueError,
                NotImplementedError, EOFError, zlib.error):
            # Fase 5 (3): método de compresión no admitido o datos comprimidos dañados.
            raise AttachmentError("content_mismatch") from None
        if b"macroenabled" in ctypes.lower() or b"vbaproject" in ctypes.lower():
            raise AttachmentError("macros_not_allowed")


def _check_zip(data: bytes) -> None:
    if not data.startswith(b"PK\x03\x04"):
        raise AttachmentError("content_mismatch")
    with _zip(data) as z:
        infos = z.infolist()
        if len(infos) > MAX_ZIP_ENTRIES:
            raise AttachmentError("archive_too_complex")
        for i in infos:
            if i.flag_bits & 0x1:
                raise AttachmentError("archive_encrypted")
            if i.is_dir():
                continue
            base = i.filename.replace("\\", "/").rsplit("/", 1)[-1]
            # Windows quita los puntos y espacios finales al extraer ("x.exe." ->
            # "x.exe") y ":" abre un flujo alternativo ("x.exe:y"): se normaliza.
            base = base.split(":", 1)[0].rstrip(". \t")
            ext = extension(base)
            if ext in GMAIL_BLOCKED:
                raise AttachmentError("archive_blocked_content")
            if ext in NESTED_ARCHIVES:
                raise AttachmentError("archive_nested")


def detect(name: str, data: bytes) -> str:
    """Comprueba que el contenido coincide con la extensión. Devuelve la
    extensión normalizada (jpeg -> jpg)."""
    ext = extension(name)
    if ext not in TYPES:
        raise AttachmentError("type_not_allowed")
    if not data:
        raise AttachmentError("empty_file")
    if ext == "pdf":
        ok = data.startswith(b"%PDF-")
    elif ext in ("jpg", "jpeg"):
        ok, ext = data.startswith(b"\xff\xd8\xff"), "jpg"
    elif ext == "png":
        ok = data.startswith(b"\x89PNG\r\n\x1a\n")
    elif ext in ("txt", "csv"):
        ok = _is_text(data)
    elif ext in _OOXML_DIR:
        _check_ooxml(data, ext)
        ok = True
    else:  # zip
        _check_zip(data)
        ok = True
    if not ok:
        raise AttachmentError("content_mismatch")
    return ext


def allowed_types(policy_attachments: dict) -> frozenset[str]:
    base = {t for t in TYPES if t not in OPTIONAL_TYPES and t != "jpeg"}
    if policy_attachments.get("allow_zip"):
        base.add("zip")
    return frozenset(base)


def validate_list(items, policy_attachments: dict) -> list[dict]:
    """Valida los metadatos de los adjuntos de una propuesta (Bridge y conector)."""
    v.check(ATTACHMENTS_SCHEMA, items, "$.args.attachments")
    if not items:
        raise v.ValidationError("bad_length", "$.args.attachments")
    if not policy_attachments.get("enabled"):
        raise v.ValidationError("attachments_disabled", "$.args.attachments")
    allowed = allowed_types(policy_attachments)
    total, seen, out = 0, set(), []
    for i, a in enumerate(items):
        path = f"$.args.attachments[{i}]"
        try:
            name = clean_name(a["name"])
        except AttachmentError as e:
            raise v.ValidationError(e.code, path) from None
        if name != a["name"]:
            raise v.ValidationError("not_normalized", path)
        ext = "jpg" if extension(name) == "jpeg" else extension(name)
        if a["type"] != ext or ext not in allowed:
            raise v.ValidationError("type_not_allowed", path)
        if a["sha256"] in seen:
            raise v.ValidationError("duplicate_attachment", path)
        seen.add(a["sha256"])
        total += a["size"]
        out.append(dict(a))
    if total > MAX_TOTAL_BYTES:
        raise v.ValidationError("attachments_too_large", "$.args.attachments")
    return out


# --------------------------------------------------------------- copia congelada

class Store:
    """data/attachments/<sha256>: copias congeladas de los archivos elegidos."""

    def __init__(self, root: Path):
        self.root = root

    def _path(self, sha: str) -> Path:
        if type(sha) is not str or not _SHA.fullmatch(sha):
            raise AttachmentError("bad_sha")
        return self.root / sha

    def stage(self, source: Path, allow_zip: bool = False) -> dict:
        """Lee el archivo una vez, lo comprueba y guarda la copia. Devuelve los
        metadatos que viajan en la propuesta."""
        name = clean_name(Path(source).name)
        try:
            with open(source, "rb") as fh:
                data = fh.read(MAX_TOTAL_BYTES + 1)
        except OSError:
            raise AttachmentError("unreadable") from None
        if len(data) > MAX_TOTAL_BYTES:
            raise AttachmentError("file_too_large")
        ext = detect(name, data)
        if ext == "zip" and not allow_zip:
            raise AttachmentError("type_not_allowed")
        sha = hashlib.sha256(data).hexdigest()
        self.root.mkdir(parents=True, exist_ok=True)
        dest = self._path(sha)
        if not dest.exists():
            tmp = dest.with_suffix(".tmp")
            tmp.write_bytes(data)
            tmp.replace(dest)
        return {"name": name, "size": len(data), "type": ext, "sha256": sha}

    def load(self, meta: dict) -> bytes:
        """Lee la copia y comprueba que es EXACTAMENTE la aprobada (conector)."""
        try:
            with open(self._path(meta["sha256"]), "rb") as fh:
                data = fh.read(MAX_TOTAL_BYTES + 1)
        except OSError:
            raise AttachmentError("attachment_missing") from None
        if len(data) != meta["size"] or hashlib.sha256(data).hexdigest() != meta["sha256"]:
            raise AttachmentError("attachment_mismatch")
        if detect(meta["name"], data) != meta["type"]:
            raise AttachmentError("attachment_mismatch")
        return data

    def discard(self, sha: str) -> None:
        try:
            self._path(sha).unlink(missing_ok=True)
        except (OSError, AttachmentError):
            pass

    def purge(self, keep: set[str] = frozenset()) -> int:
        """Borra las copias que ya no hacen falta. Devuelve cuántas borró."""
        n = 0
        if not self.root.is_dir():
            return 0
        for p in self.root.iterdir():
            if p.name in keep:
                continue
            try:
                p.unlink()
                n += 1
            except OSError:
                pass
        return n
