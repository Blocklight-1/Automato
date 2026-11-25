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


@unittest.skipUnless(HAVE_QT, "PySide6 no instalado en gui-libs")
class ExplainTests(unittest.TestCase):
    def test_codes(self):
        qt_loader.load()
        from gui.task_page import explain
        self.assertIn("dirección", explain("no_recipient"))
        self.assertIn("Respuestas", explain("provider:timeout"))
        self.assertIn("enlace", explain("link_not_allowed@$.args.body"))
        self.assertIn("raro_desconocido", explain("raro_desconocido"))


@unittest.skipUnless(HAVE_QT, "PySide6 no instalado en gui-libs")
class TaskPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        qt_loader.load()
        from PySide6.QtWidgets import QApplication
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

    def tearDown(self):
        # Sin padre y con su reloj en marcha: si no se cierra aquí, Qt la
        # destruye al salir de Python en mal orden y el proceso cae.
        self.page.tick.stop()
        self.page.deleteLater()
        self.app.processEvents()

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
        no_ai.tick.stop()
        no_ai.deleteLater()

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
        pid = "ab" * 16
        # Solo responde a la aprobación que esta pantalla envió.
        self.page.on_approval_done("executed", {"proposal_id": pid, "ok": True})
        self.assertNotEqual(self.page.stack.currentIndex(), 3)
        for kind, body, check in (
                ("executed", {"ok": False, "code": "not_implemented"}, "Fase 4"),
                ("executed", {"ok": True}, "Gmail"),
                ("approval_refused", {"code": "expired"}, "expired")):
            self.page.awaiting = pid
            self.page.on_approval_done(kind, dict(body, proposal_id=pid))
            self.assertIn(check, self.page.done_text.text())
            self.assertIsNone(self.page.awaiting)


@unittest.skipUnless(HAVE_QT, "PySide6 no instalado en gui-libs")
class ControllerTaskTests(unittest.TestCase):
    def test_submit_and_approve(self):
        qt_loader.load()
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication(["t", "-platform", "offscreen"])
        from gui import app as gapp
        calls = []

        class FakeSup:
            bridge_lost = False
            pending = {}

            def mark(self):
                return 0

            def submit_task(self, text, delivery="gmail_draft"):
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
        ctl.deleteLater()
        app.processEvents()


@unittest.skipUnless(HAVE_QT, "PySide6 no instalado en gui-libs")
class ManualPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        qt_loader.load()
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication(["t", "-platform", "offscreen"])
        from gui import theme
        from gui.manual_page import ManualPage
        cls.ManualPage, cls.tokens = ManualPage, theme.TOKENS["light"]

    def setUp(self):
        self.page = self.ManualPage(self.tokens)
        self.sent, self.approved = [], []
        self.page.manual_submit.connect(lambda *a: self.sent.append(a))
        self.page.approve.connect(self.approved.append)

    def tearDown(self):
        # Pantalla sin padre y con reloj propio: cerrarla aquí, no al salir de Python.
        self.page.tick.stop()
        self.page.deleteLater()
        self.app.processEvents()

    def test_needs_all_fields_and_works_without_ai(self):
        self.assertFalse(self.page.send_btn.isEnabled())
        self.page.m_to.setText("ana@empresa.es")
        self.page.m_subject.setText("Hola")
        self.assertFalse(self.page.send_btn.isEnabled())
        self.page.m_body.setPlainText("Texto")
        self.assertTrue(self.page.send_btn.isEnabled())      # sin proveedor de IA
        self.page.send_btn.click()
        self.assertEqual(self.sent, [("ana@empresa.es", "Hola", "Texto")])

    def test_review_and_rejection_messages(self):
        self.page.m_to.setText("x")
        self.page.on_task_done("manual_rejected", {"code": "bad_email", "path": "$.args.to"})
        self.assertIn("dirección", self.page.error.text())
        self.assertEqual(self.page.m_to.text(), "x")           # no se pierde lo escrito
        self.page.on_task_done("manual_rejected", {"code": "code_detected:html"})
        self.assertIn("código", self.page.error.text())
        self.page.on_task_done("pending_added", proposal(origin="manual"))
        self.assertEqual(self.page.stack.currentIndex(), 2)
        self.assertEqual(self.page.title.text(), "Revisa tu correo")
        self.page.unlock_at = time.monotonic() - 0.1
        self.page._on_tick()
        self.page.approve_btn.click()
        self.assertEqual(self.approved, ["ab" * 16])

    def test_ignores_ai_proposals(self):
        self.page.on_task_done("pending_added", proposal())
        self.assertEqual(self.page.stack.currentIndex(), 0)



@unittest.skipUnless(HAVE_QT, "PySide6 no instalado en gui-libs")
class DeliveryPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        qt_loader.load()
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication(["t", "-platform", "offscreen"])
        from gui import theme
        from gui.task_page import TaskPage
        cls.page = TaskPage(lambda: ("P, m", 60), theme.TOKENS["light"])

    @classmethod
    def tearDownClass(cls):
        cls.page.tick.stop()
        cls.page.deleteLater()
        cls.app.processEvents()

    def open_proposal(self, **over):
        p = proposal(operation="mail.open_compose", warnings=[])
        p["args"] = dict(p["args"], via="gmail_web")
        p.update(over)
        return p

    def test_describes_where_it_opens_and_marks_undocumented(self):
        self.page.on_task_done("pending_added", self.open_proposal())
        self.assertIn("Gmail en el navegador", self.page.a_op.text())
        self.assertIn("no está documentado", self.page.a_op.text())

    def test_too_long_blocks_approval(self):
        approved = []
        self.page.approve.connect(approved.append)
        p = proposal(warnings=["too_long_for_link"])
        self.page.on_task_done("pending_added", p)
        self.page.unlock_at = time.monotonic() - 1
        self.page._on_tick()
        self.assertFalse(self.page.approve_btn.isEnabled())
        self.assertEqual(self.page.approve_btn.text(), "No se puede aprobar")
        self.page._approve()
        self.assertEqual(approved, [])
        self.assertIn("demasiado largo", self.page.warn.text())

    def test_opened_result(self):
        self.page.on_task_done("pending_added", self.open_proposal())
        self.page.unlock_at = time.monotonic() - 1
        self.page._on_tick()
        self.page._approve()
        self.page.on_approval_done("executed", {"proposal_id": "ab" * 16, "ok": True,
                                                "code": "opened"})
        self.assertEqual(self.page.done_head.text(), "Abierto en Gmail en el navegador")


if __name__ == "__main__":
    unittest.main()
