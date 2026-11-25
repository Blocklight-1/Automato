"""Fase 4, pasos 4b y 4c: Ajustes (cuenta de Gmail, qué pasa al aprobar, tus datos).

Qt sin pantalla, Supervisor simulado. Ninguna prueba toca la política, la
auditoría ni Credential Manager reales: datos temporales y clave de auditoría
de prueba, que se borra en tearDown.
"""
from __future__ import annotations

import shutil
import threading
import time
import unittest
import uuid

from connectors.gmail.cli import (AUTO_ALL_DISCLAIMER, AUTO_MANUAL_NOTE, CODE_TEXT, MODE_TEXT,
                                  STATE_TEXT)
from core import permissions, secrets_store
from gui import qt_loader
from gui.settings import Settings
from tests.support import new_data_paths

try:
    qt_loader.check_install()
    HAVE_QT = True
except qt_loader.QtUnavailable:
    HAVE_QT = False

CLIENT_ID = "123456789012-abcdefgh12345678.apps.googleusercontent.com"
SECRET = "GOCSPX-abcDEF1234_xyz-9876"


@unittest.skipUnless(HAVE_QT, "PySide6 no instalado en gui-libs")
class GmailSettingsTests(unittest.TestCase):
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
        self.page = SettingsPage(self.settings, theme.TOKENS["light"],
                                 open_url=self.opened.append)
        self.status, self.connects, self.cancels, self.disconnects = [], [], [], []
        self.page.gmail_status_requested.connect(lambda: self.status.append(1))
        self.page.gmail_connect_requested.connect(lambda a, b: self.connects.append((a, b)))
        self.page.gmail_cancel_requested.connect(lambda: self.cancels.append(1))
        self.page.gmail_disconnect_requested.connect(lambda: self.disconnects.append(1))
        self.page.show()

    def tearDown(self):
        self.page.close()
        self.page.deleteLater()
        self.app.processEvents()
        secrets_store.delete(f"audit-anchor/{self.key}/config")
        secrets_store.delete(self.key)
        shutil.rmtree(self.data.root, ignore_errors=True)

    def audit_text(self) -> str:
        f = self.data.audit_dir / "config.jsonl"
        return f.read_text(encoding="utf-8") if f.exists() else ""

    def connected(self, account="ana@example.com"):
        self.page.on_gmail_state({"state": "connected", "account": account})

    # ------------------------------------------------------------ 4b: estados
    def test_initial_and_checking(self):
        self.assertEqual(self.page.gmail_line.text(), "Comprobando…")
        self.assertTrue(self.page.gmail_form.isHidden())
        self.page.request_gmail_status()
        self.assertEqual(self.status, [1])
        self.assertEqual(self.page.gmail_line.text(), "Comprobando…")

    def test_disconnected_shows_form(self):
        self.page.on_gmail_state({"state": "disconnected"})
        self.assertEqual(self.page.gmail_line.text(), STATE_TEXT["disconnected"].capitalize())
        self.assertFalse(self.page.gmail_form.isHidden())
        self.assertFalse(self.page.connect_btn.isHidden())
        self.assertTrue(self.page.disconnect_btn.isHidden())
        self.assertTrue(self.page.cancel_btn.isHidden())

    def test_connected_shows_account_and_disconnect(self):
        self.connected()
        self.assertEqual(self.page.gmail_line.text(), "Conectada: ana@example.com")
        self.assertTrue(self.page.gmail_form.isHidden())
        self.assertFalse(self.page.disconnect_btn.isHidden())
        self.assertTrue(self.page.connect_btn.isHidden())

    def test_connecting_shows_cancel(self):
        self.page.on_gmail_state({"state": "disconnected"})
        self.page.client_id.setText(CLIENT_ID)
        self.page.secret.setText(SECRET)
        self.page.connect_btn.click()
        self.assertEqual(self.page.gmail_line.text(),
                         "Conectando… Mira tu navegador (hasta 5 minutos)")
        self.assertFalse(self.page.cancel_btn.isHidden())
        self.assertTrue(self.page.gmail_form.isHidden())
        self.page.cancel_btn.click()
        self.assertEqual(self.cancels, [1])

    def test_reconnect_needed_shows_form_again(self):
        self.page.on_gmail_state({"state": "reconnect_needed"})
        self.assertEqual(self.page.gmail_line.text(),
                         STATE_TEXT["reconnect_needed"][0].upper() + STATE_TEXT[
                             "reconnect_needed"][1:])
        self.assertFalse(self.page.gmail_form.isHidden())
        self.assertFalse(self.page.connect_btn.isHidden())

    def test_unavailable_offers_recheck(self):
        self.page.on_gmail_state({"state": "unavailable"})
        self.assertIn("no está disponible", self.page.gmail_line.text())
        self.assertTrue(self.page.gmail_form.isHidden())
        self.assertFalse(self.page.recheck_btn.isHidden())
        self.page.recheck_btn.click()
        self.assertEqual(self.status, [1])

    def test_every_code_shows_its_text(self):
        for code, text in CODE_TEXT.items():
            with self.subTest(code=code):
                self.page.on_gmail_refused(code)
                self.assertFalse(self.page.gmail_error.isHidden())
                self.assertEqual(self.page.gmail_error.text(), text)
                self.page.gmail_error.hide()
                self.page.on_gmail_state({"state": "disconnected", "code": code})
                self.assertEqual(self.page.gmail_error.text(), text)
                self.page.gmail_error.hide()
        self.page.on_gmail_state({"state": "connected", "account": "a@b.es"})
        self.assertTrue(self.page.gmail_error.isHidden())

    # ------------------------------------------------------------ 4b: formulario
    def test_secret_is_password_and_cleared_on_connect(self):
        from PySide6.QtWidgets import QLabel, QLineEdit
        self.page.on_gmail_state({"state": "disconnected"})
        self.assertEqual(self.page.secret.echoMode(), QLineEdit.Password)
        self.assertNotEqual(self.page.client_id.echoMode(), QLineEdit.Password)
        self.page.client_id.setText(CLIENT_ID)
        self.page.secret.setText(SECRET)
        self.page.connect_btn.click()
        self.assertEqual(self.connects, [(CLIENT_ID, SECRET)])
        self.assertEqual(self.page.secret.text(), "")
        self.assertFalse(any(SECRET in lab.text() for lab in self.page.findChildren(QLabel)))
        for w in self.page.findChildren(QLineEdit) + self.page.findChildren(QLabel):
            self.assertNotIn(SECRET, w.toolTip() + w.accessibleName() + w.accessibleDescription())

    def test_bad_id_blocks_connect_and_keeps_nothing_sent(self):
        self.page.on_gmail_state({"state": "disconnected"})
        self.page.client_id.setText("no-es-un-id")
        self.page.secret.setText(SECRET)
        self.page.connect_btn.click()
        self.assertEqual(self.connects, [])
        self.assertEqual(self.page.gmail_error.text(), CODE_TEXT["bad_client_id"])
        self.page.client_id.setText(CLIENT_ID)
        self.page.secret.setText("corto")
        self.page.connect_btn.click()
        self.assertEqual(self.connects, [])
        self.assertEqual(self.page.gmail_error.text(), CODE_TEXT["bad_client_secret"])
        self.assertEqual(self.page.secret.text(), "")

    def test_paste_clears_clipboard(self):
        from PySide6.QtWidgets import QApplication
        self.page.on_gmail_state({"state": "disconnected"})
        clip = QApplication.clipboard()
        clip.setText(SECRET)
        self.page.paste_btn.click()
        self.assertEqual(self.page.secret.text(), SECRET)
        self.assertEqual(clip.text(), "")
        # Un portapapeles que no es un secreto ni se usa ni se vacía.
        clip.setText("hola, esto no vale")
        self.page.secret.clear()
        self.page.paste_btn.click()
        self.assertEqual(self.page.secret.text(), "")
        self.assertEqual(clip.text(), "hola, esto no vale")
        self.assertEqual(self.page.gmail_error.text(), CODE_TEXT["bad_client_secret"])
        clip.clear()

    def test_buttons_disabled_while_busy(self):
        self.page.on_gmail_state({"state": "disconnected"})
        self.page.client_id.setText(CLIENT_ID)
        self.page.secret.setText(SECRET)
        self.page.connect_btn.click()
        self.assertFalse(self.page.connect_btn.isEnabled())
        self.assertFalse(self.page.paste_btn.isEnabled())
        self.page._connect_gmail()          # un segundo intento no emite nada
        self.assertEqual(len(self.connects), 1)
        self.page.on_gmail_refused("user_denied")
        self.assertTrue(self.page.connect_btn.isEnabled())

    # ------------------------------------------------------------ 4b: desconectar
    def test_disconnect_asks_and_falls_back_from_gmail_draft(self):
        self.connected()
        self.page.via_buttons["gmail_draft"].click()
        self.assertEqual(self.settings.delivery(), "gmail_draft")
        asked = []
        self.page._ask = lambda *a, **k: (asked.append(a[2]), False)[1]
        self.page.disconnect_btn.click()
        self.assertEqual(self.disconnects, [])               # dijo que no
        self.assertIn("Se revocará el permiso en Google", asked[0])
        self.page._ask = lambda *a, **k: True
        self.page.disconnect_btn.click()
        self.assertEqual(self.disconnects, [1])
        self.assertEqual(self.page.gmail_line.text(), "Desconectando…")
        self.page.on_gmail_state({"state": "disconnected"})
        self.assertEqual(self.settings.delivery(), "gmail_web")
        self.assertTrue(self.page.via_buttons["gmail_web"].isChecked())
        self.assertFalse(self.page.notice.isHidden())
        self.assertIn("Gmail en el navegador", self.page.notice.text())

    def test_disconnect_keeps_other_delivery(self):
        self.page.via_buttons["mailto"].click()
        self.page.on_gmail_state({"state": "disconnected"})
        self.assertEqual(self.settings.delivery(), "mailto")

    # ------------------------------------------------------------ 4c: vía
    def test_gmail_draft_via_needs_account(self):
        draft = self.page.via_buttons["gmail_draft"]
        self.assertFalse(draft.isEnabled())
        self.page.on_gmail_state({"state": "disconnected"})
        self.assertFalse(draft.isEnabled())
        self.assertEqual(self.page.draft_note.text(), "Conecta tu cuenta arriba.")
        self.connected()
        self.assertTrue(draft.isEnabled())
        self.assertNotEqual(self.page.draft_note.text(), "Conecta tu cuenta arriba.")

    def test_sending_section_only_with_gmail_draft(self):
        self.assertFalse(self.page.sending_box.isEnabled())
        self.connected()
        self.page.via_buttons["gmail_draft"].click()
        self.assertTrue(self.page.sending_box.isEnabled())
        self.page.via_buttons["gmail_web"].click()
        self.assertFalse(self.page.sending_box.isEnabled())

    def enable_sending(self):
        self.connected()
        self.page.via_buttons["gmail_draft"].click()

    # ------------------------------------------------------------ 4c: modos
    def test_modes_saved_in_policy(self):
        self.enable_sending()
        self.assertTrue(self.page.mode_buttons["draft"].isChecked())
        changed = []
        self.page.sending_changed.connect(lambda: changed.append(1))
        self.page.mode_buttons["approve_send"].click()
        self.assertEqual(self.settings.sending()["mode"], "approve_send")
        self.page.mode_buttons["auto_manual"].click()
        self.assertEqual(self.settings.sending()["mode"], "auto_manual")
        self.assertFalse(self.page.auto_manual_note.isHidden())
        self.assertEqual(self.page.auto_manual_note.text(), AUTO_MANUAL_NOTE)
        self.page._confirm_auto_all = lambda: True
        self.page.mode_buttons["auto_all"].click()
        self.assertEqual(self.settings.sending()["mode"], "auto_all")
        self.assertFalse(self.page.auto_all_line.isHidden())
        self.assertEqual(self.page.auto_all_line.text(),
                         "Modo sin aprobación activo: se envía sin que lo revises.")
        self.page.mode_buttons["draft"].click()
        self.assertEqual(self.settings.sending()["mode"], "draft")
        self.assertTrue(self.page.auto_all_line.isHidden())
        self.assertEqual(len(changed), 4)
        self.assertEqual(self.page.notice.text(), "Guardado. Se aplica en el siguiente correo.")
        self.assertEqual(self.audit_text().count("policy_sending_changed"), 4)
        for mode, btn in self.page.mode_buttons.items():
            self.assertIn(MODE_TEXT[mode][:15].lower(), btn.text().lower())

    def test_auto_all_needs_confirmation(self):
        self.enable_sending()
        self.page._confirm_auto_all = lambda: False       # cancela el diálogo
        self.page.mode_buttons["auto_all"].click()
        self.assertEqual(self.settings.sending()["mode"], "draft")
        self.assertTrue(self.page.mode_buttons["draft"].isChecked())
        self.assertFalse(self.page.mode_buttons["auto_all"].isChecked())
        self.assertNotIn("policy_sending_changed", self.audit_text())

    def test_auto_all_dialog_checkbox_gates_button(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QLabel
        from gui.settings_page import AutoAllDialog
        dlg = AutoAllDialog(self.page)
        try:
            self.assertFalse(dlg.ok_btn.isEnabled())
            self.assertTrue(dlg.cancel_btn.isDefault())
            self.assertEqual(dlg.ok_btn.text(), "Activar envío sin aprobación")
            self.assertEqual(dlg.checkbox.text(),
                             "Entiendo que se enviarán correos que no habré revisado")
            dlg.checkbox.setChecked(True)
            self.assertTrue(dlg.ok_btn.isEnabled())
            dlg.checkbox.setChecked(False)
            self.assertFalse(dlg.ok_btn.isEnabled())
            texts = " ".join(lab.text() for lab in dlg.findChildren(QLabel))
            self.assertNotIn("⚠", texts)
            self.assertIn("Un correo enviado no se puede recuperar", texts)
            self.assertIn(AUTO_ALL_DISCLAIMER.split("\n")[0].replace("⚠", "").strip(), texts)
            for lab in dlg.findChildren(QLabel):
                self.assertEqual(lab.textFormat(), Qt.PlainText)
        finally:
            dlg.deleteLater()

    # ------------------------------------------------------------ 4c: límites y pausa
    def test_limits_undo_and_zero_note(self):
        self.enable_sending()
        self.assertEqual(self.page.max_hour.specialValueText(), "Sin límite")
        self.assertEqual(self.page.max_day.specialValueText(), "Sin límite")
        self.assertTrue(self.page.limits_note.isHidden())
        self.page.max_hour.setValue(5)
        self.page.max_day.setValue(20)
        self.page.undo.setValue(45)
        s = self.settings.sending()
        self.assertEqual((s["max_per_hour"], s["max_per_day"], s["undo_seconds"]), (5, 20, 45))
        self.assertTrue(self.page.limits_note.isHidden())
        self.page.max_hour.setValue(0)
        self.assertEqual(self.settings.sending()["max_per_hour"], 0)
        self.assertFalse(self.page.limits_note.isHidden())
        self.assertEqual(self.page.limits_note.text(),
                         "Un error podría enviar muchos correos antes de que lo veas.")
        self.assertEqual((self.page.max_hour.maximum(), self.page.max_day.maximum(),
                          self.page.undo.maximum()), (1000, 10000, 120))
        self.assertGreaterEqual(self.audit_text().count("policy_sending_changed"), 4)

    def test_pause_and_resume_audited(self):
        self.enable_sending()
        self.assertEqual(self.page.pause_btn.text(), "Pausar envíos automáticos")
        self.assertTrue(self.page.pause_state.isHidden())
        self.page.pause_btn.click()
        self.assertTrue(self.settings.sending()["paused"])
        self.assertEqual(self.page.pause_btn.text(), "Reanudar envíos automáticos")
        self.assertFalse(self.page.pause_state.isHidden())
        self.assertEqual(self.page.pause_state.text(), "En pausa")
        self.assertEqual(self.page.pause_state.property("role"), "warn")
        self.page.pause_btn.click()
        self.assertFalse(self.settings.sending()["paused"])
        self.assertTrue(self.page.pause_state.isHidden())
        self.assertEqual(self.audit_text().count("policy_sending_changed"), 2)

    def test_changes_do_not_restart(self):
        restarts = []
        self.page.links_changed.connect(restarts.append)
        self.enable_sending()
        self.page.mode_buttons["approve_send"].click()
        self.page.max_day.setValue(7)
        self.page.pause_btn.click()
        self.assertEqual(restarts, [])

    # ------------------------------------------------------------ tus datos
    def test_profile_saves_and_audits_without_values(self):
        self.page.fill_check.setChecked(True)
        self.page.p_fields["name"].setText("Juan Pérez")
        self.page.p_fields["company"].setText("Tomates SL")
        self.page.save_profile_btn.click()
        p = self.settings.profile()
        self.assertEqual((p["fill_placeholders"], p["name"], p["company"], p["role"]),
                         (True, "Juan Pérez", "Tomates SL", ""))
        self.assertEqual(self.page.notice.text(), "Guardado. Se aplica en el siguiente correo.")
        text = self.audit_text()
        self.assertIn("policy_profile_changed", text)
        self.assertNotIn("Juan", text)
        self.page.save_profile_btn.click()
        self.assertEqual(self.page.notice.text(), "No había cambios que guardar.")

    def test_profile_error_is_shown(self):
        self.page.p_fields["name"].setText("Juan [TU NOMBRE]")
        self.page.save_profile_btn.click()
        self.assertFalse(self.page.error.isHidden())
        self.assertIn("corchetes", self.page.error.text())
        self.assertEqual(self.settings.profile()["name"], "")

    def test_profile_loaded_on_open(self):
        self.settings.set_profile(name="Ana", fill_placeholders=True)
        self.page.reload()
        self.assertEqual(self.page.p_fields["name"].text(), "Ana")
        self.assertTrue(self.page.fill_check.isChecked())

    # ------------------------------------------------------------ guía
    def test_guide_collapsible_and_fixed_urls(self):
        from gui import settings_page as sp
        self.assertTrue(self.page.guide.isHidden())
        self.page.guide_toggle.click()
        self.assertFalse(self.page.guide.isHidden())
        self.page.open_cloud_btn.click()
        self.page.open_perms_btn.click()
        self.assertEqual(self.opened, ["https://console.cloud.google.com/auth/overview/personal",
                                       "https://myaccount.google.com/permissions"])
        self.page._open("https://malo.example/")          # nada fuera de las constantes
        self.page._open(sp.GOOGLE_API_URL)
        self.assertEqual(len(self.opened), 2)
        self.assertEqual(len(sp.GUIDE_STEPS), 5)
        self.assertIn("Personal mode", sp.GUIDE_STEPS[0])

    def test_guide_open_failure_is_reported(self):
        def boom(url):
            raise OSError("no")
        self.page.open_url = boom
        self.page.open_cloud_btn.click()
        self.assertFalse(self.page.error.isHidden())

    # ------------------------------------------------------------ texto plano
    def test_all_labels_plain_text(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QLabel
        evil = "<a href='https://x'>Pulsa</a>"
        self.page.on_gmail_state({"state": "connected", "account": evil})
        self.page.on_gmail_refused("<b>raro</b>")
        self.page.say(evil)
        self.page.fail(evil)
        self.page.guide_toggle.click()
        labels = self.page.findChildren(QLabel)
        self.assertGreater(len(labels), 30)
        for lab in labels:
            self.assertEqual(lab.textFormat(), Qt.PlainText, lab.text())
        self.assertEqual(self.page.gmail_line.text(), f"Conectada: {evil}")


@unittest.skipUnless(HAVE_QT, "PySide6 no instalado en gui-libs")
class GmailControllerTests(unittest.TestCase):
    """El controlador con un Supervisor simulado: hilo propio, sin _busy."""

    @classmethod
    def setUpClass(cls):
        qt_loader.load()
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication(["t", "-platform", "offscreen"])

    def setUp(self):
        from gui.app import _make_controller
        self.ctl = _make_controller()(lambda: None)
        self.states, self.refused = [], []
        self.ctl.gmail_state.connect(self.states.append)
        self.ctl.gmail_refused.connect(self.refused.append)

    def tearDown(self):
        self.pump(lambda: not self.ctl._gmail_busy.locked(), 3.0)   # hilos terminados
        self.ctl.deleteLater()
        self.app.processEvents()

    def pump(self, cond, timeout=3.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.app.processEvents()
            if cond():
                return True
            time.sleep(0.01)
        return False

    def test_without_supervisor(self):
        self.ctl.gmail_status()
        self.ctl.gmail_connect(CLIENT_ID, SECRET)
        self.assertTrue(self.pump(lambda: self.states and self.refused))
        self.assertEqual(self.states[0], {"state": "unavailable"})

    def test_connect_waits_in_own_thread_and_cancel_is_direct(self):
        release = threading.Event()
        calls = []

        class Sup:
            def gmail_status(s):
                return {"state": "disconnected"}

            def mark(s):
                return 0

            def gmail_connect(s, cid, secret):
                calls.append(("connect", cid, secret))

            def wait_any(s, types, since=0, timeout=0):
                return "gmail_auth_opened", {}

            def wait_for(s, kind, since=0, timeout=0):
                release.wait(5)
                return {"state": "connected", "account": "ana@example.com"}

            def gmail_cancel(s):
                calls.append(("cancel",))
                release.set()

        self.ctl.sup = Sup()
        self.ctl.gmail_connect(CLIENT_ID, SECRET)
        self.assertTrue(self.pump(lambda: calls))
        # _busy sigue libre: la conexión no bloquea el resto de la aplicación.
        self.assertTrue(self.ctl._busy.acquire(blocking=False))
        self.ctl._busy.release()
        self.assertFalse(self.ctl._gmail_busy.acquire(blocking=False))   # su cerrojo, ocupado
        self.ctl.gmail_cancel()                                           # sin cerrojo
        self.assertTrue(self.pump(lambda: self.states))
        self.assertEqual(self.states[-1]["state"], "connected")
        self.assertEqual(calls[0], ("connect", CLIENT_ID, SECRET))
        self.assertIn(("cancel",), calls)

    def test_refused_is_forwarded_with_code_only(self):
        class Sup:
            def gmail_status(s):
                return {"state": "disconnected"}

            def mark(s):
                return 0

            def gmail_connect(s, cid, secret):
                pass

            def wait_any(s, types, since=0, timeout=0):
                return "gmail_auth_refused", {"code": "auth_url_invalid"}

        self.ctl.sup = Sup()
        self.ctl.gmail_connect(CLIENT_ID, SECRET)
        self.assertTrue(self.pump(lambda: self.refused))
        self.assertEqual(self.refused, ["auth_url_invalid"])


@unittest.skipUnless(HAVE_QT, "PySide6 no instalado en gui-libs")
class HomePauseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        qt_loader.load()
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication(["t", "-platform", "offscreen"])

    def setUp(self):
        from gui import theme
        from gui.main_window import MainWindow
        self.data = new_data_paths()
        for d in self.data.all_dirs():
            d.mkdir(parents=True, exist_ok=True)
        permissions.write_default_policy(self.data.policy_file)
        self.key = f"test-{uuid.uuid4().hex[:12]}/audit-key"
        self.settings = Settings(self.data, self.key)
        self.win = MainWindow(theme.TOKENS["light"], settings=self.settings)

    def tearDown(self):
        self.win.close()
        self.win.deleteLater()
        self.app.processEvents()
        secrets_store.delete(f"audit-anchor/{self.key}/config")
        secrets_store.delete(self.key)
        shutil.rmtree(self.data.root, ignore_errors=True)

    def test_home_line_and_pause(self):
        w = self.win
        self.assertIn("borrador con aprobación", w.send_line.text())
        self.assertTrue(w.send_pause_btn.isHidden())         # modo borrador: nada que pausar
        self.settings.set_sending(mode="approve_send")
        self.settings.set_sending(mode="auto_manual")
        w.refresh_sending()
        self.assertFalse(w.send_pause_btn.isHidden())
        w.send_pause_btn.click()
        self.assertTrue(self.settings.sending()["paused"])
        self.assertIn("En pausa", w.send_line.text())
        self.assertEqual(w.send_pause_btn.text(), "Reanudar envíos automáticos")
        self.assertEqual(w.settings_page.pause_btn.text(), "Reanudar envíos automáticos")
        self.assertIn("policy_sending_changed",
                      (self.data.audit_dir / "config.jsonl").read_text(encoding="utf-8"))
        w.send_pause_btn.click()
        self.assertFalse(self.settings.sending()["paused"])

    def test_opening_settings_requests_status(self):
        got = []
        self.win.settings_page.gmail_status_requested.connect(lambda: got.append(1))
        self.win.nav.setCurrentRow(5)
        self.assertEqual(got, [1])


if __name__ == "__main__":
    unittest.main()
