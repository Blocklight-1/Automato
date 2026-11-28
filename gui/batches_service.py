"""Servicio de la pantalla de Lotes (Fase 6, paso 6a): tablas y plantillas.

Vive en el Supervisor, como la ventana. Lee los archivos con el proceso lector
AISLADO (core/table_reader) y guarda las tablas cifradas (core/table_store).
La auditoría va a la cadena "config", sin contenido: solo ids, tamaños y hashes.
"""
from __future__ import annotations

import unicodedata
from datetime import datetime
from pathlib import Path

from core import table_reader, table_rows, table_templates
from core.table_store import TableStore, TableStoreError

TEMPLATE_KINDS = {"xlsx": ("plantilla_envios.xlsx", table_templates.build_xlsx),
                  "csv": ("plantilla_envios.csv", table_templates.build_csv)}
MAX_ERRORS_SHOWN = 8


class _ConfigAudit:
    """Abre la cadena de auditoría "config" en cada escritura (como Settings)."""

    def __init__(self, settings):
        self.settings = settings

    def write(self, event: str, **fields) -> None:
        self.settings._audit().write(event, **fields)  # noqa: SLF001 - misma cadena


class TablesService:
    def __init__(self, settings, reader=None, store: TableStore | None = None):
        self.settings = settings
        self.audit = _ConfigAudit(settings)
        self.store = store or TableStore(settings.data, self.audit)
        # Las pruebas sustituyen el lector (AppContainer de pruebas).
        self._reader = reader or (lambda path, audit: table_reader.read_file(path, audit=audit))

    # ------------------------------------------------------------ tablas
    def read(self, path: Path) -> dict:
        """Lee el archivo en el proceso aislado. Lanza TableReadError (mensaje en español)."""
        return self._reader(Path(path), self.audit)

    def tables(self) -> list[dict]:
        return self.store.list()

    def save(self, name: str, table: dict, mapping: dict) -> str:
        return self.store.save(name, table, mapping)

    def delete(self, table_id: str) -> None:
        self.store.delete(table_id)

    def contacts(self, table_id: str) -> tuple[list[dict], int]:
        """Agenda (paso 7): contactos con un correo VÁLIDO de una tabla guardada,
        sin repetir, ordenados por nombre. Devuelve (contactos, filas omitidas).
        Lanza KeyError si la tabla no tiene columna de correo."""
        saved = self.store.load(table_id)
        table, mapping = saved["table"], saved["mapping"]
        email_col = mapping["email"]
        name_col = mapping.get("name")
        rows = table_rows.validate_rows(table, {"email": email_col})
        out, seen, skipped = [], set(), 0
        for r in rows:
            if not r["email"]:
                skipped += 1
                continue
            if r["email"].lower() in seen:
                continue
            seen.add(r["email"].lower())
            name = table["rows"][r["row"]][name_col] if name_col is not None else ""
            # El archivo es hostil: sin caracteres invisibles ni de dirección del
            # texto, que harían que un contacto pareciera otro.
            name = "".join(ch for ch in name if unicodedata.category(ch) not in ("Cc", "Cf"))
            out.append({"email": r["email"], "name": " ".join(name.split())[:200]})
        out.sort(key=lambda c: (c["name"].casefold() or "\uffff", c["email"].casefold()))
        return out, skipped

    @staticmethod
    def suggest(table: dict) -> dict:
        return table_rows.suggest_mapping(table["headers"])

    @staticmethod
    def check(table: dict, mapping: dict, now: datetime | None = None) -> dict:
        """Resumen para la pantalla: filas listas, con errores y avisos, con el
        número de fila tal como lo ve el usuario en Excel (la cabecera es la 1)."""
        rows = table_rows.validate_rows(table, mapping, now=now)
        errors = [(r["row"] + 2, table_rows.ROW_MESSAGES[r["errors"][0]])
                  for r in rows if r["errors"]]
        dups = sum(1 for r in rows if "duplicate_email" in r["warnings"])
        return {"ok": sum(1 for r in rows if r["ok"]), "bad": len(errors),
                "errors": errors[:MAX_ERRORS_SHOWN], "more": max(0, len(errors) - MAX_ERRORS_SHOWN),
                "duplicates": dups}

    # ------------------------------------------------------------ plantillas
    @staticmethod
    def template_name(kind: str) -> str:
        return TEMPLATE_KINDS[kind][0]

    def write_template(self, kind: str, path: Path) -> None:
        Path(path).write_bytes(TEMPLATE_KINDS[kind][1]())
        self.audit.write("table_template_saved", kind=kind)


__all__ = ["TablesService", "TableStoreError"]
