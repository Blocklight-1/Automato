"""Seguimiento de los lotes (Fase 6, paso 6c-1): Supervisor y pantalla."""
from __future__ import annotations

import secrets
import unittest

from core import batch_runner as br
from gui import qt_loader
from tests.test_batch_resume import Env, RestartTests


class OverviewTests(Env):
    approve = RestartTests.approve

    def test_overview_and_actions(self):
        sup = self.supervisor(secrets.token_bytes(32))
        prepared, runner = self.approve(sup)
        runner.name = "Clientes"
        [b] = sup.batches_overview()
        self.assertEqual((b["name"], b["state"], b["total"], b["counts"]),
                         ("Clientes", "registering", 2, {"queued": 2}))
        self.assertIsNotNone(b["next_at"])
        for r in b, :
            self.assertNotIn("args", r)                      # sin contenido de correos
        runner.on_registered({"ok": True})
        sup.pause_batch(prepared["batch_id"])
        self.assertEqual(sup.batches_overview()[0]["state"], "paused")
        sup.resume_batch(prepared["batch_id"])
        sup.forget_batch(prepared["batch_id"])                # en marcha: no se quita
        self.assertEqual(len(sup.batches_overview()), 1)
        sup.cancel_batch(prepared["batch_id"])
        self.assertEqual(sup.batches_overview()[0]["state"], "cancelled")
        sup.forget_batch(prepared["batch_id"])
        self.assertEqual(sup.batches_overview(), [])
        with self.assertRaises(Exception):
            sup.pause_batch("f" * 32)


def batch(state="running", **counts):
    return {"batch_id": "a" * 32, "name": "Clientes", "state": state, "pause_reason": "",
            "counts": counts or {"sent": 3, "queued": 2}, "total": 5,
            "operation": "gmail.send", "next_at": 1_900_000_000}


class TrackingPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        qt_loader.load()
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication(["t", "-platform", "offscreen"])

    def setUp(self):
        from gui.batch_tracking import TrackingPanel
        self.asked, self.answer, self.done = [], True, []
        self.data = []
        self.p = TrackingPanel(ask=lambda t, y: self.asked.append(t) or self.answer)
        self.p.overview = lambda: self.data
        self.p.action = lambda a, bid: self.done.append((a, bid))

    def tearDown(self):
        self.p.deleteLater()
        self.app.processEvents()

    def select(self):
        self.p.list.setCurrentRow(0)

    def test_hidden_without_batches(self):
        self.p.refresh()
        self.assertTrue(self.p.isHidden())

    def test_texts(self):
        from gui.batch_tracking import describe
        self.assertTrue(describe(batch()).startswith(
            "Clientes: En marcha\n3 de 5 enviados, 2 pendientes. Próximo: "))
        b = batch("paused", sent=1, failed=3, uncertain=1)
        b["pause_reason"] = "too_many_failures"
        text = describe(b)
        self.assertIn("En pausa: han fallado varios envíos seguidos", text)
        self.assertIn("3 fallidos, 1 dudoso", text)
        d = {**batch("done", sent=5), "operation": "gmail.create_draft", "next_at": None}
        self.assertEqual(describe(d), "Clientes: Terminado\n5 de 5 borradores creados")

    def test_buttons_follow_state_and_actions(self):
        for state, visible in (("running", "pause_btn"), ("paused", "resume_btn"),
                               ("needs_approval", "reapprove_btn"), ("done", "forget_btn")):
            with self.subTest(state=state):
                self.data = [batch(state)]
                self.p.refresh()
                self.select()
                self.assertFalse(getattr(self.p, visible).isHidden())
                for other in ("pause_btn", "resume_btn", "reapprove_btn", "forget_btn"):
                    if other != visible:
                        self.assertTrue(getattr(self.p, other).isHidden())
                self.assertEqual(self.p.cancel_btn.isHidden(), state == "done")
        self.data = [batch("running")]
        self.p.refresh()
        self.select()
        self.p.pause_btn.click()
        self.assertEqual(self.done[-1], ("pause", "a" * 32))
        self.answer = False
        self.p.cancel_btn.click()
        self.assertEqual(self.done[-1][0], "pause")              # no se canceló
        self.answer = True
        self.p.cancel_btn.click()
        self.assertEqual(self.done[-1][0], "cancel")
        self.assertIn("no se pueden recuperar", self.asked[-1])

    def test_uncertain_warning_and_selection_kept(self):
        self.data = [batch(uncertain=1, sent=4)]
        self.p.refresh()
        self.assertFalse(self.p.uncertain.isHidden())
        self.select()
        self.p.refresh()
        self.assertEqual(self.p.selected_id(), "a" * 32)

    def test_action_error_shown(self):
        def boom(a, bid):
            raise RuntimeError("lote desconocido")
        self.p.action = boom
        self.data = [batch("running")]
        self.p.refresh()
        self.select()
        self.p.pause_btn.click()
        self.assertEqual(self.p.error.text(), "lote desconocido")

    def test_pause_reasons_cover_runner_codes(self):
        for code in br.PAUSE_CODES | {"user", "google_limit", "too_many_failures", "closing"}:
            self.assertIn(code, br.PAUSE_REASONS)


