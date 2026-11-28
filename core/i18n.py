"""Idioma de la interfaz y de la terminal (español o inglés).

El texto original, en español, es la clave: `t("Guardar")` devuelve "Save" si
el idioma es inglés y el propio texto si es español o si falta la traducción.
Las traducciones están en core/locales/en_*.py (un diccionario `EN` por
archivo, para que cada zona de la app tenga el suyo).

Reglas:
* `t()` se llama al MOSTRAR el texto, nunca al importar el módulo: el idioma se
  fija al arrancar (`init`), después de que se importen los módulos. Los textos
  de los diccionarios de módulo se marcan con `N_()` (no hace nada) para que la
  prueba de cobertura los encuentre, y se traducen con `t()` al usarlos.
* El primer argumento es un literal (nunca f-string ni concatenación); una
  variable solo para traducir un texto ya marcado con N_(). Los
  datos van como `{nombre}` y se pasan por nombre: `t("Hay {n} filas", n=3)`.
  Sin argumentos con nombre no se llama a `format`, así que las llaves de
  textos como "{Columna}" solo hay que duplicarlas si el texto lleva datos.
* Plurales: `tn("1 fila", "{n} filas", n)`.

El idioma se elige en Ajustes ("auto", "es" o "en") y se aplica al reiniciar.
"auto" sigue al idioma de Windows: español si Windows está en español, inglés
en cualquier otro caso. Sin `init` (pruebas, procesos hijos) se usa español.
No afecta a la seguridad: solo cambia textos.
"""
from __future__ import annotations

import importlib
import json
from pathlib import Path

LANGUAGES = ("es", "en")
CHOICES = ("auto", "es", "en")
DEFAULT = "es"

_lang = DEFAULT
_catalog: dict[str, str] | None = None


def N_(text: str) -> str:
    """Marca un texto para traducirlo más tarde con t()."""
    return text


def system_language() -> str:
    """'es' si el idioma de la interfaz de Windows es español; si no, 'en'."""
    try:
        import ctypes
        lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
    except (AttributeError, OSError):
        return "en"
    return "es" if (lang_id & 0x3FF) == 0x0A else "en"


def resolve(choice: str) -> str:
    if choice in LANGUAGES:
        return choice
    return system_language()


def set_language(code: str) -> None:
    global _lang
    _lang = code if code in LANGUAGES else DEFAULT


def language() -> str:
    return _lang


def choice_from_settings(config_dir: Path) -> str:
    """Lee la elección guardada en ui_settings.json ("auto" si no hay)."""
    try:
        raw = json.loads((Path(config_dir) / "ui_settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "auto"
    val = raw.get("language") if isinstance(raw, dict) else None
    return val if val in CHOICES else "auto"


def init(config_dir: Path) -> str:
    """Fija el idioma del proceso según Ajustes. Devuelve el idioma elegido."""
    set_language(resolve(choice_from_settings(config_dir)))
    return _lang


def catalog() -> dict[str, str]:
    global _catalog
    if _catalog is None:
        merged: dict[str, str] = {}
        folder = Path(__file__).resolve().parent / "locales"
        for f in sorted(folder.glob("en_*.py")):
            mod = importlib.import_module(f"core.locales.{f.stem}")
            merged.update(getattr(mod, "EN", {}))
        _catalog = merged
    return _catalog


def t(text: str, /, **kwargs) -> str:
    out = text
    if _lang == "en":
        out = catalog().get(text, text)
    return out.format(**kwargs) if kwargs else out


def tn(singular: str, plural: str, n: int, /, **kwargs) -> str:
    return t(singular if n == 1 else plural, n=n, **kwargs)
