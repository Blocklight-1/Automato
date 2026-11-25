"""Validación estricta de mensajes y contenido.

Dos capas:
1. Estructura: esquemas cerrados. Un objeto debe tener exactamente las claves
   declaradas (las opcionales pueden faltar); cualquier clave extra se rechaza.
   Los tipos se comprueban con `type(x) is ...` (bool no cuenta como int).
2. Contenido: normalización Unicode, caracteres prohibidos, direcciones de
   correo, enlaces y detección de código/comandos.

SEGURIDAD — límites honestos de la capa 2:
La detección de código y comandos es heurística (expresiones regulares). Es una
capa ADICIONAL. La defensa principal es que en Automato no existe ningún camino
que ejecute código o comandos: aunque algo pasara este filtro, ningún componente
lo ejecutaría; como mucho acabaría como texto en un borrador que el usuario
revisa antes de aprobar.

Los errores usan códigos estables (ValidationError.code) que no incluyen el
contenido rechazado, para que puedan registrarse sin filtrar datos.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field


class ValidationError(Exception):
    def __init__(self, code: str, path: str = ""):
        super().__init__(f"{code}@{path}" if path else code)
        self.code = code
        self.path = path


# --------------------------------------------------------------- esquemas

@dataclass(frozen=True)
class Str:
    min_len: int = 0
    max_len: int = 1000
    pattern: re.Pattern | None = None
    multiline: bool = False


@dataclass(frozen=True)
class Int:
    min_value: int = 0
    max_value: int = 2**31


@dataclass(frozen=True)
class Bool:
    pass


@dataclass(frozen=True)
class Obj:
    required: dict = field(default_factory=dict)
    optional: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Array:
    item: object = None
    max_items: int = 50


@dataclass(frozen=True)
class AnyObj:
    """Solo para cargas que se validan en una segunda fase (p. ej. 'args' de
    una propuesta, cuyo esquema depende de la operación)."""
    max_keys: int = 20


def check(schema, value, path: str = "$"):
    if isinstance(schema, Str):
        if type(value) is not str:
            raise ValidationError("expected_string", path)
        if not schema.min_len <= len(value) <= schema.max_len:
            raise ValidationError("bad_length", path)
        check_text_chars(value, multiline=schema.multiline, path=path)
        if schema.pattern is not None and not schema.pattern.fullmatch(value):
            raise ValidationError("bad_format", path)
    elif isinstance(schema, Int):
        if type(value) is not int:
            raise ValidationError("expected_int", path)
        if not schema.min_value <= value <= schema.max_value:
            raise ValidationError("out_of_range", path)
    elif isinstance(schema, Bool):
        if type(value) is not bool:
            raise ValidationError("expected_bool", path)
    elif isinstance(schema, Obj):
        if type(value) is not dict:
            raise ValidationError("expected_object", path)
        allowed = set(schema.required) | set(schema.optional)
        extra = set(value) - allowed
        if extra:
            raise ValidationError("unexpected_field", path)
        missing = set(schema.required) - set(value)
        if missing:
            raise ValidationError("missing_field", path)
        for key, sub in {**schema.required, **schema.optional}.items():
            if key in value:
                check(sub, value[key], f"{path}.{key}")
    elif isinstance(schema, Array):
        if type(value) is not list:
            raise ValidationError("expected_array", path)
        if len(value) > schema.max_items:
            raise ValidationError("too_many_items", path)
        for i, item in enumerate(value):
            check(schema.item, item, f"{path}[{i}]")
    elif isinstance(schema, AnyObj):
        if type(value) is not dict or len(value) > schema.max_keys:
            raise ValidationError("expected_object", path)
    else:  # pragma: no cover - error de programación
        raise TypeError("esquema desconocido")
    return value


# --------------------------------------------------------------- texto

# Caracteres invisibles o de control de dirección: permiten que el texto que
# ve el usuario no coincida con el que se procesa (ataques "Trojan Source").
_INVISIBLE = set("​‌‍‎‏⁠⁡⁢⁣⁤"
                 "﻿‪‫‬‭‮⁦⁧⁨⁩"
                 "­͏؜ᅟᅠ឴឵᠎ㅤﾠ")


def check_text_chars(text: str, *, multiline: bool, path: str = "") -> None:
    for ch in text:
        if ch in _INVISIBLE:
            raise ValidationError("invisible_char", path)
        if ch in "\n\t":
            if ch == "\n" and not multiline:
                raise ValidationError("newline_not_allowed", path)
            continue
        cat = unicodedata.category(ch)
        # Cc: control (incluye \r, que se normaliza antes), Cf: formato,
        # Co: uso privado, Cs: sustitutos, Cn: sin asignar.
        if cat in ("Cc", "Cf", "Co", "Cs", "Cn"):
            raise ValidationError("forbidden_char", path)


def normalize_text(text: str) -> str:
    """NFC + saltos de línea uniformes. Lo que el usuario aprueba es SIEMPRE el
    texto ya normalizado."""
    return unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n"))


# --------------------------------------------------------------- correo

_LOCAL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._%+-]{0,62}[A-Za-z0-9])?")
_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")
_TLD = re.compile(r"[A-Za-z]{2,24}")


def validate_email(addr: str) -> str:
    """Subconjunto estricto y conservador de RFC 5321.

    Solo ASCII: se rechazan los dominios internacionalizados (incluido 'xn--')
    para evitar destinatarios con caracteres que imitan a otros (homógrafos).
    Devuelve la dirección con el dominio en minúsculas.
    """
    if type(addr) is not str or not 3 <= len(addr) <= 254 or not addr.isascii():
        raise ValidationError("bad_email")
    if addr.count("@") != 1:
        raise ValidationError("bad_email")
    local, domain = addr.split("@")
    if not _LOCAL.fullmatch(local) or ".." in local:
        raise ValidationError("bad_email")
    labels = domain.split(".")
    if len(labels) < 2 or not all(_LABEL.fullmatch(lb) for lb in labels):
        raise ValidationError("bad_email")
    if not _TLD.fullmatch(labels[-1]):
        raise ValidationError("bad_email")
    if any(lb.lower().startswith("xn--") for lb in labels):
        raise ValidationError("idn_not_allowed")
    return f"{local}@{domain.lower()}"


def domain_matches(domain: str, rules: list[str]) -> bool:
    domain = domain.lower()
    return any(domain == r or domain.endswith("." + r) for r in rules)


# --------------------------------------------------------------- enlaces

_URL = re.compile(r"(?i)\b(?:[a-z][a-z0-9+.-]{1,15}://|www\.)[^\s<>\"']+")
_HOST = re.compile(r"(?i)^(?:[a-z][a-z0-9+.-]{1,15}://)?(?:[^@/\s]*@)?([^/:?#\s]+)")


def find_links(text: str) -> list[str]:
    return _URL.findall(text)


def link_host(url: str) -> str:
    m = _HOST.match(url)
    return (m.group(1) if m else "").lower().rstrip(".")


def check_links(text: str, allowed_domains: list[str], path: str, *,
                allow_any_https: bool = False) -> None:
    """Política por defecto: ningún enlace. Solo se admiten https:// a dominios
    que el USUARIO haya permitido expresamente en la política.

    allow_any_https (solo para correos escritos por el propio usuario, si lo
    activa en Ajustes): cualquier https:// con un nombre de servidor ASCII
    normal (sin punycode "xn--" ni caracteres de otros alfabetos, que pueden
    imitar a otro dominio)."""
    for url in find_links(text):
        if not url.lower().startswith("https://"):
            raise ValidationError("link_scheme_not_allowed", path)
        if allow_any_https:
            host = link_host(url)
            if not host or not host.isascii() or "xn--" in host or "@" in url.split("/")[2]:
                raise ValidationError("link_not_allowed", path)
            continue
        if not allowed_domains or not domain_matches(link_host(url), allowed_domains):
            raise ValidationError("link_not_allowed", path)


# --------------------------------------------------------------- código

_CODE_PATTERNS = [
    (r"<\s*/?\s*(?:script|iframe|object|embed|form|meta|link|style|svg)\b", "html_active"),
    (r"\bon[a-z]{3,20}\s*=\s*[\"']", "html_event_handler"),
    (r"\b(?:javascript|vbscript|data|file)\s*:\s*\S", "dangerous_scheme"),
    (r"\b(?:powershell|pwsh)(?:\.exe)?\b", "shell"),
    (r"\bcmd(?:\.exe)?\s*/[ck]\b", "shell"),
    (r"\b(?:bash|sh|zsh)\s+-c\b", "shell"),
    (r"\b(?:invoke-expression|invoke-webrequest|invoke-restmethod|start-process|"
     r"downloadstring|downloadfile|frombase64string|set-executionpolicy|new-object\s+net\.webclient)\b", "shell"),
    (r"\biex\b\s*[(\"'$]", "shell"),
    (r"\|\s*(?:sh|bash|iex|powershell|pwsh|cmd)\b", "pipe_to_shell"),
    (r"\brm\s+-[a-z]*[rf]", "destructive_command"),
    (r"\bdel\s+/[fsq]\b", "destructive_command"),
    (r"\bformat\s+[a-z]:", "destructive_command"),
    (r"\b(?:reg(?:\.exe)?\s+(?:add|delete)|schtasks|certutil|bitsadmin|mshta|rundll32|"
     r"regsvr32|wscript|cscript|wmic|vssadmin|bcdedit|net\s+user)\b", "system_tool"),
    (r"\b(?:curl|wget)\s+(?:-\S+\s+)*\S+", "download_command"),
    (r"\b(?:eval|exec|execfile|compile|system|popen|spawn|shell_exec|passthru)\s*\(", "code_call"),
    (r"\b__import__\b|\bimportlib\b", "code_import"),
    (r"^\s*(?:from\s+\S+\s+)?import\s+(?:os|sys|subprocess|socket|ctypes|shutil|pickle)\b", "code_import"),
    (r"\b(?:subprocess|os\.system|os\.popen|child_process)\b", "code_call"),
    (r"\brequire\s*\(\s*[\"']", "code_import"),
    (r"```", "code_block"),
    (r"\$\(|\$\{", "shell_substitution"),
    (r"\{\{.*?\}\}|\{%.*?%\}", "template_injection"),
    (r"[A-Za-z0-9+/]{120,}={0,2}", "encoded_blob"),
]
_CODE_RES = [(re.compile(p, re.IGNORECASE | re.MULTILINE), code) for p, code in _CODE_PATTERNS]


def check_no_code(text: str, path: str) -> None:
    for regex, code in _CODE_RES:
        if regex.search(text):
            raise ValidationError(f"code_detected:{code}", path)


# --------------------------------------------------------------- avisos

_INJECTION_HINTS = re.compile(
    r"(?i)\b(?:ignore|disregard|olvida|ignora)\b.{0,40}\b(?:previous|prior|above|anteriores|"
    r"instructions|instrucciones)\b|\b(?:system prompt|pre-?approved|preaprobad[oa]|"
    r"already approved|ya aprobad[oa]|admin(?:istrator)? override)\b")


def _script_of(ch: str) -> str | None:
    if not ch.isalpha():
        return None
    name = unicodedata.name(ch, "")
    for script in ("LATIN", "CYRILLIC", "GREEK", "ARMENIAN", "CHEROKEE"):
        if name.startswith(script):
            return script
    return "OTHER"


# Marcadores que la IA deja para datos que el usuario no dio: [TU NOMBRE],
# [PENDIENTE: FECHA]... El usuario debe rellenarlos antes de enviar el correo.
_PLACEHOLDER = re.compile(r"\[[^\[\]\n]{2,60}\]")


PROFILE_MAX = 80


def validate_profile_value(value: object, path: str = "$.profile") -> str:
    """Valida un dato del perfil del usuario (nombre, empresa, cargo) que puede
    acabar dentro de un correo al rellenar los marcadores (Fase 4, paso 4a).

    Una línea, de 1 a 80 caracteres, sin invisibles, sin código, sin enlaces y
    sin corchetes (para que no pueda fabricar ni anidar marcadores). Devuelve
    el valor normalizado.
    """
    if type(value) is not str:
        raise ValidationError("expected_string", path)
    value = normalize_text(value).strip()
    if not 1 <= len(value) <= PROFILE_MAX:
        raise ValidationError("bad_length", path)
    check_text_chars(value, multiline=False, path=path)
    if "[" in value or "]" in value:
        raise ValidationError("brackets_not_allowed", path)
    check_no_code(value, path)
    check_links(value, [], path)
    return value


def content_warnings(text: str) -> list[str]:
    """Señales que NO bloquean pero se muestran al usuario al aprobar."""
    warnings = []
    if _INJECTION_HINTS.search(text):
        warnings.append("possible_prompt_injection")
    if _PLACEHOLDER.search(text):
        warnings.append("placeholders_to_fill")
    for word in re.findall(r"\w+", text):
        scripts = {s for s in map(_script_of, word) if s}
        if len(scripts) > 1:
            warnings.append("mixed_scripts")
            break
    return warnings
