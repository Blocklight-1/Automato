"""Fase 4, paso 5: adjuntos en la interfaz (Ajustes, pantallas de correo y revisión).

Qt sin pantalla y Supervisor simulado: no se lee ningún archivo real ni se toca
la política, la auditoría o Credential Manager reales (datos temporales).
"""
from __future__ import annotations

import shutil
import time
import unittest
import uuid

from core import attachments as att
from core import permissions, secrets_store
from gui import qt_loader
from gui.settings import Settings
from tests.support import new_data_paths
from tests.test_gui_task import FakeSettings, pump, send_proposal

try:
    qt_loader.check_install()
    HAVE_QT = True
except qt_loader.QtUnavailable:
    HAVE_QT = False

SHA_A = "a1" * 32
SHA_B = "b2" * 32
EVIL_NAME = "<b>x</b>.pdf"


def meta(name="informe.pdf", size=1500, type_="pdf", sha=SHA_A) -> dict:
    return {"name": name, "size": size, "type": type_, "sha256": sha}


class AttSettings(FakeSettings):
    def __init__(self, enabled=True, via="gmail_draft"):
        super().__init__()
        self.a = {"enabled": enabled, "allow_zip": False, "allow_auto_send": False}
        self.via = via

    def attachments(self):
        return dict(self.a)

    def delivery(self):
        return self.via


@unittest.skipUnless(HAVE_QT, "PySide6 no instalado en gui-libs")
class SettingsAttachmentsTests(unittest.TestCase):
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
        self.page = SettingsPage(self.settings, theme.TOKENS["light"])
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

    def test_defaults_off_and_dependencies(self):
        p = self.page
        self.assertFalse(p.attachments.isChecked())
        self.assertFalse(p.att_zip.isChecked())
        self.assertFalse(p.att_auto.isChecked())
        self.assertTrue(p.attachments.isEnabled())
        self.assertFalse(p.att_zip.isEnabled())
        self.assertFalse(p.att_auto.isEnabled())
        self.assertIn("25 MB", p.att_types.text())
        self.assertIn("PDF", p.att_types.text())
        self.assertNotIn("ZIP", p.att_types.text())

    def test_enable_saves_audits_and_unlocks(self):
        p = self.page
        p.attachments.click()
        self.assertTrue(self.settings.attachments()["enabled"])
        self.assertTrue(p.att_zip.isEnabled() and p.att_auto.isEnabled())
        self.assertIn("Guardado. Se aplica en el siguiente correo.", p.notice.text())
        p.att_zip.click()
        p.att_auto.click()
        a = self.settings.attachments()
        self.assertEqual((a["allow_zip"], a["allow_auto_send"]), (True, True))
        self.assertIn("ZIP", p.att_types.text())
        text = self.audit_text()
        self.assertEqual(text.count("policy_attachments_changed"), 3)
        self.assertIn("allow_zip", text)
        for personal in ("@", "\\Users"):
            self.assertNotIn(personal, text)

    def test_disable_locks_dependents_and_no_change_not_audited(self):
        p = self.page
        p.attachments.click()
        p.att_zip.click()
        p.attachments.click()
        self.assertFalse(self.settings.attachments()["enabled"])
        self.assertFalse(p.att_zip.isEnabled())
        self.assertFalse(self.settings.set_attachments(enabled=False))
        self.assertEqual(self.audit_text().count("policy_attachments_changed"), 3)


