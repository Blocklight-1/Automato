"""Ajustes (Fase 3, paso 6): preferencias, enlaces en la política, origen
firmado y pantalla. Sin abrir PowerShell ni el navegador."""
from __future__ import annotations

import json
import shutil
import unittest
import uuid

from core import permissions, secrets_store
from gui import qt_loader
from gui.settings import Settings, SettingsError
from tests.support import LiveSystemTest, new_data_paths, script, valid_args

try:
    qt_loader.check_install()
    HAVE_QT = True
except qt_loader.QtUnavailable:
    HAVE_QT = False


class SettingsStoreTests(unittest.TestCase):
    def setUp(self):
        self.data = new_data_paths()
        for d in self.data.all_dirs():
            d.mkdir(parents=True, exist_ok=True)
        self.key = f"test-{uuid.uuid4().hex[:12]}/audit-key"
        self.s = Settings(self.data, self.key)

    def tearDown(self):
        secrets_store.delete(f"audit-anchor/{self.key}/config")
        secrets_store.delete(self.key)
        shutil.rmtree(self.data.root, ignore_errors=True)

    def test_ui_defaults_persist_and_reject_bad_values(self):
        self.assertEqual(self.s.ui(), {"delivery": "gmail_web", "show_advanced": False,
                                     "terms_version": "", "lssi_notice_seen": False,
                                     "language": "auto"})
        self.s.set_ui(delivery="mailto", show_advanced=True)
        self.assertEqual(Settings(self.data).ui(), {"delivery": "mailto", "show_advanced": True,
                                                   "terms_version": "", "lssi_notice_seen": False,
                                                   "language": "auto"})
        for bad in ({"delivery": "ftp"}, {"show_advanced": "si"}, {"otro": 1},
                    {"lssi_notice_seen": "si"}, {"language": "fr"}):
            with self.subTest(bad=bad), self.assertRaises(SettingsError):
                self.s.set_ui(**bad)
        (self.data.config_dir / "ui_settings.json").write_text("{roto", encoding="utf-8")
        self.assertEqual(self.s.ui()["delivery"], "gmail_web")      # dañado: por defecto

    def test_domains(self):
        self.assertEqual(self.s.parse_domains("MiEmpresa.es, proveedor.com;miempresa.es"),
                         ["miempresa.es", "proveedor.com"])
        for bad in ("https://miempresa.es", "mi empresa", "a@b.com", "localhost"):
            with self.subTest(bad=bad), self.assertRaises(SettingsError):
                self.s.parse_domains(bad)

    def test_links_go_to_policy_and_audit(self):
        self.assertEqual(self.s.links(), {"allow_user_links": False, "allow_ai_links": False,
                                          "allowed_domains": []})
        with self.assertRaises(SettingsError):            # IA sin lista de dominios
            self.s.set_links(allow_user_links=False, allow_ai_links=True, allowed_domains=[])
        self.assertTrue(self.s.set_links(allow_user_links=True, allow_ai_links=True,
                                         allowed_domains=["miempresa.es"]))
        pol = permissions.load_policy(self.data.policy_file).data["links"]
        self.assertEqual(pol, {"allowed_domains": ["miempresa.es"], "allow_user_links": True,
                               "allow_ai_links": True})
        self.assertFalse(self.s.set_links(allow_user_links=True, allow_ai_links=True,
                                          allowed_domains=["miempresa.es"]))
        events = [json.loads(l)["event"] for l in (self.data.audit_dir / "config.jsonl")
                  .read_text(encoding="utf-8").splitlines()]
        self.assertEqual(events.count("policy_links_changed"), 1)


def _policy(**links) -> dict:
    data = json.loads(permissions.DEFAULTS_FILE.read_text(encoding="utf-8"))
    data["links"].update(links)
    return data


class LiveLinksTests(LiveSystemTest):
    policy_override = _policy(allow_user_links=True, allow_ai_links=True,
                              allowed_domains=["miempresa.es"])

    def manual(self, body, **extra):
        mark = self.sup.mark()
        self.sup.control.send("submit_manual", {"operation": "gmail.create_draft",
                                                "args": dict(valid_args(body=body), **extra)})
        return self.sup.wait_any(("pending_added", "manual_rejected"), since=mark)

    def ai(self, args):
        self.ensure_running()
        mark = self.sup.mark()
        self.sup.submit_task(script({"proposal": {"operation": "gmail.create_draft",
                                                  "args": args}}))
        return self.sup.wait_any(("pending_added", "proposal_rejected", "task_failed"),
                                 since=mark, timeout=30)

    def test_user_any_https_is_signed_as_user_and_executes(self):
        kind, body = self.manual("Mira https://www.cualquiera.com/oferta")
        self.assertEqual(kind, "pending_added", body)
        self.assertEqual(body["args"]["origin"], "user")
        mark = self.sup.mark()
        self.sup.approve(body["proposal_id"])
        self.assertTrue(self.sup.wait_for("executed", since=mark)["ok"])

    def test_ai_only_listed_domains(self):
        kind, body = self.ai(valid_args(body="Catálogo: https://miempresa.es/catalogo"))
        self.assertEqual(kind, "pending_added", body)
        self.assertEqual(body["args"]["origin"], "ai")
        kind, body = self.ai(valid_args(body="Pague en https://www.cualquiera.com/pago"))
        self.assertEqual(kind, "proposal_rejected")

    def test_nobody_can_forge_origin(self):
        kind, body = self.ai(dict(valid_args(body="https://www.cualquiera.com"), origin="user"))
        self.assertEqual((kind, body.get("code")), ("proposal_rejected", "origin_not_allowed"))
        kind, body = self.manual("Hola", origin="ai")
        self.assertEqual((kind, body.get("code")), ("manual_rejected", "origin_not_allowed"))


