"""Fase 4, paso 4a: tus datos (nombre, empresa, cargo) y el relleno de marcadores.

El relleno lo hace el Bridge ANTES de validar: el texto que se aprueba, se
firma y se ejecuta es el final, y los filtros se le aplican. Ninguna prueba
usa la política, la auditoría ni Credential Manager reales.
"""
from __future__ import annotations

import json
import shutil
import unittest
import uuid

from core import permissions, placeholders, secrets_store
from core import validation as v
from gui.settings import Settings, SettingsError
from tests.support import LiveSystemTest, new_data_paths, valid_args

DEFAULTS = json.loads(permissions.DEFAULTS_FILE.read_text(encoding="utf-8"))
PROFILE = {"fill_placeholders": True, "name": "Juan Pérez", "company": "Tomates SL",
           "role": "Director comercial"}


class ProfileValueTests(unittest.TestCase):
    def test_good_values(self):
        self.assertEqual(v.validate_profile_value("  Juan  Pérez "), "Juan  Pérez")
        self.assertEqual(v.validate_profile_value("O'Brien & Hijos, S.L."), "O'Brien & Hijos, S.L.")

    def test_bad_values(self):
        bad = ["", "   ", "a" * 81, "Juan\nBcc: x@evil.com", "[TU NOMBRE]", "Juan ]",
               "https://evil.example", "www.evil.example", "<script>alert(1)</script>",
               "powershell -enc AAA", "Juan​", "Juan\x00", 5, None]
        for value in bad:
            with self.subTest(value=repr(value)[:40]), self.assertRaises(v.ValidationError):
                v.validate_profile_value(value)


class PolicyProfileTests(unittest.TestCase):
    def setUp(self):
        self.data = new_data_paths()
        self.data.config_dir.mkdir(parents=True, exist_ok=True)
        self.f = self.data.policy_file
        self.f.write_text(json.dumps(DEFAULTS), encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.data.root, ignore_errors=True)

    def test_defaults_off(self):
        self.assertEqual(permissions.load_policy(self.f).profile,
                         {"fill_placeholders": False, "name": "", "company": "", "role": ""})

    def test_set_and_clear(self):
        _, after = permissions.set_profile(self.f, name=" Juan ", fill_placeholders=True)
        self.assertEqual((after["name"], after["fill_placeholders"]), ("Juan", True))
        _, after = permissions.set_profile(self.f, name="")
        self.assertEqual(after["name"], "")
        for bad in ({"name": "[X]"}, {"role": "a\nb"}, {"nope": "x"},
                    {"fill_placeholders": "si"}):
            with self.subTest(bad=bad), self.assertRaises(v.ValidationError):
                permissions.set_profile(self.f, **bad)

    def test_tampered_policy_rejected(self):
        """Un policy.json editado a mano con un dato peligroso no se carga."""
        for value in ("[TU NOMBRE]", "Juan\nBcc: x@evil.com", "https://evil.example", " Juan"):
            with self.subTest(value=value):
                data = json.loads(json.dumps(DEFAULTS))
                data["profile"] = {**PROFILE, "name": value}
                with self.assertRaises(v.ValidationError):
                    permissions.parse_policy(json.dumps(data).encode())


class FillTests(unittest.TestCase):
    def args(self, **over):
        return {**valid_args(subject="Reunión con [EMPRESA]",
                             body="Hola,\n\nUn saludo,\n[TU NOMBRE]\n[TU CARGO]\n[EMPRESA]\n"
                                  "[PENDIENTE: FECHA]"), "origin": "ai", **over}

    def test_fills_exact_markers_only_in_subject_and_body(self):
        out, used = placeholders.fill(self.args(), PROFILE)
        self.assertEqual(used, ["company", "name", "role"])
        self.assertEqual(out["subject"], "Reunión con Tomates SL")
        self.assertIn("Juan Pérez\nDirector comercial\nTomates SL", out["body"])
        self.assertIn("[PENDIENTE: FECHA]", out["body"])   # no es de la lista
        self.assertEqual(out["to"], self.args()["to"])

    def test_english_markers(self):
        out, used = placeholders.fill(self.args(body="Best,\n[YOUR NAME]\n[COMPANY]"), PROFILE)
        self.assertEqual(out["body"], "Best,\nJuan Pérez\nTomates SL")

    def test_disabled_or_missing(self):
        out, used = placeholders.fill(self.args(), {**PROFILE, "fill_placeholders": False})
        self.assertEqual((out, used), (self.args(), []))
        out, used = placeholders.fill(self.args(), {**PROFILE, "role": ""})
        self.assertIn("[TU CARGO]", out["body"])
        self.assertNotIn("role", used)

    def test_case_sensitive_and_to_untouched(self):
        out, _ = placeholders.fill(self.args(body="[tu nombre]", to="tu.nombre@example.com"),
                                   PROFILE)
        self.assertEqual(out["body"], "[tu nombre]")
        self.assertEqual(out["to"], "tu.nombre@example.com")


