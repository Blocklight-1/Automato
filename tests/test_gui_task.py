"""Pruebas de "Pedir a la IA" y la aprobación (Fase 3, paso 3). Sin red ni procesos."""
from __future__ import annotations

import time
import unittest

from gui import qt_loader

try:
    qt_loader.check_install()
    HAVE_QT = True
except qt_loader.QtUnavailable:
    HAVE_QT = False

EVIL = "<a href='https://malo.example'>Pulsa aquí</a><img src=x>"


def proposal(**over) -> dict:
    p = {"proposal_id": "ab" * 16, "operation": "gmail.create_draft", "sha256": "cd" * 32,
         "expires": int(time.time()) + 300, "warnings": ["placeholders_to_fill"],
         "args": {"to": "ana@empresa.es", "subject": EVIL, "body": "Hola\n" + EVIL}}
    p.update(over)
    return p


class ExplainTests(unittest.TestCase):
    def test_codes(self):
        from gui.task_page import explain
        self.assertIn("dirección", explain("no_recipient"))
        self.assertIn("Respuestas", explain("provider:timeout"))
        self.assertIn("enlace", explain("link_not_allowed@$.args.body"))
        self.assertIn("raro_desconocido", explain("raro_desconocido"))


@unittest.skipUnless(HAVE_QT, "PySide6 no instalado en gui-libs")
class TaskPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        qt_loader.load()
        cls.app = QApplication.instance() or QApplication(["t", "-platform", "offscreen"])
        from gui import theme
        from gui.task_page import TaskPage
        cls.TaskPage = TaskPage
        cls.tokens = theme.TOKENS["light"]

    def setUp(self):
        self.page = self.TaskPage(lambda: ("Proveedor, modelo", 210), self.tokens)
        self.sent, self.approved, self.rejected = [], [], []
        self.page.submit.connect(self.sent.append)
        self.page.approve.connect(self.approved.append)
        self.page.reject.connect(self.rejected.append)

    def test_compose_requires_provider_and_text(self):
        self.assertFalse(self.page.send_btn.isEnabled())
        self.page.task.setPlainText("Escribe a ana@empresa.es")
        self.assertTrue(self.page.send_btn.isEnabled())
        self.page.send_btn.click()
        self.assertEqual(self.sent, ["Escribe a ana@empresa.es"])
        self.assertEqual(self.page.stack.currentIndex(), 1)
        no_ai = self.TaskPage(lambda: (None, 0), self.tokens)
        no_ai.task.setPlainText("Escribe a ana@empresa.es")
        self.assertFalse(no_ai.send_btn.isEnabled())

    def test_too_long_task_blocked(self):
        from gui.task_page import MAX_TASK_CHARS
        self.page.task.setPlainText("x" * (MAX_TASK_CHARS + 1))
        self.assertFalse(self.page.send_btn.isEnabled())

    def test_proposal_is_plain_text(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QLabel
        self.page.on_task_done("pending_added", proposal())
        self.assertEqual(self.page.stack.currentIndex(), 2)
        self.assertEqual(self.page.s_subject.text(), EVIL)
        self.assertEqual(self.page.s_body.toPlainText(), "Hola\n" + EVIL)
        self.assertTrue(self.page.s_body.isReadOnly())
        for lab in self.page.findChildren(QLabel):
            self.assertEqual(lab.textFormat(), Qt.PlainText, lab.text())
        self.assertIn("[TU NOMBRE]", self.page.warn.text())

    def test_approve_is_delayed_and_never_default(self):
        self.page.on_task_done("pending_added", proposal())
        btn = self.page.approve_btn
        self.assertFalse(btn.isEnabled())
        self.assertFalse(btn.isDefault())
        self.assertFalse(btn.autoDefault())
        self.page._approve()                       # demasiado pronto: no hace nada
        self.assertEqual(self.approved, [])
        self.page.unlock_at = time.monotonic() - 0.1
        self.page._on_tick()
        self.assertTrue(btn.isEnabled())
        btn.click()
        self.assertEqual(self.approved, ["ab" * 16])
        self.assertFalse(btn.isEnabled())         # no se puede aprobar dos veces

    def test_expired_proposal_cannot_be_approved(self):
        self.page.on_task_done("pending_added", proposal(expires=int(time.time()) - 1))
        self.page.unlock_at = time.monotonic() - 0.1
        self.page._approve()
        self.assertEqual(self.approved, [])
        self.assertEqual(self.page.done_head.text(), "Caducado")

    def test_reject(self):
        self.page.on_task_done("pending_added", proposal())
        self.page.reject_btn.click()
        self.assertEqual(self.rejected, ["ab" * 16])
        self.assertEqual(self.page.done_head.text(), "Rechazado")

    def test_failures_and_results(self):
        self.page.task.setPlainText("hola")
        self.page.on_task_done("task_failed", {"code": "no_recipient"})
        self.assertEqual(self.page.stack.currentIndex(), 0)
        self.assertIn("dirección", self.page.error.text())
        self.assertEqual(self.page.task.toPlainText(), "hola")      # no se pierde el texto
        self.page.on_approval_done("executed", {"ok": False, "code": "not_implemented"})
        self.assertIn("Fase 4", self.page.done_text.text())
        self.page.on_approval_done("executed", {"ok": True})
        self.assertEqual(self.page.done_head.text(), "Borrador creado")
        self.page.on_approval_done("approval_refused", {"code": "expired"})
        self.assertIn("expired", self.page.done_text.text())


@unittest.skipUnless(HAVE_QT, "PySide6 no instalado en gui-libs")
class ControllerTaskTests(unittest.TestCase):
    def test_submit_and_approve(self):
        from PySide6.QtWidgets import QApplication
        qt_loader.load()
        app = QApplication.instance() or QApplication(["t", "-platform", "offscreen"])
        from gui import app as gapp
        calls = []

        class FakeSup:
            bridge_lost = False
            pending = {}

            def mark(self):
                return 0

            def submit_task(self, text):
                calls.append(("submit", text))

            def approve(self, pid):
                calls.append(("approve", pid))

            def reject(self, pid):
                calls.append(("reject", pid))

            def wait_any(self, types, since=0, timeout=0):
                calls.append(("wait", timeout))
                if "pending_added" in types:
                    return "pending_added", proposal()
                return "executed", {"proposal_id": "ab" * 16, "ok": True}

            def status(self):
                return {}

            def stop(self):
                pass

        ctl = gapp._make_controller()(FakeSup)
        ctl.sup = FakeSup()
        got = []
        ctl.task_done.connect(lambda k, b: got.append(k))
        ctl.approval_done.connect(lambda k, b: got.append(k))
        ctl.submit_task("Escribe a ana@empresa.es", 210)
        ctl.approve("ab" * 16)
        ctl.reject("cd" * 16)
        deadline = time.monotonic() + 5
        while len(got) < 2 and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        self.assertEqual(got, ["pending_added", "executed"])
        self.assertIn(("submit", "Escribe a ana@empresa.es"), calls)
        self.assertIn(("wait", 210), calls)
        self.assertIn(("approve", "ab" * 16), calls)


if __name__ == "__main__":
    unittest.main()