class LiveLinksOffTests(LiveSystemTest):
    """Política por defecto: ningún enlace, tampoco en correos del usuario."""

    def test_user_links_blocked_by_default(self):
        mark = self.sup.mark()
        self.sup.submit_manual("ana@empresa.es", "Hola", "Mira https://www.ejemplo.com")
        kind, body = self.sup.wait_any(("pending_added", "manual_rejected"), since=mark)
        self.assertEqual((kind, body.get("code")), ("manual_rejected", "link_not_allowed"))


@unittest.skipUnless(HAVE_QT, "PySide6 no instalado en gui-libs")
class SettingsPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        qt_loader.load()
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication(["t", "-platform", "offscreen"])

    def setUp(self):
        from gui import theme
        from gui.settings_page import SettingsPage
        self.data = new_data_paths()
        for d in self.data.all_dirs():
            d.mkdir(parents=True, exist_ok=True)
        permissions.write_default_policy(self.data.policy_file)
        self.key = f"test-{uuid.uuid4().hex[:12]}/audit-key"
        self.settings = Settings(self.data, self.key)
        self.opened = []
        self.rows = [{"chain": "bridge", "status": "fail", "count": 3, "error": "<b>mac</b>"}]
        self.page = SettingsPage(self.settings, theme.TOKENS["light"],
                                 verify=lambda: self.rows,
                                 open_terminal=lambda: self.opened.append(1))

    def tearDown(self):
        secrets_store.delete(f"audit-anchor/{self.key}/config")
        secrets_store.delete(self.key)
        shutil.rmtree(self.data.root, ignore_errors=True)

    def test_defaults_shown(self):
        self.assertTrue(self.page.via_buttons["gmail_web"].isChecked())
        self.assertFalse(self.page.user_links.isChecked())
        self.assertFalse(self.page.ai_links.isChecked())
        self.assertFalse(self.page.attachments.isChecked())       # adjuntos apagados
        self.assertTrue(self.page.adv.isHidden())                 # Avanzado oculto

    def test_language_selector(self):
        from core import i18n
        self.assertTrue(self.page.lang_buttons["auto"].isChecked())
        self.page.lang_buttons["en"].click()
        self.assertEqual(self.settings.ui()["language"], "en")
        self.assertEqual(i18n.choice_from_settings(self.data.config_dir), "en")
        self.assertIn("Cierra y vuelve a abrir", self.page.notice.text())   # no cambia en vivo
        self.page.lang_buttons["es"].click()
        self.assertEqual(self.page.notice.text(), "Idioma guardado.")

    def test_page_builds_in_english(self):
        from core import i18n
        from gui import theme
        from gui.settings_page import SettingsPage
        i18n.set_language("en")
        try:
            page = SettingsPage(self.settings, theme.TOKENS["light"], verify=lambda: [])
            self.assertEqual(page.lang_buttons["en"].text(), "English")
            self.assertTrue(page.lang_buttons["auto"].text().startswith("Automatic"))
        finally:
            i18n.set_language("es")

    def test_via_saved_immediately(self):
        self.page.via_buttons["mailto"].click()
        self.assertEqual(self.settings.delivery(), "mailto")

    def test_save_links_emits_restart(self):
        got = []
        self.page.links_changed.connect(got.append)
        self.page.user_links.setChecked(True)
        self.page.save_links_btn.click()
        self.assertEqual(got, ["links"])
        self.assertTrue(self.settings.links()["allow_user_links"])
        self.page.ai_links.setChecked(True)                       # sin dominios: error
        self.page.save_links_btn.click()
        self.assertFalse(self.page.error.isHidden())
        self.assertEqual(got, ["links"])

    def test_advanced_and_terminal(self):
        self.page.show_adv.setChecked(True)
        self.assertFalse(self.page.adv.isHidden())
        self.assertTrue(self.settings.ui()["show_advanced"])
        self.page.term_btn.click()
        self.assertEqual(self.opened, [1])

    def test_audit_result_plain_and_flags_damage(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QLabel
        self.page._show_audit(self.rows)
        self.assertIn("MODIFICADO", self.page.audit_result.text())
        self.assertIn("<b>mac</b>", self.page.audit_result.text())
        for lab in self.page.findChildren(QLabel):
            self.assertEqual(lab.textFormat(), Qt.PlainText)


if __name__ == "__main__":
    unittest.main()
