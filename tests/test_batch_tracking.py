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
