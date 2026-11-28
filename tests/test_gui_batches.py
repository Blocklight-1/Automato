"""Pantalla de Lotes, paso 6a: tablas y plantillas (sin procesos: lector inyectado,
salvo una prueba con el lector aislado de verdad)."""
from __future__ import annotations

import shutil
import time
import unittest
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from core import permissions, secrets_store
from core import table_reader as tr
from core.table_store import TableStore
from gui import qt_loader
from gui.settings import Settings
from tests.support import new_data_paths
from tests.test_tables import TEST_READER_AC

_DAY = (datetime.now() + timedelta(days=10)).strftime("%d/%m/%Y")
TABLE = {"format": "csv", "headers": ["E-mail", "Nombre", "Fecha y hora"],
         "rows": [["ana@example.com", "Ana", f"{_DAY} 10:00"],
                  ["no-es-correo", "X", f"{_DAY} 10:00"],
                  ["luis@example.com", "Luis", _DAY],
                  ["ana@example.com", "Ana bis", f"{_DAY} 11:00"]],
         "dates": []}


class BatchesPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        qt_loader.load()
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication(["t", "-platform", "offscreen"])

    def setUp(self):
        from gui import theme
        from gui.batches_page import BatchesPage
        from gui.batches_service import TablesService
        self.data = new_data_paths()
        for d in self.data.all_dirs():
            d.mkdir(parents=True, exist_ok=True)
        permissions.write_default_policy(self.data.policy_file)
        self.key = f"test-{uuid.uuid4().hex[:12]}/audit-key"
        self.prefix = f"test-{uuid.uuid4().hex[:12]}/tables"
        self.settings = Settings(self.data, self.key)
        self.read_result = TABLE
        self.asked, self.answer = [], True
        self.saved_to = None

        def reader(path, audit):
            if isinstance(self.read_result, Exception):
                raise self.read_result
            return self.read_result
        store = None
        self.service = TablesService(self.settings, reader=reader)
        self.service.store = TableStore(self.data, self.service.audit, key_prefix=self.prefix)
        self.page = BatchesPage(self.service, theme.TOKENS["light"],
                                ask=lambda t: self.asked.append(t) or self.answer,
                                ask_open=lambda: "C:/x/Clientes de marzo.csv",
                                ask_save=lambda name, kind: self.saved_to)
        del store

    def tearDown(self):
        for m in self.service.store.list():
            secrets_store.delete(f"{self.prefix}/{m['id']}")
        self.page.close()
        self.page.deleteLater()
        self.app.processEvents()
        secrets_store.delete(f"audit-anchor/{self.key}/config")
        secrets_store.delete(self.key)
        shutil.rmtree(self.data.root, ignore_errors=True)

    def wait(self, pred, timeout=5.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.app.processEvents()
            if pred():
                return True
            time.sleep(0.02)
        return False

    def audit(self) -> str:
        f = self.data.audit_dir / "config.jsonl"
        return f.read_text(encoding="utf-8") if f.exists() else ""

    def import_table(self):
        self.page.pick_btn.click()
        self.assertTrue(self.wait(lambda: self.page.sheet.isVisibleTo(self.page)))

    def test_empty_state(self):
        self.assertFalse(self.page.empty.isHidden())
        self.assertTrue(self.page.list.isHidden())
        self.assertFalse(self.page.sheet.isVisibleTo(self.page))

    def test_import_suggests_columns_and_explains_errors(self):
        self.import_table()
        p = self.page
        self.assertEqual(p.sheet_title.text(), "4 filas y 3 columnas")
        self.assertEqual(p.preview.columnCount(), 3)
        self.assertEqual(p.preview.item(0, 0).text(), "ana@example.com")
        self.assertEqual(p.combos["email"].currentData(), 0)
        self.assertEqual(p.combos["name"].currentData(), 1)
        self.assertEqual(p.combos["send_at"].currentData(), 2)
        self.assertIsNone(p.combos["request"].currentData())
        self.assertEqual(p.summary.text(), "2 filas listas, 2 con errores")
        text = p.problems.text()
        self.assertIn("Fila 3: El correo no es válido.", text)
        self.assertIn("Fila 4: Falta la hora de envío (solo hay fecha).", text)
        self.assertIn("repiten un correo", text)
        self.assertEqual(p.name.text(), "Clientes de marzo")
        self.assertTrue(p.save_btn.isEnabled())

    def test_mapping_rules(self):
        self.import_table()
        p = self.page
        p.combos["email"].setCurrentIndex(0)   # ninguna
        self.assertEqual(p.summary.text(), "Elige la columna del correo")
        self.assertFalse(p.save_btn.isEnabled())
        p.combos["email"].setCurrentIndex(p.combos["email"].findData(1))
        self.assertEqual(p.summary.text(), "Hay una columna elegida dos veces")
        p.combos["name"].setCurrentIndex(0)
        p.combos["send_at"].setCurrentIndex(0)
        self.assertEqual(p.summary.text(), "0 filas listas, 4 con errores")

    def test_save_list_and_delete(self):
        self.import_table()
        p = self.page
        p.name.setText("  Clientes   de marzo ")
        p.save_btn.click()
        self.assertEqual(p.notice.text(), "Tabla «Clientes de marzo» guardada.")
        self.assertFalse(p.sheet.isVisibleTo(p))
        self.assertEqual(p.list.count(), 1)
        self.assertTrue(p.list.item(0).text().startswith("Clientes de marzo\n4 filas, 3 columnas"))
        [saved] = self.service.tables()
        self.assertEqual(self.service.store.load(saved["id"])["mapping"],
                         {"email": 0, "name": 1, "send_at": 2})
        self.assertIn("table_saved", self.audit())
        self.assertNotIn("Clientes", self.audit())
        p.list.setCurrentRow(0)
        self.answer = False
        p.delete_btn.click()
        self.assertEqual(p.list.count(), 1)          # cancelado
        self.answer = True
        p.delete_btn.click()
        self.assertIn("no se puede recuperar", self.asked[-1])
        self.assertEqual(p.list.count(), 0)
        self.assertEqual(p.notice.text(), "Tabla «Clientes de marzo» borrada.")
        self.assertIn("table_deleted", self.audit())

    def test_read_error_shown_in_spanish(self):
        self.read_result = tr.TableReadError("xls_or_encrypted")
        self.page.pick_btn.click()
        self.assertTrue(self.wait(lambda: not self.page.error.isHidden()))
        self.assertIn("guárdalo como .xlsx", self.page.error.text())
        self.assertFalse(self.page.sheet.isVisibleTo(self.page))
        self.read_result = RuntimeError("detalle interno con datos")
        self.page.pick_btn.click()
        self.assertTrue(self.wait(lambda: self.page.error.text()
                                  == "No se ha podido leer el archivo."))

    def test_discard(self):
        self.import_table()
        self.page.discard_btn.click()
        self.assertFalse(self.page.sheet.isVisibleTo(self.page))
        self.assertEqual(self.service.tables(), [])

    def test_templates(self):
        self.saved_to = str(self.data.root / "plantilla.xlsx")
        self.page.xlsx_btn.click()
        self.assertTrue(Path(self.saved_to).read_bytes().startswith(b"PK"))
        self.assertIn("Plantilla guardada", self.page.notice.text())
        self.saved_to = str(self.data.root / "plantilla.csv")
        self.page.csv_btn.click()
        self.assertTrue(Path(self.saved_to).read_bytes().startswith(b"\xef\xbb\xbfCorreo;"))
        self.saved_to = None
        self.page.csv_btn.click()                     # cancelado: nada cambia
        self.assertIn("table_template_saved", self.audit())

    def test_template_roundtrip_with_isolated_reader(self):
        """La plantilla descargada se importa tal cual con el lector aislado real."""
        self.saved_to = str(self.data.root / "plantilla.xlsx")
        self.page.xlsx_btn.click()
        self.service._reader = lambda path, audit: tr.read_file(path, audit=audit,
                                                                ac_name=TEST_READER_AC)
        self.page._ask_open = lambda: self.saved_to
        self.import_table()
        self.assertEqual(self.page.summary.text(), "2 filas listas")


if __name__ == "__main__":
    unittest.main()
