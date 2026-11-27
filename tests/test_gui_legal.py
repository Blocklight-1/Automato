"""Aviso de responsabilidad del primer arranque y "Acerca de" (Fase 6, paso 1)."""
from __future__ import annotations

import json
import shutil
import unittest
import uuid

from core import permissions, secrets_store
from gui import qt_loader
from gui.settings import Settings, SettingsError
from tests.support import new_data_paths


class LegalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        qt_loader.load()
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication(["t", "-platform", "offscreen"])

    def setUp(self):
        self.data = new_data_paths()
        for d in self.data.all_dirs():
            d.mkdir(parents=True, exist_ok=True)
        permissions.write_default_policy(self.data.policy_file)
        self.key = f"test-{uuid.uuid4().hex[:12]}/audit-key"
        self.settings = Settings(self.data, self.key)

    def tearDown(self):
        secrets_store.delete(f"audit-anchor/{self.key}/config")
        secrets_store.delete(self.key)
        shutil.rmtree(self.data.root, ignore_errors=True)

    def audit_text(self) -> str:
        f = self.data.audit_dir / "config.jsonl"
        return f.read_text(encoding="utf-8") if f.exists() else ""

    def fake_dialog(self, accept: bool, checked: bool):
        from PySide6.QtWidgets import QDialog
        from gui.legal import TermsDialog
        test = self

        class Fake(TermsDialog):
            def exec(self):
                test.shown += 1
                self.checkbox.setChecked(checked)
                return QDialog.Accepted if accept else QDialog.Rejected
        return Fake

    def test_dialog_defaults_are_safe(self):
        from gui.legal import TermsDialog
        d = TermsDialog()
        self.assertFalse(d.ok_btn.isEnabled())
        self.assertTrue(d.quit_btn.isDefault())
        d.checkbox.setChecked(True)
        self.assertTrue(d.ok_btn.isEnabled())
        d.deleteLater()

    def test_first_run_asks_once_and_audits(self):
        from gui.legal import TERMS_VERSION, ensure_terms
        self.shown = 0
        self.assertTrue(ensure_terms(self.settings, self.fake_dialog(True, True)))
        self.assertEqual(self.settings.ui()["terms_version"], TERMS_VERSION)
        self.assertIn("terms_accepted", self.audit_text())
        self.assertTrue(ensure_terms(self.settings, self.fake_dialog(True, True)))
        self.assertEqual(self.shown, 1)  # la segunda vez ya no se pregunta

    def test_quit_or_unchecked_does_not_accept(self):
        from gui.legal import ensure_terms
        self.shown = 0
        for accept, checked in ((False, False), (False, True), (True, False)):
            with self.subTest(accept=accept, checked=checked):
                self.assertFalse(ensure_terms(self.settings, self.fake_dialog(accept, checked)))
        self.assertEqual(self.settings.ui()["terms_version"], "")
        self.assertNotIn("terms_accepted", self.audit_text())

    def test_new_terms_version_asks_again(self):
        from gui.legal import ensure_terms
        self.settings.set_ui(terms_version="2000-01-01")
        self.shown = 0
        self.assertTrue(ensure_terms(self.settings, self.fake_dialog(True, True)))
        self.assertEqual(self.shown, 1)

    def test_bad_values_rejected(self):
        with self.assertRaises(SettingsError):
            self.settings.set_ui(terms_version=1)
        with self.assertRaises(SettingsError):
            self.settings.set_ui(terms_version="x" * 33)
        f = self.data.config_dir / "ui_settings.json"
        f.write_text(json.dumps({"terms_version": ["x"]}), encoding="utf-8")
        self.assertEqual(self.settings.ui()["terms_version"], "")

    def test_about_section_in_settings(self):
        from gui import theme
        from gui.legal import about_text
        from gui.settings_page import SettingsPage
        from PySide6.QtWidgets import QLabel
        text = about_text()
        self.assertIn("Blocklight", text)
        self.assertIn("Blocklight-1", text)
        self.assertIn("NOTICE", text)
        self.assertNotIn("[ENLACE", text)  # sin repositorio, no se muestra un marcador
        page = SettingsPage(self.settings, theme.TOKENS["light"], open_url=lambda u: None)
        labels = [w.text() for w in page.findChildren(QLabel)]
        self.assertIn("Acerca de Automato", labels)
        self.assertIn(text, labels)
        page.close()
        page.deleteLater()
        self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