@unittest.skipUnless(HAVE_QT, "PySide6 no instalado en gui-libs")
class AttachmentsPageTests(unittest.TestCase):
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
        self.pages = []
        self.staged, self.discarded = [], []

    def tearDown(self):
        for pg in self.pages:
            pg.tick.stop()
            pg.close()
            pg.deleteLater()
        self.app.processEvents()

    def make(self, kind="manual", **kw):
        st = AttSettings(**kw)
        if kind == "manual":
            pg = self.ManualPage(self.tokens, st)
        else:
            pg = self.TaskPage(lambda: ("Proveedor, modelo", 210), self.tokens, st)
        pg.attach_stage.connect(self.staged.append)
        pg.attach_discard.connect(self.discarded.append)
        pg.show()
        self.pages.append(pg)
        return pg, st

    # ------------------------------------------------------------ visibilidad
    def test_visibility_follows_settings_and_via(self):
        for kind in ("manual", "task"):
            pg, st = self.make(kind, enabled=False)
            self.assertTrue(pg.att_box.isHidden())
            st.a["enabled"] = True
            pg.refresh_info()
            self.assertFalse(pg.att_box.isHidden())
            self.assertTrue(pg.att_box.add_btn.isEnabled())
            st.via = "gmail_web"
            pg.refresh_info()
            self.assertFalse(pg.att_box.add_btn.isEnabled())
            self.assertIn("Borrador en Gmail", pg.att_box.hint.text())
            st.via = "gmail_draft"
            pg.refresh_info()
            self.assertTrue(pg.att_box.add_btn.isEnabled())
        no_settings = self.ManualPage(self.tokens, None)
        self.pages.append(no_settings)
        self.assertTrue(no_settings.att_box.isHidden())

    def test_ai_note_only_on_task_page(self):
        pg, _ = self.make("task")
        self.assertIn("La IA no ve tus adjuntos", pg.att_box.hint.text())
        mp, _ = self.make("manual")
        self.assertNotIn("La IA", mp.att_box.hint.text())

    # ------------------------------------------------------------ elegir y quitar
    def test_choose_stage_duplicate_and_remove(self):
        pg, _ = self.make()
        box = pg.att_box
        box._pick = lambda: ["C:/x/informe.pdf", "C:/x/otro.png"]
        box.add_btn.click()
        self.assertEqual(self.staged, ["C:/x/informe.pdf", "C:/x/otro.png"])
        self.assertTrue(box.busy())
        pg.on_attachment_staged("manual", "C:/x/informe.pdf", meta())
        pg.on_attachment_staged("manual", "C:/x/otro.png",
                                meta("otro.png", 2 * 1024 * 1024, "png", SHA_B))
        self.assertFalse(box.busy())
        self.assertEqual([a["name"] for a in pg.attachments()], ["informe.pdf", "otro.png"])
        self.assertIn("2,0 MB de 25 MB", box.total.text().replace("2,0", "2,0"))
        # mismo archivo (misma huella): no se duplica y NO se descarta la copia
        box._pick = lambda: ["C:/y/copia.pdf"]
        box.add_btn.click()
        pg.on_attachment_staged("manual", "C:/y/copia.pdf", meta("copia.pdf"))
        self.assertEqual(len(pg.attachments()), 2)
        self.assertEqual(self.discarded, [])
        self.assertIn("ya está adjunto", box.error.text())
        # quitar
        rows = [b for b in box.findChildren(type(box.add_btn)) if b.text() == "Quitar"]
        self.assertEqual(len(rows), 2)
        rows[0].click()
        self.assertEqual(self.discarded, [SHA_A])
        self.assertEqual([a["sha256"] for a in pg.attachments()], [SHA_B])

    def test_other_page_tag_ignored(self):
        pg, _ = self.make("manual")
        pg.on_attachment_staged("task", "C:/x/a.pdf", meta())
        pg.on_attachment_failed("task", "C:/x/a.pdf", "empty_file")
        self.assertEqual(pg.attachments(), [])
        self.assertFalse(pg.att_box.error.isVisible())

    def test_file_count_limit(self):
        pg, _ = self.make()
        box = pg.att_box
        for i in range(att.MAX_FILES):
            box.items.append(meta(f"f{i}.pdf", 10, "pdf", f"{i:02x}" * 32))
        box._pick = lambda: ["C:/x/mas.pdf"]
        box.add_btn.click()
        self.assertEqual(self.staged, [])
        self.assertIn("el máximo", box.error.text())
        # carrera: llegan más de los permitidos -> se descarta la copia
        pg.on_attachment_staged("manual", "C:/x/z.pdf", meta("z.pdf", 10, "pdf", SHA_B))
        self.assertEqual(self.discarded, [SHA_B])
        self.assertEqual(len(pg.attachments()), att.MAX_FILES)

    def test_total_size_limit(self):
        pg, _ = self.make()
        box = pg.att_box
        pg.on_attachment_staged("manual", "a", meta(size=20 * 1024 * 1024))
        pg.on_attachment_staged("manual", "b", meta("b.pdf", 6 * 1024 * 1024, "pdf", SHA_B))
        self.assertEqual(len(pg.attachments()), 1)
        self.assertEqual(self.discarded, [SHA_B])
        self.assertIn("25 MB", box.error.text())

    def test_every_error_code_has_clear_text(self):
        from gui.attachments_box import ATTACHMENT_ERRORS, FALLBACK, attachment_error
        from gui.task_page import explain
        codes = ["type_not_allowed", "content_mismatch", "macros_not_allowed",
                 "archive_encrypted", "archive_blocked_content", "archive_nested",
                 "archive_too_complex", "file_too_large", "empty_file", "unreadable",
                 "bad_name", "attachments_disabled", "attachments_need_gmail",
                 "attachments_not_allowed_for_ai", "attachments_too_large",
                 "duplicate_attachment", "not_normalized", "too_many_items"]
        for code in codes:
            self.assertIn(code, ATTACHMENT_ERRORS)
            for text in (attachment_error(code), explain(code)):
                self.assertNotIn("motivo", text)
                self.assertNotIn(code, text)
                self.assertTrue(text.endswith("."))
        self.assertEqual(attachment_error("raro"), FALLBACK)
        pg, _ = self.make()
        pg.att_box._inflight.add("C:/x/a.exe")
        pg.on_attachment_failed("manual", "C:/x/a.exe", "type_not_allowed")
        self.assertIn("a.exe: Ese tipo de archivo no se admite", pg.att_box.error.text())
        self.assertFalse(pg.att_box.busy())

    def test_new_email_clears_and_discards_but_retry_keeps(self):
        pg, _ = self.make()
        pg.att_box.items.append(meta())
        pg.show_compose(keep_text=True)
        self.assertEqual(len(pg.attachments()), 1)
        self.assertEqual(self.discarded, [])
        pg.show_compose(keep_text=False)
        self.assertEqual(pg.attachments(), [])
        self.assertEqual(self.discarded, [SHA_A])

    def test_disabling_in_settings_clears_list(self):
        pg, st = self.make()
        pg.att_box.items.append(meta())
        st.a["enabled"] = False
        pg.refresh_info()
        self.assertEqual(pg.attachments(), [])
        self.assertEqual(self.discarded, [SHA_A])

    def test_send_waits_for_staging(self):
        pg, _ = self.make()
        sent = []
        pg.manual_submit.connect(lambda *a: sent.append(a))
        pg.m_to.setText("ana@empresa.es")
        pg.m_subject.setText("Hola")
        pg.m_body.setPlainText("Texto")
        pg.att_box._inflight.add("C:/x/a.pdf")
        pg.send_btn.click()
        self.assertEqual(sent, [])
        self.assertIn("Espera", pg.error.text())
        pg.att_box._inflight.clear()
        pg.send_btn.click()
        self.assertEqual(len(sent), 1)

    # ------------------------------------------------------------ revisión
    def test_review_lists_attachments_as_plain_text(self):
        pg, _ = self.make("task")
        p = send_proposal()
        p["operation"] = "gmail.create_draft"
        p["args"] = dict(p["args"], attachments=[meta(EVIL_NAME, 1500, "pdf"),
                                                 meta("b.png", 3 * 1024 * 1024, "png", SHA_B)])
        pg.on_task_done("pending_added", p)
        self.assertEqual(pg.stack.currentIndex(), 2)
        self.assertFalse(pg.a_att.isHidden())
        text = pg.a_att.text()
        self.assertIn(EVIL_NAME, text)
        self.assertIn("1 KB · PDF · huella " + SHA_A[:12], text)
        self.assertIn("3,0 MB · PNG", text)
        from PySide6.QtCore import Qt
        self.assertEqual(pg.a_att.textFormat(), Qt.PlainText)
        self.assertIn("2 adjuntos", pg.a_op.text())

    def test_review_without_attachments_hides_list(self):
        pg, _ = self.make("task")
        p = send_proposal()
        pg.on_task_done("pending_added", p)
        self.assertTrue(pg.a_att.isHidden())
        self.assertTrue(pg.a_att_head.isHidden())
        self.assertNotIn("adjunto", pg.a_op.text())

    def test_describe_all_forms_mention_attachments(self):
        from gui.task_page import describe
        base = send_proposal()
        one = dict(base["args"], attachments=[meta()])
        send = dict(base, args=one)
        self.assertIn("con 1 adjunto", describe(send))
        self.assertIn("Lleva 1 adjunto", describe(send, auto=True))
        draft = dict(base, operation="gmail.create_draft", args=one)
        self.assertIn("con 1 adjunto", describe(draft))

    def test_review_forms_show_attachments(self):
        pg, _ = self.make("manual")
        for kind, code, secs in (("send_needs_approval", None, None),
                                 ("auto_send_scheduled", None, 30),
                                 ("auto_send_held", "auto_with_attachments", None)):
            p = send_proposal(kind, code, secs, origin="manual")
            p["args"] = dict(p["args"], attachments=[meta()])
            pg.on_task_done("pending_added", p)
            self.assertIn(EVIL_NAME[:0] + "informe.pdf", pg.a_att.text())
            self.assertIn("adjunto", pg.a_op.text())
        self.assertIn("adjuntos", pg.held_box.text())

    # ------------------------------------------------------------ resultados
    def test_result_codes_text_and_no_misleading_retry(self):
        for code in ("attachment_missing", "attachment_mismatch", "message_too_large"):
            pg, _ = self.make("manual")
            p = send_proposal(origin="manual")
            p["operation"] = "gmail.create_draft"
            p["args"] = dict(p["args"], attachments=[meta()])
            pg.on_task_done("pending_added", p)
            pg.att_box.items.append(meta())
            pg.unlock_at = 0
            pg._approve()
            pg.on_approval_done("executed", {"proposal_id": p["proposal_id"], "ok": False,
                                             "code": code})
            self.assertEqual(pg.stack.currentIndex(), 3)
            self.assertNotIn("motivo", pg.done_text.text())
            self.assertIn("no se ha creado ni", pg.done_text.text().replace("\n", " "))
            self.assertFalse(pg.retry_btn.isHidden())
            pg.retry_btn.click()
            if code == "message_too_large":
                self.assertEqual(len(pg.attachments()), 1)      # puede quitar alguno
            else:
                self.assertEqual(pg.attachments(), [])          # la copia ya no vale
                self.assertIn(SHA_A, self.discarded)