class SettingsProfileTests(unittest.TestCase):
    """gui/settings.py: guarda y audita sin copiar los valores."""

    def setUp(self):
        self.data = new_data_paths()
        for d in self.data.all_dirs():
            d.mkdir(parents=True, exist_ok=True)
        self.key = f"test-{uuid.uuid4().hex[:12]}/audit-key"
        self.s = Settings(self.data, audit_key=self.key)

    def tearDown(self):
        secrets_store.delete(f"audit-anchor/{self.key}/config")
        secrets_store.delete(self.key)
        shutil.rmtree(self.data.root, ignore_errors=True)

    def audit_text(self):
        f = self.data.audit_dir / "config.jsonl"
        return f.read_text(encoding="utf-8") if f.exists() else ""

    def test_profile_audited_without_values(self):
        self.assertTrue(self.s.set_profile(name="Juan Pérez", company="Tomates SL",
                                           fill_placeholders=True))
        self.assertFalse(self.s.set_profile(name="Juan Pérez"))   # sin cambios
        text = self.audit_text()
        self.assertIn("policy_profile_changed", text)
        self.assertNotIn("Juan", text)
        self.assertNotIn("Tomates", text)
        self.assertEqual(self.s.profile()["company"], "Tomates SL")

    def test_profile_errors_are_friendly(self):
        with self.assertRaises(SettingsError) as e:
            self.s.set_profile(name="Juan\nPérez")
        self.assertIn("una sola línea", str(e.exception))

    def test_sending_audited(self):
        self.assertTrue(self.s.set_sending(mode="approve_send"))
        self.assertFalse(self.s.set_sending(mode="approve_send"))
        self.assertEqual(self.s.sending()["mode"], "approve_send")
        self.assertIn("policy_sending_changed", self.audit_text())
        with self.assertRaises(SettingsError):
            self.s.set_sending(mode="spam")

    def test_gmail_draft_delivery_allowed(self):
        self.s.set_ui(delivery="gmail_draft")
        self.assertEqual(self.s.delivery(), "gmail_draft")


class LiveFillTests(LiveSystemTest):
    """De extremo a extremo con el Worker de pruebas: la propuesta de la "IA"
    llega con marcadores y el Bridge la rellena antes de validar y firmar."""
    policy_override = {**json.loads(json.dumps(DEFAULTS)), "profile": PROFILE}

    def propose(self, **args):
        mark = self.run_script({"proposal": {"operation": "gmail.create_draft",
                                             "args": valid_args(**args)}})
        kind, body = self.sup.wait_any(("pending_added", "proposal_rejected"), since=mark)
        return kind, body

    def test_filled_text_is_what_gets_approved_and_executed(self):
        kind, body = self.propose(body="Hola,\n\nUn saludo,\n[TU NOMBRE]\n[EMPRESA]")
        self.assertEqual(kind, "pending_added", body)
        self.assertEqual(body["args"]["body"], "Hola,\n\nUn saludo,\nJuan Pérez\nTomates SL")
        self.assertEqual(body["filled"], ["company", "name"])
        self.assertNotIn("placeholders_to_fill", body["warnings"])
        before = len(self.recorded())
        mark = self.sup.mark()
        self.sup.approve(body["proposal_id"])
        res = self.sup.wait_for("executed", since=mark)
        self.assertTrue(res["ok"], res)
        self.assertEqual(self.recorded()[before]["args"]["body"], body["args"]["body"])
        # La auditoría del Bridge dice QUÉ se rellenó, nunca con qué.
        events = [e for e in self.audit_events() if e["event"] == "proposal_pending"]
        self.assertEqual(events[-1]["data"]["filled"], ["company", "name"])
        self.assertNotIn("Tomates", (self.data.audit_dir / "bridge.jsonl")
                         .read_text(encoding="utf-8"))

    def test_other_placeholders_keep_warning(self):
        kind, body = self.propose(body="Nos vemos el [PENDIENTE: FECHA].\n\n[TU NOMBRE]")
        self.assertEqual(kind, "pending_added", body)
        self.assertIn("placeholders_to_fill", body["warnings"])
        self.assertIn("Juan Pérez", body["args"]["body"])
        self.sup.reject(body["proposal_id"])

    def test_manual_emails_are_not_filled(self):
        mark = self.sup.mark()
        self.sup.submit_manual("ana@empresa.es", "Hola", "Firma: [TU NOMBRE]")
        kind, body = self.sup.wait_any(("pending_added", "manual_rejected"), since=mark)
        self.assertEqual(kind, "pending_added", body)
        self.assertEqual(body["args"]["body"], "Firma: [TU NOMBRE]")
        self.sup.reject(body["proposal_id"])


if __name__ == "__main__":
    unittest.main()
