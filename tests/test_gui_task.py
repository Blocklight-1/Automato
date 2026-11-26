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
                ("executed", {"ok": False, "code": "not_implemented"}, "no crea borradores"),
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
                return "pending_added", proposal()

            def wait_result(self, pid, since=0, timeout=0):
                return "executed", {"proposal_id": pid, "ok": True}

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


# ---------------------------------------------------------------- paso 4d
def send_proposal(kind=None, code=None, seconds=None, **over) -> dict:
    p = proposal(operation="gmail.send", warnings=[])
    if over.get("origin") == "manual":
        p["args"] = dict(p["args"], origin="user")
    if kind:
        p["send_decision"] = {"kind": kind, "code": code, "seconds": seconds}
    p.update(over)
    return p


class FakeSettings:
    def __init__(self, mode="draft", paused=False):
        self.s = {"mode": mode, "paused": paused}

    def sending(self):
        return dict(self.s)

    def set_sending(self, **ch):
        self.s.update(ch)
        return True


def pump(app, cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


def visible(widget) -> bool:
    return not widget.isHidden()


@unittest.skipUnless(HAVE_QT, "PySide6 no instalado en gui-libs")
class SendFormsTests(unittest.TestCase):
    PID = "ab" * 16

    @classmethod
    def setUpClass(cls):
        qt_loader.load()
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication(["t", "-platform", "offscreen"])
        from gui import theme
        from gui.manual_page import ManualPage
        from gui.task_page import TaskPage
        cls.TaskPage, cls.ManualPage = TaskPage, ManualPage
        cls.tokens = theme.TOKENS["light"]

    def setUp(self):
        self.page = self.TaskPage(lambda: ("P, m", 60), self.tokens)
        self.manual = self.ManualPage(self.tokens)
        self.approved, self.rejected, self.undone = [], [], []
        for pg in (self.page, self.manual):
            pg.approve.connect(self.approved.append)
            pg.reject.connect(self.rejected.append)
            pg.undo.connect(self.undone.append)

    def tearDown(self):
        for pg in (self.page, self.manual):
            pg.tick.stop()
            pg.deleteLater()
        self.app.processEvents()

    def unlock(self, pg=None):
        pg = pg or self.page
        pg.unlock_at = time.monotonic() - 1
        pg._on_tick()

    # --- las cuatro formas
    def test_draft_form_unchanged(self):
        self.page.on_task_done("pending_added", proposal())
        pg = self.page
        self.assertEqual(pg.title.text(), "Revisa el borrador")
        self.assertEqual(pg.approve_text, "Aprobar borrador")
        self.assertFalse(visible(pg.send_warn))
        self.assertFalse(visible(pg.held_box))
        self.assertFalse(visible(pg.undo_btn))
        self.assertTrue(visible(pg.approve_btn))

    def test_approve_form(self):
        pg = self.page
        pg.on_task_done("pending_added", send_proposal("send_needs_approval"))
        self.assertEqual(pg.title.text(), "Revisa el correo antes de enviarlo")
        self.assertIn("Se ENVIARÁ al aprobar, desde tu cuenta de Gmail. No se puede deshacer.",
                      pg.send_warn.text())
        self.assertTrue(visible(pg.send_warn))
        self.assertFalse(visible(pg.held_box))
        self.assertFalse(visible(pg.undo_btn))
        self.assertIn("Enviar este correo", pg.a_op.text())
        self.assertFalse(pg.approve_btn.isEnabled())               # bloqueo inicial
        self.assertFalse(pg.approve_btn.isDefault())
        self.assertFalse(pg.approve_btn.autoDefault())
        self.assertIn("Aprobar y enviar", pg.approve_btn.text())
        self.unlock()
        self.assertEqual(pg.approve_btn.text(), "Aprobar y enviar")
        pg.approve_btn.click()
        self.assertEqual(self.approved, [self.PID])

    def test_held_form_shows_cause(self):
        from core.result_texts import gui_text
        pg = self.page
        pg.on_task_done("pending_added", send_proposal("auto_send_held", "sending_paused"))
        self.assertTrue(visible(pg.held_box))
        self.assertIn("Este correo no se envía solo", pg.held_box.text())
        self.assertIn(gui_text("sending_paused"), pg.held_box.text())
        self.assertTrue(visible(pg.send_warn))
        self.assertIn("Aprobar y enviar", pg.approve_btn.text())
        self.assertFalse(visible(pg.undo_btn))

    def test_auto_form_has_no_approve(self):
        pg = self.page
        pg.on_task_done("pending_added", send_proposal("auto_send_scheduled", None, 27))
        self.assertEqual(pg.title.text(), "Se enviará automáticamente")
        self.assertFalse(visible(pg.approve_btn))
        self.assertFalse(pg.approve_btn.isEnabled())
        self.assertFalse(visible(pg.reject_btn))
        self.assertTrue(visible(pg.undo_btn))
        self.assertTrue(pg.undo_btn.isEnabled())
        self.assertEqual(pg.undo_btn.text(), "Deshacer (no enviar)")
        self.assertIn("Se envía en 0:27", pg.a_count.text())
        self.assertIn("Modo sin aprobación activo", pg.auto_note.text())
        self.assertTrue(visible(pg.auto_note))
        self.assertEqual(pg.awaiting, self.PID)
        self.unlock()                                  # pasar el tiempo no habilita Aprobar
        self.assertFalse(pg.approve_btn.isEnabled())
        pg._approve()
        self.assertEqual(self.approved, [])
        pg.send_deadline = time.monotonic() + 60.5
        pg._on_tick()
        self.assertIn("Se envía en 1:01", pg.a_count.text())
        pg.send_deadline = time.monotonic() - 1
        pg._on_tick()
        self.assertEqual(pg.a_count.text(), "Enviando…")
        self.assertFalse(pg.undo_btn.isEnabled())

    def test_manual_page_adapts(self):
        pg = self.manual
        pg.on_task_done("pending_added", send_proposal("send_needs_approval", origin="manual"))
        self.assertEqual(pg.title.text(), "Revisa tu correo antes de enviarlo")
        self.assertEqual(pg.a_origin.text(), "Tú")
        pg.on_task_done("pending_added", send_proposal("auto_send_scheduled", None, 5,
                                                       origin="manual"))
        self.assertEqual(pg.title.text(), "Tu correo se enviará automáticamente")
        self.assertFalse(visible(pg.approve_btn))

    # --- deshacer
    def test_undo_in_time(self):
        pg = self.page
        pg.on_task_done("pending_added", send_proposal("auto_send_scheduled", None, 27))
        pg.undo_btn.click()
        self.assertEqual(self.undone, [self.PID])
        self.assertFalse(pg.undo_btn.isEnabled())
        pg.on_undo_done(self.PID, True)
        self.assertEqual(pg.stack.currentIndex(), 3)
        self.assertEqual(pg.done_head.text(), "Envío cancelado")
        self.assertEqual(pg.done_text.text(), "No se ha enviado nada.")
        pg.on_approval_done("rejected", {"proposal_id": self.PID})   # llega después: se ignora
        self.assertEqual(pg.done_head.text(), "Envío cancelado")

    def test_undo_rejected_event_first(self):
        pg = self.page
        pg.on_task_done("pending_added", send_proposal("auto_send_scheduled", None, 27))
        pg.undo_btn.click()
        pg.on_approval_done("rejected", {"proposal_id": self.PID})
        self.assertEqual(pg.done_head.text(), "Envío cancelado")
        pg.on_undo_done(self.PID, True)
        self.assertEqual(pg.done_head.text(), "Envío cancelado")

    def test_undo_too_late_waits_for_result(self):
        pg = self.page
        pg.on_task_done("pending_added", send_proposal("auto_send_scheduled", None, 27))
        pg.undo_btn.click()
        pg.on_undo_done(self.PID, False)
        self.assertEqual(pg.stack.currentIndex(), 2)
        self.assertEqual(pg.a_count.text(), "Demasiado tarde: ya se está enviando")
        pg._on_tick()                                  # el reloj no lo pisa
        self.assertEqual(pg.a_count.text(), "Demasiado tarde: ya se está enviando")
        self.assertIsNotNone(pg.awaiting)
        pg.on_approval_done("executed", {"proposal_id": self.PID, "ok": True, "code": "sent"})
        self.assertEqual(pg.done_head.text(), "Correo enviado automáticamente")

    # --- resultados
    def test_send_results(self):
        pg = self.page
        pg.on_task_done("pending_added", send_proposal("send_needs_approval"))
        self.unlock()
        pg._approve()
        pg.on_approval_done("executed", {"proposal_id": self.PID, "ok": True, "code": "sent"})
        self.assertEqual(pg.done_head.text(), "Correo enviado")
        pg.on_task_done("pending_added", proposal())
        self.unlock()
        pg._approve()
        pg.on_approval_done("executed", {"proposal_id": self.PID, "ok": True,
                                         "code": "draft_created"})
        self.assertEqual(pg.done_head.text(), "Borrador creado")

    def test_reject_says_what_did_not_happen(self):
        pg = self.page
        pg.on_task_done("pending_added", send_proposal("send_needs_approval"))
        pg.reject_btn.click()
        self.assertEqual(pg.done_text.text(), "No se ha enviado nada.")
        pg.on_task_done("pending_added", proposal())
        pg.reject_btn.click()
        self.assertEqual(pg.done_text.text(), "No se ha creado nada.")

    def test_every_code_has_text_and_uncertain_hide_back(self):
        from core.result_texts import DRAFT_RESULTS, gui_text
        from gui.task_page import UNCERTAIN
        self.assertEqual(UNCERTAIN, {"gmail_unavailable", "gmail_send_uncertain"})
        for op, kind in (("gmail.create_draft", None), ("gmail.send", "send_needs_approval")):
            for code in DRAFT_RESULTS:
                with self.subTest(op=op, code=code):
                    p = proposal() if kind is None else send_proposal(kind)
                    self.page.on_task_done("pending_added", p)
                    self.unlock()
                    self.page._approve()
                    self.page.on_approval_done("executed", {"proposal_id": self.PID,
                                                            "ok": False, "code": code})
                    text = self.page.done_text.text()
                    self.assertEqual(text, gui_text(code))
                    self.assertNotIn("motivo", text)
                    self.assertEqual(self.page.retry_btn.isHidden(), code in UNCERTAIN)
                    if code in UNCERTAIN:
                        self.assertEqual(self.page.done_head.text(), "Resultado incierto")
        self.assertNotIn("Fase 4", " ".join(DRAFT_RESULTS.values()))

    def test_unknown_code_falls_back_with_code(self):
        pg = self.page
        pg.on_task_done("pending_added", send_proposal("send_needs_approval"))
        self.unlock()
        pg._approve()
        pg.on_approval_done("approval_refused", {"proposal_id": self.PID, "code": "expired"})
        self.assertIn("expired", pg.done_text.text())
        self.assertIn("No se ha enviado nada", pg.done_text.text())

    def test_missing_result_is_uncertain_for_send(self):
        pg = self.page
        pg.on_task_done("pending_added", send_proposal("send_needs_approval"))
        self.unlock()
        pg._approve()
        pg.on_approval_done("error", {"proposal_id": self.PID, "code": "result_unknown"})
        self.assertEqual(pg.done_head.text(), "Resultado incierto")
        self.assertTrue(pg.retry_btn.isHidden())
        self.assertIn("Enviados", pg.done_text.text())

    def test_send_decision_timeout_text(self):
        from gui.task_page import explain
        self.assertIn("no se ha enviado nada", explain("send_decision_timeout"))

    # --- relleno
    def test_filled_line(self):
        pg = self.page
        pg.on_task_done("pending_added", proposal(filled=["name", "company"]))
        self.assertTrue(visible(pg.a_filled))
        self.assertEqual(pg.a_filled.text(), "Rellenado con tus datos (nombre, empresa)")
        pg.on_task_done("pending_added", proposal(filled=["role"]))
        self.assertIn("cargo", pg.a_filled.text())
        pg.on_task_done("pending_added", proposal(filled=[]))
        self.assertFalse(visible(pg.a_filled))
        pg.on_task_done("pending_added", proposal())
        self.assertFalse(visible(pg.a_filled))

    def test_plain_text_everywhere(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QLabel
        self.page.on_task_done("pending_added", send_proposal("auto_send_held", "x"))
        for lab in self.page.findChildren(QLabel):
            self.assertEqual(lab.textFormat(), Qt.PlainText, lab.text())

    # --- pausa
    def test_pause_line_in_both_pages(self):
        fs = FakeSettings("draft")
        a = self.TaskPage(lambda: ("P", 1), self.tokens, fs)
        b = self.ManualPage(self.tokens, fs)
        try:
            for pg in (a, b):
                pg.sending_line.refresh()
                self.assertTrue(pg.sending_line.isHidden())       # modo borrador
            fs.s["mode"] = "auto_manual"
            for pg in (a, b):
                pg.sending_line.refresh()
                self.assertFalse(pg.sending_line.isHidden())
                self.assertEqual(pg.sending_line.btn.text(), "Pausar envíos automáticos")
            changed = []
            a.sending_line.changed.connect(lambda: changed.append(1))
            a.sending_line.btn.click()
            self.assertTrue(fs.s["paused"])
            self.assertEqual(changed, [1])
            self.assertIn("En pausa", a.sending_line.line.text())
            self.assertEqual(a.sending_line.btn.text(), "Reanudar envíos automáticos")
            b.sending_line.refresh()
            self.assertEqual(b.sending_line.btn.text(), "Reanudar envíos automáticos")
            fs.s["mode"] = "draft"                    # en pausa: se ve aunque sea borrador
            b.sending_line.refresh()
            self.assertFalse(b.sending_line.isHidden())
            b.sending_line.btn.click()
            self.assertFalse(fs.s["paused"])
            self.assertTrue(b.sending_line.isHidden())
        finally:
            for pg in (a, b):
                pg.tick.stop()
                pg.deleteLater()
            self.app.processEvents()


@unittest.skipUnless(HAVE_QT, "PySide6 no instalado en gui-libs")
class SendControllerTests(unittest.TestCase):
    PID = "ab" * 16

    @classmethod
    def setUpClass(cls):
        qt_loader.load()
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication(["t", "-platform", "offscreen"])
        from gui import app as gapp
        cls.gapp = gapp

    def make(self, decision, undo_ok=True):
        from core.supervisor import SupervisorError
        calls = []
        pid = self.PID

        class FakeSup:
            bridge_lost = False
            pending = {}

            def mark(self):
                return 0

            def submit_task(self, text, delivery="gmail_draft"):
                calls.append("submit_task")

            def submit_manual(self, to, subject, body, delivery="gmail_draft"):
                calls.append("submit_manual")

            def wait_any(self, types, since=0, timeout=0):
                return "pending_added", send_proposal()

            def wait_send_decision(self, p, since=0, timeout=0):
                calls.append(("decision", p, timeout))
                if decision is None:
                    raise SupervisorError("tiempo agotado")
                kind, body = decision
                return kind, dict(body, proposal_id=p)

            def wait_result(self, p, since=0, timeout=0):
                calls.append(("result", p, timeout))
                return "executed", {"proposal_id": p, "ok": True, "code": "sent"}

            def reject(self, p):
                calls.append(("reject", p))

            def cancel_auto_send(self, p):
                calls.append(("cancel", p))
                return undo_ok

            def scheduled_auto_sends(self):
                return [pid] if decision and decision[0] == "auto_send_scheduled" else []

            def approve(self, p):
                calls.append(("approve", p))

            def status(self):
                return {}

            def stop(self):
                pass

        ctl = self.gapp._make_controller()(FakeSup)
        ctl.sup = FakeSup()
        return ctl, calls

    def finish(self, ctl):
        pump(self.app, lambda: not ctl._busy.locked(), 3.0)
        ctl.deleteLater()
        self.app.processEvents()

    def test_decision_attached_for_manual_approval(self):
        ctl, calls = self.make(("send_needs_approval", {}))
        got = []
        ctl.task_done.connect(lambda k, b: got.append((k, b)))
        ctl.submit_task("x", 10)
        self.assertTrue(pump(self.app, lambda: got))
        kind, body = got[0]
        self.assertEqual(kind, "pending_added")
        self.assertEqual(body["send_decision"]["kind"], "send_needs_approval")
        self.assertIn(("decision", self.PID, 10), calls)
        self.assertEqual(ctl.in_flight(), [])
        self.finish(ctl)

    def test_scheduled_watched_in_own_thread_and_in_flight(self):
        ctl, calls = self.make(("auto_send_scheduled", {"seconds": 12}))
        tasks, done = [], []
        ctl.manual_done.connect(lambda k, b: tasks.append((k, b)))
        ctl.approval_done.connect(lambda k, b: done.append((k, b)))
        ctl.submit_manual("a@b.es", "s", "b")
        self.assertTrue(pump(self.app, lambda: done))
        self.assertEqual(tasks[0][1]["send_decision"],
                         {"kind": "auto_send_scheduled", "code": None, "seconds": 12})
        self.assertEqual(done[0][0], "executed")
        self.assertEqual(done[0][1]["proposal_id"], self.PID)
        self.assertIn(("result", self.PID, 102), calls)        # seconds + 90
        pump(self.app, lambda: ctl.in_flight() == [])
        self.assertEqual(ctl.in_flight(), [])
        self.assertEqual(ctl.scheduled(), [self.PID])
        self.finish(ctl)

    def test_decision_timeout_rejects(self):
        ctl, calls = self.make(None)
        got = []
        ctl.task_done.connect(lambda k, b: got.append((k, b)))
        ctl.submit_task("x", 10)
        self.assertTrue(pump(self.app, lambda: got))
        self.assertEqual(got[0], ("task_failed", {"code": "send_decision_timeout"}))
        self.assertIn(("reject", self.PID), calls)
        manual = []
        ctl.manual_done.connect(lambda k, b: manual.append((k, b)))
        pump(self.app, lambda: not ctl._busy.locked())
        ctl.submit_manual("a@b.es", "s", "b")
        self.assertTrue(pump(self.app, lambda: manual))
        self.assertEqual(manual[0], ("manual_rejected", {"code": "send_decision_timeout"}))
        self.assertEqual(calls.count(("reject", self.PID)), 2)
        self.finish(ctl)

    def test_undo_uses_own_thread(self):
        for ok in (True, False):
            ctl, calls = self.make(("auto_send_scheduled", {"seconds": 5}), undo_ok=ok)
            ctl._busy.acquire()                      # ocupado: Deshacer no puede esperar
            got = []
            ctl.undo_done.connect(lambda pid, o: got.append((pid, o)))
            ctl.undo_auto_send(self.PID)
            self.assertTrue(pump(self.app, lambda: got))
            self.assertEqual(got, [(self.PID, ok)])
            ctl._busy.release()
            self.finish(ctl)

    def test_approve_uses_wait_result_and_tracks_flight(self):
        ctl, calls = self.make(("send_needs_approval", {}))
        done = []
        ctl.approval_done.connect(lambda k, b: done.append((k, b)))
        ctl.approve(self.PID)
        self.assertTrue(pump(self.app, lambda: done))
        self.assertIn(("result", self.PID, 60), calls)
        self.assertEqual(ctl.in_flight(), [])
        self.finish(ctl)


@unittest.skipUnless(HAVE_QT, "PySide6 no instalado en gui-libs")
class CloseEventTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        qt_loader.load()
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication(["t", "-platform", "offscreen"])
        from gui import theme
        cls.tokens = theme.TOKENS["light"]

    def setUp(self):
        from gui.main_window import MainWindow
        self.win = MainWindow(self.tokens)
        self.sched, self.flying, self.cancelled = [], [], []

        def cancel(pid):
            self.cancelled.append(pid)
            if pid in self.sched:
                self.sched.remove(pid)
            return True
        self.win.set_close_hooks(lambda: list(self.sched), cancel, lambda: list(self.flying))
        import gui.providers_page as pp
        self.pp, self.real_ask = pp, pp.ask
        self.asked = []

    def tearDown(self):
        self.pp.ask = self.real_ask
        self.win._close_timer.stop()
        self.win._close_ok = True
        self.win.close()
        self.win.deleteLater()
        self.app.processEvents()

    def fake_ask(self, answer):
        def ask(parent, title, text, yes, **kw):
            self.asked.append((text, yes, kw.get("no")))
            return answer
        self.pp.ask = ask

    def test_nothing_pending_closes(self):
        self.win.show()
        self.assertTrue(self.win.close())

    def test_scheduled_accept_cancels_and_closes(self):
        self.sched.append("p1")
        self.fake_ask(True)
        self.win.show()
        self.assertTrue(self.win.close())
        self.assertEqual(self.cancelled, ["p1"])
        self.assertEqual(self.asked, [("Hay un envío programado. Si cierras, se cancela y no se "
                                       "envía.", "Cancelar envío y cerrar", "Seguir abierto")])

    def test_scheduled_decline_stays_open(self):
        self.sched.append("p1")
        self.fake_ask(False)
        self.win.show()
        self.assertFalse(self.win.close())
        self.assertEqual(self.cancelled, [])
        self.assertTrue(self.win.isVisible())

    def test_in_flight_waits_then_closes(self):
        self.flying.append("p1")
        self.win.show()
        self.assertFalse(self.win.close())              # no bloquea ni cierra
        self.assertEqual(self.win.statusBar().currentMessage(), "Terminando el envío…")
        self.assertTrue(self.win.isVisible())
        self.assertFalse(self.win.close())              # un segundo intento no duplica
        self.flying.clear()
        self.assertTrue(pump(self.app, lambda: not self.win.isVisible(), 3.0))

    def test_in_flight_timeout_warns_uncertain(self):
        self.flying.append("p1")
        warned = []
        self.win._notify_uncertain = lambda: warned.append(True)
        now = [100.0]
        self.win._clock = lambda: now[0]
        self.win.close_wait_seconds = 15.0
        self.win.show()
        self.assertFalse(self.win.close())
        now[0] += 14.0
        self.win._check_in_flight()
        self.assertEqual(warned, [])
        self.assertTrue(self.win.isVisible())
        now[0] += 2.0                                   # 16 s simulados
        self.win._check_in_flight()
        self.assertEqual(warned, [True])
        self.assertFalse(self.win.isVisible())

    def test_scheduled_too_late_then_waits(self):
        # cancel_auto_send devuelve False (ya salió): queda en vuelo y se espera
        self.sched.append("p1")
        self.flying.append("p1")
        self.fake_ask(True)
        self.win.show()
        self.assertFalse(self.win.close())
        self.assertEqual(self.win.statusBar().currentMessage(), "Terminando el envío…")
        self.flying.clear()
        self.assertTrue(pump(self.app, lambda: not self.win.isVisible(), 3.0))


if __name__ == "__main__":
    unittest.main()
