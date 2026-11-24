"""Correo escrito por el usuario (Fase 3, paso 4): misma validación y misma
aprobación que una propuesta de la IA, con el sistema completo en marcha."""
from __future__ import annotations

import unittest

from tests.support import LiveSystemTest

OK = {"to": "ana@empresa.es", "subject": "Presupuesto", "body": "Hola, Ana:\n\nUn saludo."}


class ManualMailTests(LiveSystemTest):
    def submit(self, **over):
        args = dict(OK, **over)
        mark = self.sup.mark()
        self.sup.submit_manual(args["to"], args["subject"], args["body"])
        return self.sup.wait_any(("pending_added", "manual_rejected"), since=mark)

    def test_valid_manual_is_pending_and_executes_after_approval(self):
        kind, body = self.submit()
        self.assertEqual(kind, "pending_added")
        self.assertEqual(body["origin"], "manual")
        self.assertEqual(body["args"]["to"], "ana@empresa.es")
        mark = self.sup.mark()
        self.sup.approve(body["proposal_id"])
        res = self.sup.wait_for("executed", since=mark,
                                predicate=lambda b: b["proposal_id"] == body["proposal_id"])
        self.assertTrue(res["ok"])
        self.assertIn(body["args"], [r["args"] for r in self.recorded()])
        events = [e for e in self.audit_events() if e["event"] == "proposal_pending"
                  and e["data"].get("proposal_id") == body["proposal_id"]]
        self.assertEqual(events[0]["data"]["origin"], "manual")
        self.assertNotIn("Presupuesto", (self.data.audit_dir / "bridge.jsonl")
                         .read_text(encoding="utf-8"))

    def test_rejected_like_ai_proposals(self):
        cases = {
            "bad_email": dict(to="no-es-correo"),
            "link": dict(body="Mira https://ejemplo.com/factura"),
            "code": dict(body="<script>alert(1)</script>"),
            "invisible": dict(subject="Hola​"),
            "empty": dict(body="   "),
            "two_recipients": dict(to="ana@empresa.es, otro@malo.example"),
        }
        for name, over in cases.items():
            with self.subTest(name):
                kind, body = self.submit(**over)
                self.assertEqual(kind, "manual_rejected", body)
                self.assertTrue(body["code"])

    def test_unapproved_manual_is_not_executed(self):
        kind, body = self.submit(subject="Sin aprobar")
        self.assertEqual(kind, "pending_added")
        mark = self.sup.mark()
        self.sup.reject(body["proposal_id"])
        self.sup.wait_for("rejected", since=mark)
        self.assertNotIn("Sin aprobar", [r["args"]["subject"] for r in self.recorded()])
        # Y ya no se puede aprobar.
        mark = self.sup.mark()
        try:
            self.sup.approve(body["proposal_id"])
        except Exception:
            return      # el Supervisor ya la olvidó: tampoco se ejecuta
        kind, _ = self.sup.wait_any(("executed", "approval_refused"), since=mark)
        self.assertEqual(kind, "approval_refused")


if __name__ == "__main__":
    unittest.main()
