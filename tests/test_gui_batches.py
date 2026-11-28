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


class ComposeTests(BatchesPageTests):
    """Paso 6b: preparar, revisar y aprobar (controlador simulado)."""
    test_empty_state = test_import_suggests_columns_and_explains_errors = None
    test_mapping_rules = test_save_list_and_delete = test_read_error_shown_in_spanish = None
    test_discard = test_templates = test_template_roundtrip_with_isolated_reader = None

    def setUp(self):
        super().setUp()
        p = self.page
        self.infos, self.emitted = [], {}
        p.compose._info = self.infos.append
        p.compose._ask = lambda t: self.asked.append(t) or self.answer
        for name in ("prepare_requested", "draft_requested", "approve_requested"):
            getattr(p, name).connect(lambda *a, name=name: self.emitted.setdefault(name, []).append(a))
        from core import batch as bt
        self.bt = bt
        p.edit_row = lambda prep, row, s, b: bt.edit_row(prep, row, s, b, self.policy())
        self.table = {"format": "csv", "headers": ["Correo", "Nombre", "Petición"],
                      "rows": [["ana@example.com", "Ana", "Saluda"],
                               ["eva@example.com", "[TU NOMBRE]", "Saluda"],
                               ["mal", "X", "Saluda"]], "dates": []}
        self.service.save("Clientes", self.table, {"email": 0, "name": 1, "request": 2})
        p.refresh()
        p.list.setCurrentRow(0)

    def policy(self):
        return permissions.load_policy(self.data.policy_file)

    def open_compose(self, gmail=True):
        p = self.page
        p.use_btn.click()
        p.on_gmail_state({"state": "connected" if gmail else "disconnected"})
        return p.compose

    def prepared_template(self, output="draft"):
        return self.bt.prepare(self.table, {"email": 0, "name": 1}, "Hola {Nombre}",
                               "Hola {Nombre}, saludos.", output, self.policy())

    def test_needs_gmail_and_send_follows_settings(self):
        c = self.open_compose(gmail=False)
        self.assertFalse(c.isHidden())
        self.assertFalse(c.gmail_note.isHidden())
        self.assertFalse(c.prepare_btn.isEnabled())
        self.assertFalse(self.page.use_btn.isEnabled())       # ya hay uno abierto
        self.page.on_gmail_state({"state": "connected"})
        self.assertTrue(c.prepare_btn.isEnabled())
        self.assertFalse(c.out_send.isEnabled())               # E1: modo solo borradores
        self.assertFalse(c.send_off.isHidden())
        permissions.set_sending(self.data.policy_file, mode="approve_send")
        c._sync_compose()
        self.assertTrue(c.out_send.isEnabled())

    def test_template_errors_and_prepare(self):
        c = self.open_compose()
        c.subject.setText("Hola {Apellido}")
        c.body.setPlainText("x")
        c.prepare_btn.click()
        self.assertIn("Apellido", self.infos[-1])
        self.assertNotIn("prepare_requested", self.emitted)
        c.subject.setText("Hola {Nombre}")
        c.prepare_btn.click()
        [(params,)] = self.emitted["prepare_requested"]
        self.assertEqual((params["mode"], params["output"], params["subject"]),
                         ("template", "draft", "Hola {Nombre}"))

    def test_review_include_reviewed_edit_and_approve(self):
        from PySide6.QtCore import Qt
        c = self.open_compose()
        prep = self.prepared_template()
        c.on_prepared(prep)
        self.assertTrue(c.review.isVisibleTo(c))
        self.assertEqual(c.summary.text(), "1 listos, 1 para revisar, 1 con errores")
        self.assertEqual(c.included(), {0})
        self.assertEqual(c.approve_btn.text(), "Aprobar y crear 1 correo")
        # Error: ni siquiera se puede marcar.
        self.assertFalse(c.grid.item(2, 0).flags() & Qt.ItemIsUserCheckable)
        # Para revisar: marcarla directamente no basta.
        c.grid.item(1, 0).setCheckState(Qt.Checked)
        self.assertEqual(c.included(), {0})
        self.assertIn("léela", c.error.text())
        c.grid.selectRow(1)
        self.assertFalse(c.d_reviewed.isHidden())
        c.d_reviewed.setChecked(True)
        self.assertEqual(c.included(), {0, 1})
        # Editar la fila 0 (F4).
        c.grid.selectRow(0)
        c.edit_btn.click()
        c.d_body.setPlainText("Texto mío")
        c.edit_btn.click()
        self.assertEqual(prep["rows"][0]["args"]["origin"], "user")
        self.assertEqual(prep["rows"][0]["args"]["body"], "Texto mío")
        # Aprobar: primero el aviso legal (solo la primera vez) y la confirmación.
        self.answer = False
        c.approve_btn.click()
        self.assertTrue(self.infos[-1].startswith("Antes de tu primer envío"))
        self.assertNotIn("approve_requested", self.emitted)
        n_infos = len(self.infos)
        self.answer = True
        c.approve_btn.click()
        self.assertEqual(len(self.infos), n_infos)        # el aviso ya no sale
        self.assertIn("¿Aprobar 2 correos?", self.asked[-1])
        [(batch, include, reviewed)] = self.emitted["approve_requested"]
        self.assertEqual((include, reviewed), ({0, 1}, {1}))
        self.page.on_approved(batch["batch_id"])
        self.assertTrue(c.isHidden())
        self.assertIn("Lote aprobado", self.page.notice.text())

    def test_edit_that_adds_link_becomes_error(self):
        c = self.open_compose()
        prep = self.prepared_template()
        c.on_prepared(prep)
        c.grid.selectRow(0)
        c.edit_btn.click()
        c.d_body.setPlainText("Entra en https://evil.com")
        c.edit_btn.click()
        self.assertEqual(prep["rows"][0]["status"], "error")
        self.assertEqual(c.included(), set())
        self.assertFalse(c.approve_btn.isEnabled())

    def test_ai_mode_drafts_and_retries(self):
        c = self.open_compose()
        c.mode_ai.setChecked(True)
        self.assertTrue(c.no_request.isHidden())
        names = [cb.text() for _, cb in c.context_checks]
        self.assertEqual(names, ["Darle a la IA la columna «Nombre»"])
        c.prepare_btn.click()
        [(params,)] = self.emitted["prepare_requested"]
        self.assertEqual((params["mode"], params["context_cols"]), ("ai", [1]))
        prep = self.bt.prepare_ai(self.table, {"email": 0, "name": 1, "request": 2}, "draft",
                                  self.policy(), context_cols=[1])
        c.on_prepared(prep)
        self.assertEqual(len(self.emitted["draft_requested"]), 1)   # empieza sola
        self.assertFalse(c.approve_btn.isEnabled())
        c.on_progress(1, 2)
        self.assertEqual(c.progress.text(), "Redactando 1 de 2…")
        self.bt.apply_ai_draft(prep, 0, {"to": "ana@example.com", "subject": "S", "body": "B"},
                               self.policy())
        self.bt.apply_ai_failure(prep, 1, "timeout")
        c.on_drafted({"ready": 1, "failed": 1})
        self.assertFalse(c.retry_btn.isHidden())
        self.assertTrue(c.approve_btn.isEnabled())
        c.retry_btn.click()
        self.assertEqual(self.emitted["draft_requested"][-1][1], {1})

    def test_no_request_column_blocks_ai(self):
        self.service.save("Sin petición", self.table, {"email": 0})
        self.page.refresh()
        names = [self.page.list.item(i).text().splitlines()[0]
                 for i in range(self.page.list.count())]
        self.page.list.setCurrentRow(names.index("Sin petición"))
        c = self.open_compose()
        c.mode_ai.setChecked(True)
        self.assertFalse(c.no_request.isHidden())
        self.assertFalse(c.prepare_btn.isEnabled())


