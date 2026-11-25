"""Abrir el correo preparado (Fase 3, paso 5): enlaces, validación, conector y
sistema completo. Ninguna prueba abre de verdad el navegador."""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from connectors.compose.backend import ComposeBackend, CompositeBackend
from connectors.gmail.backend import GmailBackend
from core import compose_links as cl
from core import permissions
from core import validation as v
from tests.support import LiveSystemTest, script, valid_args

POLICY = permissions.parse_policy(permissions.DEFAULTS_FILE.read_bytes())
ARGS = {"to": "ana@empresa.es", "subject": "Hola & adiós?", "body": "Línea 1\nLínea 2 #3 x=1&y=2"}


class LinkTests(unittest.TestCase):
    def test_gmail_web_roundtrip_and_no_parameter_injection(self):
        evil = dict(ARGS, subject="x&to=malo@evil.example&su=y", body="a&bcc=malo@evil.example")
        url = cl.build("gmail_web", **evil)
        self.assertTrue(url.startswith("https://mail.google.com/mail/?view=cm&fs=1&to="))
        q = parse_qs(urlsplit(url).query)
        self.assertEqual(q["to"], ["ana@empresa.es"])
        self.assertEqual(q["su"], [evil["subject"]])
        self.assertEqual(q["body"], [evil["body"]])
        self.assertNotIn("bcc", q)

    def test_outlook_and_mailto(self):
        q = parse_qs(urlsplit(cl.build("outlook_web", **ARGS)).query)
        self.assertEqual((q["to"], q["subject"], q["body"]),
                         (["ana@empresa.es"], [ARGS["subject"]], [ARGS["body"]]))
        m = cl.build("mailto", **ARGS)
        self.assertTrue(m.startswith("mailto:ana@empresa.es?subject="))
        self.assertIn("%0D%0A", m)                     # RFC 6068: CRLF
        self.assertNotIn("\n", m)

    def test_unknown_via_and_length(self):
        with self.assertRaises(ValueError):
            cl.build("javascript", **ARGS)
        self.assertTrue(cl.fits("gmail_web", **ARGS))
        self.assertFalse(cl.fits("gmail_web", ARGS["to"], "x", "á" * 800))


class ValidationTests(unittest.TestCase):
    def check(self, **over):
        return permissions.validate_proposal("mail.open_compose",
                                             {**ARGS, "via": "gmail_web", **over}, POLICY)

    def test_valid(self):
        canonical, _ = self.check()
        self.assertEqual(canonical["args"]["via"], "gmail_web")

    def test_rejections(self):
        for over, code in (({"via": "javascript"}, "bad_via"),
                           ({"body": "á" * 800}, "too_long_for_link"),
                           ({"body": "Mira https://ejemplo.com"}, "link_not_allowed"),
                           ({"to": "no-es-correo"}, "bad_email")):
            with self.subTest(code=code), self.assertRaises(v.ValidationError) as ctx:
                self.check(**over)
            self.assertTrue(ctx.exception.code.startswith(code), ctx.exception.code)

    def test_policy_migration_keeps_user_choices(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            path = tmp / "policy.json"
            data = json.loads(json.dumps(POLICY.data))
            del data["operations"]["mail.open_compose"]
            data["operations"]["gmail.create_draft"]["enabled"] = False
            path.write_text(json.dumps(data), encoding="utf-8")
            self.assertEqual(permissions.add_missing_operations(path), ["mail.open_compose"])
            new = permissions.load_policy(path)
            self.assertTrue(new.operation_enabled("mail.open_compose"))
            self.assertFalse(new.operation_enabled("gmail.create_draft"))
            self.assertEqual(permissions.add_missing_operations(path), [])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class BackendTests(unittest.TestCase):
    def test_opens_built_link(self):
        opened = []
        b = ComposeBackend(opener=opened.append)
        self.assertEqual(b.execute("mail.open_compose", dict(ARGS, via="mailto")),
                         (True, "opened"))
        self.assertEqual(opened, [cl.build("mailto", **ARGS)])
        self.assertEqual(b.execute("gmail.create_draft", ARGS), (False, "operation_not_supported"))

    def test_refuses_overlong_link(self):
        opened = []
        b = ComposeBackend(opener=opened.append)
        self.assertEqual(b.execute("mail.open_compose",
                                   dict(ARGS, body="á" * 800, via="gmail_web")),
                         (False, "link_refused"))
        self.assertEqual(opened, [])

    def test_composite(self):
        c = CompositeBackend(GmailBackend(), ComposeBackend(opener=lambda u: None))
        self.assertEqual(c.operations, {"gmail.create_draft", "gmail.send", "mail.open_compose"})
        # Fase 4, paso 3: sin cuenta conectada, Gmail no crea nada.
        self.assertEqual(c.execute("gmail.create_draft", ARGS), (False, "gmail_not_connected"))


class LiveDeliveryTests(LiveSystemTest):
    def test_manual_becomes_open_compose_and_runs_after_approval(self):
        mark = self.sup.mark()
        self.sup.submit_manual("ana@empresa.es", "Paso 5", "Hola", delivery="gmail_web")
        kind, body = self.sup.wait_any(("pending_added", "manual_rejected"), since=mark)
        self.assertEqual(kind, "pending_added", body)
        self.assertEqual(body["operation"], "mail.open_compose")
        self.assertEqual(body["args"]["via"], "gmail_web")
        mark = self.sup.mark()
        self.sup.approve(body["proposal_id"])
        res = self.sup.wait_for("executed", since=mark)
        self.assertTrue(res["ok"])
        self.assertIn({"operation": "mail.open_compose", "args": body["args"]},
                      self.recorded())

    def test_ai_proposal_converted_ai_cannot_choose_via(self):
        # La IA propone un borrador e incluso intenta fijar la vía: no puede.
        args = valid_args(subject="Paso 5 IA")
        self.ensure_running()
        mark = self.sup.mark()
        self.sup.submit_task(script({"proposal": {"operation": "gmail.create_draft",
                                                  "args": args}}), delivery="mailto")
        kind, body = self.sup.wait_any(("pending_added", "proposal_rejected", "task_failed"),
                                       since=mark, timeout=30)
        self.assertEqual(kind, "pending_added", body)
        self.assertEqual(body["operation"], "mail.open_compose")
        self.assertEqual(body["args"]["via"], "mailto")
        mark = self.sup.mark()
        self.sup.submit_task(script({"proposal": {"operation": "mail.open_compose",
                                                  "args": dict(args, via="gmail_web")}}),
                             delivery="mailto")
        kind, body = self.sup.wait_any(("pending_added", "proposal_rejected", "task_failed"),
                                       since=mark, timeout=30)
        self.assertEqual(kind, "proposal_rejected")

    def test_too_long_stays_draft_with_blocking_warning(self):
        mark = self.sup.mark()
        self.sup.submit_manual("ana@empresa.es", "Largo", "á" * 800, delivery="gmail_web")
        kind, body = self.sup.wait_any(("pending_added", "manual_rejected"), since=mark)
        self.assertEqual(kind, "pending_added")
        self.assertEqual(body["operation"], "gmail.create_draft")
        self.assertIn("too_long_for_link", body["warnings"])

    def test_bad_delivery_refused(self):
        mark = self.sup.mark()
        self.sup.control.send("submit_manual", {"operation": "gmail.create_draft",
                                                "args": valid_args(), "delivery": "ftp"})
        body = self.sup.wait_for("error", since=mark)
        self.assertEqual(body["code"], "bad_delivery")


if __name__ == "__main__":
    unittest.main()
