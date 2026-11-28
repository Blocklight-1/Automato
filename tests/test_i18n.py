"""Idiomas (español/inglés): mecanismo y cobertura de las traducciones.

La prueba de cobertura recorre todo el código (menos tests/ y carpetas locales)
y exige que cada texto pasado a t(), tn() o N_() sea un literal, tenga su
traducción al inglés y use los mismos {datos}. También avisa de traducciones
que ya no se usan y de textos "ingleses" que siguen en español.
"""
from __future__ import annotations

import ast
import json
import string
import tempfile
import unittest
from pathlib import Path

from core import i18n

ROOT = Path(__file__).resolve().parent.parent
EXCLUDED = {"tests", "graphify-out", ".git", "local-checks", "fuzz-out", "__pycache__"}
FUNCS = {"t", "tn", "N_"}
SPANISH_CHARS = set("áéíóúñ¿¡ÁÉÍÓÚÑ")


def _sources():
    for f in ROOT.rglob("*.py"):
        rel = f.relative_to(ROOT)
        if rel.parts[0] in EXCLUDED or "locales" in rel.parts or rel.as_posix() == "core/i18n.py":
            continue
        yield rel.as_posix(), f


def _name(func) -> str | None:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) \
            and func.value.id == "i18n":
        return func.attr
    return None


def _marked():
    """(archivo, línea, texto) de cada literal marcado; y los no literales."""
    found, bad = [], []
    for rel, f in _sources():
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or _name(node.func) not in FUNCS:
                continue
            n_lit = 2 if _name(node.func) == "tn" else 1
            args = node.args[:n_lit]
            if len(args) < n_lit:
                continue
            for a in args:
                if isinstance(a, ast.Constant) and isinstance(a.value, str):
                    found.append((rel, node.lineno, a.value))
                elif isinstance(a, (ast.JoinedStr, ast.BinOp)) or _name(node.func) == "N_":
                    # f-string, concatenación o %: el texto no estaría en el catálogo.
                    # Una variable sí vale en t()/tn(): busca un texto marcado con N_().
                    bad.append(f"{rel}:{node.lineno}")
    return found, bad


def _fields(s: str) -> set[str]:
    try:
        return {name for _, name, _, _ in string.Formatter().parse(s) if name is not None}
    except ValueError:
        return {"<llaves mal formadas>"}


class Mechanism(unittest.TestCase):
    def tearDown(self):
        i18n.set_language("es")

    def test_default_is_spanish(self):
        self.assertEqual(i18n.t("Guardar"), "Guardar")

    def test_english_lookup_and_fallback(self):
        i18n.set_language("en")
        cat = i18n.catalog()
        if cat:
            key = next(iter(cat))
            self.assertEqual(i18n.t(key), cat[key])
        self.assertEqual(i18n.t("texto sin traducción xyz"), "texto sin traducción xyz")

    def test_format_only_with_kwargs(self):
        self.assertEqual(i18n.t("{Columna}"), "{Columna}")
        self.assertEqual(i18n.t("Hay {n} filas", n=3), "Hay 3 filas")
        self.assertEqual(i18n.tn("1 fila", "{n} filas", 1), "1 fila")
        self.assertEqual(i18n.tn("1 fila", "{n} filas", 4), "4 filas")

    def test_unknown_language_falls_back(self):
        i18n.set_language("fr")
        self.assertEqual(i18n.language(), "es")

    def test_choice_from_settings(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(i18n.choice_from_settings(Path(d)), "auto")
            (Path(d) / "ui_settings.json").write_text(json.dumps({"language": "en"}), "utf-8")
            self.assertEqual(i18n.init(Path(d)), "en")
            (Path(d) / "ui_settings.json").write_text(json.dumps({"language": "xx"}), "utf-8")
            self.assertEqual(i18n.choice_from_settings(Path(d)), "auto")
            (Path(d) / "ui_settings.json").write_text("{roto", "utf-8")
            self.assertEqual(i18n.choice_from_settings(Path(d)), "auto")

    def test_system_language_is_valid(self):
        self.assertIn(i18n.system_language(), i18n.LANGUAGES)


class Coverage(unittest.TestCase):
    def test_marked_texts_are_literals(self):
        _, bad = _marked()
        self.assertEqual(bad, [], "t()/tn() no admiten f-strings ni concatenaciones; N_() solo literales")

    def test_every_text_is_translated(self):
        found, _ = _marked()
        cat = i18n.catalog()
        missing = sorted({f"{rel}:{line}: {s!r}" for rel, line, s in found if s not in cat})
        self.assertEqual(missing, [], "faltan traducciones al inglés")

    def test_placeholders_match(self):
        bad = [k for k, v in i18n.catalog().items() if _fields(k) != _fields(v)]
        self.assertEqual(bad, [], "la traducción no usa los mismos {datos}")

    def test_no_unused_translations(self):
        found, _ = _marked()
        used = {s for _, _, s in found}
        unused = sorted(k for k in i18n.catalog() if k not in used)
        self.assertEqual(unused, [], "traducciones que ya no se usan")

    def test_english_has_no_spanish_letters(self):
        bad = [v for v in i18n.catalog().values() if SPANISH_CHARS & set(v)
               and "Español" not in v]
        self.assertEqual(bad, [], "textos en inglés con letras españolas (¿sin traducir?)")


if __name__ == "__main__":
    unittest.main()