class AgendaTests(BatchesPageTests):
    """Paso 7: agenda del correo manual a partir de las tablas guardadas."""
    test_empty_state = test_import_suggests_columns_and_explains_errors = None
    test_mapping_rules = test_save_list_and_delete = test_read_error_shown_in_spanish = None
    test_discard = test_templates = test_template_roundtrip_with_isolated_reader = None

    def setUp(self):
        super().setUp()
        table = {"format": "csv", "headers": ["Correo", "Nombre"],
                 "rows": [["luis@example.com", "Luis"], ["ana@example.com", "Ana‮etnecalpmI"],
                          ["mal", "X"], ["ANA@example.com", "Ana bis"], ["zoe@example.com", ""]],
                 "dates": []}
        self.tid = self.service.save("Agenda", table, {"email": 0, "name": 1})

    def test_contacts_valid_unique_sorted_and_clean(self):
        contacts, skipped = self.service.contacts(self.tid)
        self.assertEqual(skipped, 1)
        self.assertEqual([c["email"] for c in contacts],
                         ["ana@example.com", "luis@example.com", "zoe@example.com"])
        self.assertEqual(contacts[0]["name"], "AnaetnecalpmI")        # sin el carácter bidi
        no_email = self.service.save("Sin correo", {**TABLE}, {})
        with self.assertRaises(KeyError):
            self.service.contacts(no_email)

    def test_dialog_search_and_choose(self):
        from gui.contacts_dialog import ContactsDialog
        d = ContactsDialog(self.service)
        self.assertEqual(d.tables.currentText(), "Agenda")
        self.assertEqual(d.list.count(), 3)
        self.assertIn("1 filas sin un correo válido", d.note.text())
        d.search.setText("LUIS")
        self.assertEqual(d.list.count(), 1)
        d.use_btn.click()
        self.assertEqual(d.chosen, "luis@example.com")
        d.deleteLater()

    def test_dialog_without_tables(self):
        from gui.contacts_dialog import EMPTY, ContactsDialog
        self.service.delete(self.tid)
        d = ContactsDialog(self.service)
        self.assertEqual(d.note.text(), EMPTY)
        self.assertFalse(d.use_btn.isEnabled())
        d.deleteLater()

    def test_manual_page_fills_to_field_only(self):
        from gui import theme
        from gui.manual_page import ManualPage
        page = ManualPage(theme.TOKENS["light"], self.settings)
        self.assertTrue(page.agenda_btn.isHidden())          # sin servicio, sin agenda
        page.set_contacts(self.service)
        self.assertFalse(page.agenda_btn.isHidden())

        class Fake:
            chosen = "ana@example.com"

            def exec(self):
                return 1
        page._agenda_dialog = Fake
        page.m_subject.setText("Asunto")
        page.agenda_btn.click()
        self.assertEqual((page.m_to.text(), page.m_subject.text()), ("ana@example.com", "Asunto"))
        page.deleteLater()