if __name__ == "__main__":
    unittest.main()


class BatchSettingsPageTests(unittest.TestCase):
    """Paso 6c-2: los ajustes de lotes en Ajustes (E1-E6 y F1)."""

    @classmethod
    def setUpClass(cls):
        qt_loader.load()
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication(["t", "-platform", "offscreen"])

    def setUp(self):
        import uuid
        from core import permissions
        from gui import theme
        from gui.settings import Settings
        from gui.settings_page import SettingsPage
        from tests.support import new_data_paths
        self.data = new_data_paths()
        for d in self.data.all_dirs():
            d.mkdir(parents=True, exist_ok=True)
        permissions.write_default_policy(self.data.policy_file)
        self.key = f"test-{uuid.uuid4().hex[:12]}/audit-key"
        self.settings = Settings(self.data, self.key)
        # Nombre de la clave de lotes propio de la prueba: nunca la real.
        self.settings.BATCH_KEY_NAME = f"test-{uuid.uuid4().hex[:12]}/batch-key"
        self.page = SettingsPage(self.settings, theme.TOKENS["light"], open_url=lambda u: None)
        self.answer = True
        self.page._ask = lambda *a, **k: self.answer

    def tearDown(self):
        import shutil
        from core import secrets_store
        self.page.close()
        self.page.deleteLater()
        self.app.processEvents()
        secrets_store.delete(self.settings.BATCH_KEY_NAME)
        secrets_store.delete(f"audit-anchor/{self.key}/config")
        secrets_store.delete(self.key)
        shutil.rmtree(self.data.root, ignore_errors=True)

    def audit(self):
        return (self.data.audit_dir / "config.jsonl").read_text(encoding="utf-8")

    def test_defaults_shown(self):
        p = self.page
        self.assertFalse(p.b_draft.isChecked())
        self.assertFalse(p.b_resume.isChecked())
        self.assertEqual((p.b_fail.value(), p.b_margin.value(), p.b_keep.value(), p.b_ai.value()),
                         (3, 30, 0, 200))
        self.assertEqual(p.b_limit.currentData(), "wait")
        self.assertEqual(p.b_keep.specialValueText(), "No guardar (se borra al terminar)")
        from core.supervisor import Supervisor
        from gui.settings import Settings
        self.assertEqual(Settings.BATCH_KEY_NAME, Supervisor.BATCH_KEY_NAME)

    def test_changes_saved_and_audited(self):
        p = self.page
        p.b_draft.click()
        p.b_fail.setValue(5)
        p.b_margin.setValue(0)
        p.b_keep.setValue(7)
        p.b_ai.setValue(50)
        p.b_limit.setCurrentIndex(p.b_limit.findData("skip"))
        b = self.settings.batches()
        self.assertEqual((b["send_in_draft_mode"], b["pause_after_failures"],
                          b["start_margin_seconds"], b["keep_days"], b["ai_max_rows"],
                          b["over_limit"]), (True, 5, 0, 7, 50, "skip"))
        self.assertIn("policy_batches_changed", self.audit())

    def test_resume_needs_confirmation_and_off_deletes_key(self):
        from core import secrets_store
        p = self.page
        self.answer = False
        p.b_resume.click()
        self.assertFalse(self.settings.batches()["resume_without_approval"])
        self.assertFalse(p.b_resume.isChecked())
        self.answer = True
        p.b_resume.click()
        self.assertTrue(self.settings.batches()["resume_without_approval"])
        secrets_store.put(self.settings.BATCH_KEY_NAME, b"k" * 32)   # como al arrancar
        restarts = []
        p.links_changed.connect(restarts.append)
        p.b_resume.click()                                           # apagar y reiniciar
        self.assertFalse(self.settings.batches()["resume_without_approval"])
        self.assertIsNone(secrets_store.get(self.settings.BATCH_KEY_NAME))
        self.assertEqual(restarts, ["batch_key"])
        self.answer = True
        p.b_resume.click()                                           # encender otra vez
        self.answer = False
        p.b_resume.click()                                           # apagar, "Más tarde"
        self.assertEqual(restarts, ["batch_key"])

    def test_review_options(self):
        p = self.page
        self.assertFalse(p.b_links.isChecked())
        self.assertFalse(p.b_draftlimit.isChecked())
        p.b_links.click()
        p.b_draftlimit.click()
        b = self.settings.batches()
        self.assertEqual((b["allow_cell_links"], b["drafts_use_daily_limit"]), (True, True))