@unittest.skipUnless(HAVE_QT, "PySide6 no instalado en gui-libs")
class AttachmentsControllerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        qt_loader.load()
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication(["t", "-platform", "offscreen"])
        from gui import app as gapp
        cls.gapp = gapp

    def make(self):
        calls = []

        class FakeSup:
            bridge_lost = False
            pending = {}

            def mark(self):
                return 0

            def stage_attachment(self, path):
                calls.append(("stage", str(path)))
                if str(path).endswith("exe"):
                    raise att.AttachmentError("type_not_allowed")
                if str(path).endswith("boom"):
                    raise RuntimeError("C:/secreto/ruta")
                return meta()

            def discard_attachment(self, sha):
                calls.append(("discard", sha))

            def submit_task(self, text, delivery="gmail_draft", attachments=None):
                calls.append(("task", attachments))

            def submit_manual(self, to, subject, body, delivery="gmail_draft",
                              attachments=None):
                calls.append(("manual", attachments))

            def wait_any(self, types, since=0, timeout=0):
                return "pending_added", send_proposal()

            def wait_send_decision(self, p, since=0, timeout=0):
                return "send_needs_approval", {"proposal_id": p}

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

    def test_stage_results_by_signal_and_discard(self):
        ctl, calls = self.make()
        ok, bad = [], []
        ctl.attachment_staged.connect(lambda t, p, m: ok.append((t, p, m)))
        ctl.attachment_failed.connect(lambda t, p, c: bad.append((t, p, c)))
        ctl.stage_attachment("C:/x/informe.pdf", "manual")
        ctl.stage_attachment("C:/x/malo.exe", "task")
        ctl.stage_attachment("C:/x/rara.boom", "task")
        self.assertTrue(pump(self.app, lambda: len(ok) + len(bad) == 3))
        self.assertEqual(ok[0][0], "manual")
        self.assertEqual(ok[0][2]["sha256"], SHA_A)
        self.assertIn(("task", "C:/x/malo.exe", "type_not_allowed"), bad)
        self.assertIn(("task", "C:/x/rara.boom", "attachment_failed"), bad)
        ctl.discard_attachment(SHA_A)
        self.assertTrue(pump(self.app, lambda: ("discard", SHA_A) in calls))
        self.finish(ctl)

    def test_metadata_reaches_submit_task_and_manual(self):
        ctl, calls = self.make()
        got = []
        ctl.task_done.connect(lambda k, b: got.append(k))
        ctl.manual_done.connect(lambda k, b: got.append(k))
        ctl.submit_task("x", 10, "gmail_draft", [meta()])
        self.assertTrue(pump(self.app, lambda: len(got) == 1))
        ctl.submit_manual("ana@empresa.es", "s", "b", "gmail_draft", [meta()])
        self.assertTrue(pump(self.app, lambda: len(got) == 2))
        self.assertIn(("task", [meta()]), calls)
        self.assertIn(("manual", [meta()]), calls)
        self.finish(ctl)

    def test_without_attachments_nothing_extra_is_sent(self):
        ctl, calls = self.make()
        got = []
        ctl.task_done.connect(lambda k, b: got.append(k))
        ctl.submit_task("x", 10, "gmail_draft", [])
        self.assertTrue(pump(self.app, lambda: got))
        self.assertIn(("task", None), calls)
        self.finish(ctl)

    def test_unavailable_supervisor(self):
        ctl, _ = self.make()
        ctl.sup = None
        bad = []
        ctl.attachment_failed.connect(lambda t, p, c: bad.append(c))
        ctl.stage_attachment("C:/x/a.pdf", "manual")
        self.assertTrue(pump(self.app, lambda: bad))
        self.assertEqual(bad, ["attachment_unavailable"])
        self.finish(ctl)


if __name__ == "__main__":
    unittest.main()
