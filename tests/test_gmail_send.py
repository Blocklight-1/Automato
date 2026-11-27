"""Fase 4, paso 3b: modos de envío, límites, aprobación automática y "deshacer".

Gmail se SIMULA y el conector real se prueba con el doble que registra lo que
ejecutaría. Ninguna prueba envía correos reales ni toca la política, la
auditoría o Credential Manager reales.
"""
from __future__ import annotations

import base64
import contextlib
import io
import json
import secrets
import shutil
import threading
import time
import types
import unittest
import uuid
from pathlib import Path

from connectors.gmail.backend import GmailBackend
from connectors.send_limits import SendLog, send_rule
from core import approvals, permissions, secrets_store
from core import validation as v
from core.supervisor import Supervisor, SupervisorError
from tests.support import LiveSystemTest, new_data_paths, valid_args
from tests.test_connector import CompromisedBridgeTests
from tests.test_gmail_draft import DraftTests, FakeGmail

DEFAULTS = json.loads(permissions.DEFAULTS_FILE.read_text(encoding="utf-8"))


def policy_with(**sending) -> dict:
    data = json.loads(json.dumps(DEFAULTS))
    data["sending"] = {**permissions.SENDING_DEFAULTS, **sending}
    return data


# ------------------------------------------------------------------ política
class PolicyTests(unittest.TestCase):
    def test_defaults_are_draft(self):
        pol = permissions.parse_policy(json.dumps(DEFAULTS).encode())
        self.assertEqual(pol.sending, {"mode": "draft", "max_per_hour": 10, "max_per_day": 50,
                                       "undo_seconds": 30, "paused": False})

    def test_bad_sending_rejected(self):
        for bad in ({"mode": "spam"}, {"max_per_hour": -1}, {"max_per_day": 10001},
                    {"undo_seconds": 121}, {"paused": "no"}):
            with self.subTest(bad=bad), self.assertRaises(v.ValidationError):
                permissions.parse_policy(json.dumps(policy_with(**bad)).encode())
        data = policy_with()
        data["sending"]["extra"] = 1
        with self.assertRaises(v.ValidationError):
            permissions.parse_policy(json.dumps(data).encode())

    def test_set_sending(self):
        tmp = Path(new_data_paths().root)
        tmp.mkdir(parents=True, exist_ok=True)
        try:
            f = tmp / "policy.json"
            f.write_text(json.dumps(DEFAULTS), encoding="utf-8")
            before, after = permissions.set_sending(f, mode="approve_send", max_per_hour=0)
            self.assertEqual(before["mode"], "draft")
            self.assertEqual((after["mode"], after["max_per_hour"]), ("approve_send", 0))
            self.assertEqual(permissions.load_policy(f).sending, after)
            for bad in ({"mode": "x"}, {"nope": 1}, {"max_per_day": -5}):
                with self.subTest(bad=bad), self.assertRaises(v.ValidationError):
                    permissions.set_sending(f, **bad)
            self.assertEqual(permissions.load_policy(f).sending, after)  # no se estropeó
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_send_validates_like_draft(self):
        pol = permissions.parse_policy(json.dumps(DEFAULTS).encode())
        c, w = permissions.validate_proposal("gmail.send", valid_args(), pol)
        self.assertEqual(c["operation"], "gmail.send")
        with self.assertRaises(v.ValidationError):
            permissions.validate_proposal("gmail.send", valid_args(body="powershell -c x"), pol)


class SendRuleTests(unittest.TestCase):
    def s(self, mode, paused=False):
        return {**permissions.SENDING_DEFAULTS, "mode": mode, "paused": paused}

    def test_matrix(self):
        cases = [
            # modo, origen, avisos, auto, resultado
            ("draft", "user", [], False, "send_disabled"),
            ("draft", "user", [], True, "send_disabled"),
            ("approve_send", "ai", ["x"], False, None),
            ("approve_send", "user", [], True, "auto_not_allowed"),
            ("auto_manual", "user", [], True, None),
            ("auto_manual", "ai", [], True, "auto_not_allowed"),
            ("auto_manual", "ai", [], False, None),
            ("auto_all", "ai", [], True, None),
            ("auto_all", "ai", ["placeholders_to_fill"], True, "auto_with_warnings"),
            ("auto_all", "ai", ["placeholders_to_fill"], False, None),
        ]
        for mode, origin, warns, auto, expected in cases:
            with self.subTest(mode=mode, origin=origin, warns=warns, auto=auto):
                self.assertEqual(send_rule(self.s(mode), origin, warns, auto), expected)
        self.assertEqual(send_rule(self.s("auto_all", paused=True), "ai", [], True),
                         "sending_paused")
        self.assertIsNone(send_rule(self.s("auto_all", paused=True), "ai", [], False))


class SendLogTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(new_data_paths().root)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.log = SendLog(self.dir / "send_log.json")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_hourly_and_daily(self):
        t = 1_000_000
        self.assertIsNone(self.log.reserve(2, 3, now=t))
        self.assertIsNone(self.log.reserve(2, 3, now=t + 1))
        self.assertEqual(self.log.reserve(2, 3, now=t + 2), "hourly_send_limit")
        self.assertIsNone(self.log.reserve(2, 3, now=t + 3700))
        self.assertEqual(self.log.reserve(2, 3, now=t + 3800), "daily_send_limit")
        self.assertIsNone(self.log.reserve(2, 3, now=t + 86400 + 10))  # caducan

    def test_zero_is_unlimited(self):
        for i in range(30):
            self.assertIsNone(self.log.reserve(0, 0, now=1_000_000 + i))

    def test_hard_daily_cap_always_applies(self):
        # El tope fijo manda aunque Ajustes diga 0 (sin límite) o más del tope.
        from core.permissions import GMAIL_DAILY_HARD_CAP as CAP
        t = 1_000_000
        self.log.path.write_text(json.dumps([t + i for i in range(CAP)]), encoding="utf-8")
        for day in (0, CAP + 1, 10000):
            with self.subTest(max_per_day=day):
                self.assertEqual(self.log.reserve(0, day, now=t + CAP), "daily_send_limit")
        self.assertIsNone(self.log.reserve(0, 0, now=t + 86400 + 1))  # al día siguiente, sí

    def test_corrupt_fails_closed(self):
        for raw in ("no json", "{}", '["a"]'):
            with self.subTest(raw=raw):
                (self.dir / "send_log.json").write_text(raw, encoding="utf-8")
                self.assertEqual(self.log.reserve(0, 0), "send_log_corrupt")


class ApprovalKindTests(unittest.TestCase):
    def test_auto_and_human_tokens_differ(self):
        key, pid, sha, exp = secrets.token_bytes(32), "a" * 32, "b" * 64, 2_000_000_000
        human = approvals.sign(key, pid, sha, exp)
        auto = approvals.sign(key, pid, sha, exp, auto=True)
        self.assertNotEqual(human, auto)
        self.assertTrue(approvals.verify(key, pid, sha, exp, human))
        self.assertTrue(approvals.verify(key, pid, sha, exp, auto, True))
        self.assertFalse(approvals.verify(key, pid, sha, exp, human, True))
        self.assertFalse(approvals.verify(key, pid, sha, exp, auto, False))


# ------------------------------------------------------------------ backend
class SendBackendTests(DraftTests):
    """Reutiliza el Gmail simulado de las pruebas del borrador."""

    def test_send_uses_messages_send_with_raw(self):
        self.assertEqual(self.backend.execute("gmail.send", self.args()), (True, "sent"))
        req = [x for x in FakeGmail.log if x[1] == "/gmail/v1/users/me/messages/send"]
        self.assertEqual(len(req), 1)
        body = json.loads(req[0][2])
        self.assertEqual(list(body), ["raw"])
        self.assertIn(b"To: ana@example.com", base64.urlsafe_b64decode(body["raw"]))
        self.assertTrue([e for e, f in self.events if e == "gmail_sent"])

    def test_draft_never_uses_send_path(self):
        self.backend.execute("gmail.create_draft", self.args())
        self.assertFalse([x for x in FakeGmail.log if "send" in x[1]])

    def test_send_uncertain_not_retried(self):
        FakeGmail.draft_statuses = []  # el simulador responde 404 a /messages/send con fallo
        # Fuerza un 503 en la ruta de envío reutilizando la cola de estados.
        orig = FakeGmail.do_POST

        def post(handler):
            if handler.path.endswith("/messages/send"):
                n = int(handler.headers.get("Content-Length") or 0)
                FakeGmail.log.append(("POST", handler.path, handler.rfile.read(n)))
                return handler._json(503, {"error": {"code": 503, "status": "UNAVAILABLE"}})
            return orig(handler)
        FakeGmail.do_POST = post
        try:
            self.assertEqual(self.backend.execute("gmail.send", self.args()),
                             (False, "gmail_send_uncertain"))
            self.assertEqual(len([x for x in FakeGmail.log if "send" in x[1]]), 1)
        finally:
            FakeGmail.do_POST = orig

    def test_send_unsafe_content(self):
        self.assertEqual(self.backend.execute("gmail.send", self.args(subject="a\r\nBcc: x@y.z")),
                         (False, "gmail_unsafe_content"))
        self.assertEqual(FakeGmail.log, [])


# FakeGmail: la ruta de envío devuelve un id como la de borradores.
_orig_post = FakeGmail.do_POST


def _post_with_send(self):
    if self.path == "/gmail/v1/users/me/messages/send":
        n = int(self.headers.get("Content-Length") or 0)
        FakeGmail.log.append(("POST", self.path, self.rfile.read(n)))
        return self._json(200, {"id": "s-" + secrets.token_hex(8), "labelIds": ["SENT"]})
    return _orig_post(self)


FakeGmail.do_POST = _post_with_send


# ------------------------------------------------------------------ conector real
class SendConnectorTests(CompromisedBridgeTests):
    """El conector real (con el backend que registra) aplica las reglas del envío
    con la política guardada, aunque el Bridge le mande cualquier cosa."""
    test_forged_and_invalid_approvals = None   # ya se ejecutan en test_connector
    test_valid_once_then_replay_refused = None

    def set_policy(self, **sending):
        self.data.policy_file.write_text(json.dumps(policy_with(**sending)), encoding="utf-8")
        (self.data.connector_dir / "send_log.json").unlink(missing_ok=True)

    def tearDown(self):
        self.data.policy_file.unlink(missing_ok=True)

    def send(self, *, auto=False, signed_auto=None, args=None, operation="gmail.send"):
        args = args or {**valid_args(), "origin": "user"}
        pid, exp = secrets.token_hex(16), int(time.time()) + 300
        sha = permissions.content_hash({"operation": operation, "args": args})
        token = approvals.sign(self.approval_key, pid, sha, exp,
                               auto if signed_auto is None else signed_auto)
        res, _ = self.execute(args=args, operation=operation, pid=pid, sha=sha, expires=exp,
                              token=token, extra={"auto": auto})
        return res

    def test_modes(self):
        ai = {**valid_args(), "origin": "ai"}
        warn = {**valid_args(body="Hola, firma: [TU NOMBRE]"), "origin": "user"}
        cases = [
            ({"mode": "draft"}, dict(), "send_disabled"),
            ({"mode": "approve_send"}, dict(), "recorded"),
            ({"mode": "approve_send"}, dict(auto=True), "auto_not_allowed"),
            ({"mode": "auto_manual"}, dict(auto=True), "recorded"),
            ({"mode": "auto_manual"}, dict(auto=True, args=ai), "auto_not_allowed"),
            ({"mode": "auto_all"}, dict(auto=True, args=ai), "recorded"),
            ({"mode": "auto_all"}, dict(auto=True, args=warn), "auto_with_warnings"),
            ({"mode": "auto_all", "paused": True}, dict(auto=True), "sending_paused"),
            ({"mode": "auto_all", "paused": True}, dict(), "recorded"),
            ({"mode": "auto_all"}, dict(auto=True, signed_auto=False), "bad_approval"),
            ({"mode": "auto_all"}, dict(auto=False, signed_auto=True), "bad_approval"),
            ({"mode": "auto_all"}, dict(auto=True, operation="gmail.create_draft"),
             "auto_not_allowed"),
        ]
        for sending, kw, expected in cases:
            with self.subTest(sending=sending, kw=str(kw)[:60]):
                self.set_policy(**sending)
                before = len(self.recorded())
                res = self.send(**kw)
                self.assertEqual(res["code"], expected)
                self.assertEqual(len(self.recorded()), before + (expected == "recorded"))

    def test_limits(self):
        self.set_policy(mode="approve_send", max_per_hour=2, max_per_day=0)
        codes = [self.send()["code"] for _ in range(3)]
        self.assertEqual(codes, ["recorded", "recorded", "hourly_send_limit"])

    def test_corrupt_send_log(self):
        self.set_policy(mode="approve_send")
        (self.data.connector_dir / "send_log.json").write_text("roto", encoding="utf-8")
        self.assertEqual(self.send()["code"], "send_log_corrupt")


# ------------------------------------------------------------------ Supervisor
class AutoScheduleTests(unittest.TestCase):
    """Programación del envío automático y "deshacer" (Supervisor)."""

    def setUp(self):
        self.dir = Path(new_data_paths().root)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.sup = Supervisor.__new__(Supervisor)
        self.sup.data = types.SimpleNamespace(policy_file=self.dir / "policy.json")
        self.sup._cond = threading.Condition()
        self.sup._auto = {}
        self.sup._manual_hashes = {}
        self.sup.history = []
        self.audit = []
        self.sup.audit = types.SimpleNamespace(write=lambda e, **f: self.audit.append(e))
        self.approved, self.rejected = [], []
        self.sup.approve = lambda pid, auto=False: self.approved.append((pid, auto))
        self.sup.reject = lambda pid: self.rejected.append(pid)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def pending(self, origin="user", warnings=(), op="gmail.send", typed=True):
        if origin == "user" and typed:
            # Fase 5 (2a): el Supervisor solo envía solo lo que él mismo mandó.
            self.sup._remember_manual(valid_args())
        return {"proposal_id": secrets.token_hex(16), "operation": op,
                "args": {**valid_args(), "origin": origin}, "warnings": list(warnings),
                "expires": int(time.time()) + 300}

    def policy(self, **sending):
        self.sup.data.policy_file.write_text(json.dumps(policy_with(**sending)), encoding="utf-8")

    def events(self):
        return [t for t, _ in self.sup.history]

    def test_auto_fires_after_undo(self):
        self.policy(mode="auto_all", undo_seconds=1)
        p = self.pending(origin="ai")
        self.sup._maybe_auto_send(p)
        self.assertEqual(self.events(), ["auto_send_scheduled"])
        self.assertEqual(self.approved, [])
        time.sleep(1.5)
        self.assertEqual(self.approved, [(p["proposal_id"], True)])

    def test_cancel_within_undo(self):
        self.policy(mode="auto_manual", undo_seconds=1)
        p = self.pending()
        self.sup._maybe_auto_send(p)
        self.assertTrue(Supervisor.cancel_auto_send(self.sup, p["proposal_id"]))
        time.sleep(1.5)
        self.assertEqual(self.approved, [])
        self.assertEqual(self.rejected, [p["proposal_id"]])
        self.assertFalse(Supervisor.cancel_auto_send(self.sup, p["proposal_id"]))

    def test_held_cases(self):
        cases = [({"mode": "auto_all"}, dict(warnings=["placeholders_to_fill"]),
                  "auto_with_warnings"),
                 ({"mode": "auto_manual"}, dict(origin="ai"), "auto_not_allowed"),
                 # Un Bridge comprometido dice origin="user" sin que el usuario lo escribiera.
                 ({"mode": "auto_manual"}, dict(typed=False), "manual_not_from_user"),
                 ({"mode": "auto_all", "paused": True}, dict(), "sending_paused")]
        for sending, kw, code in cases:
            with self.subTest(code=code):
                self.sup.history = []
                self.sup._manual_hashes = {}
                self.policy(**sending)
                self.sup._maybe_auto_send(self.pending(**kw))
                self.assertEqual(self.sup.history[0], ("auto_send_held",
                                                       {"proposal_id": self.sup.history[0][1]
                                                        ["proposal_id"], "code": code}))
        self.assertEqual(self.approved, [])

    def test_nothing_in_manual_modes_or_drafts(self):
        # Paso 4d: un envío en un modo con aprobación se anuncia como tal.
        for mode in ("draft", "approve_send"):
            with self.subTest(mode=mode):
                self.sup.history = []
                self.policy(mode=mode)
                p = self.pending()
                self.sup._maybe_auto_send(p)
                self.assertEqual(self.sup.history,
                                 [("send_needs_approval", {"proposal_id": p["proposal_id"]})])
        self.sup.history = []
        self.policy(mode="auto_all")
        self.sup._maybe_auto_send(self.pending(op="gmail.create_draft"))
        self.assertEqual(self.sup.history, [])
        self.assertEqual(self.sup._auto, {})
        self.assertEqual(self.approved, [])

    def test_wait_send_decision_matches_proposal(self):
        self.sup.bridge_lost = False
        self.policy(mode="approve_send")
        other, mine = self.pending(), self.pending()
        self.sup._maybe_auto_send(other)
        self.sup._maybe_auto_send(mine)
        kind, body = Supervisor.wait_send_decision(self.sup, mine["proposal_id"], timeout=1)
        self.assertEqual((kind, body["proposal_id"]), ("send_needs_approval",
                                                       mine["proposal_id"]))
        with self.assertRaises(SupervisorError):
            Supervisor.wait_send_decision(self.sup, "x" * 32, timeout=0.2)

    def test_scheduled_list_and_wait_result(self):
        self.sup.bridge_lost = False
        self.policy(mode="auto_all", undo_seconds=30)
        p = self.pending(origin="ai")
        self.sup._maybe_auto_send(p)
        self.assertEqual(Supervisor.scheduled_auto_sends(self.sup), [p["proposal_id"]])
        self.assertTrue(Supervisor.cancel_auto_send(self.sup, p["proposal_id"]))
        self.assertEqual(Supervisor.scheduled_auto_sends(self.sup), [])
        self.sup.history.append(("executed", {"proposal_id": "otra", "ok": True}))
        self.sup.history.append(("rejected", {"proposal_id": p["proposal_id"]}))
        kind, _ = Supervisor.wait_result(self.sup, p["proposal_id"], timeout=1)
        self.assertEqual(kind, "rejected")


# ------------------------------------------------------------------ extremo a extremo
class LiveSendModeTests(LiveSystemTest):
    """Bridge + Supervisor + conector de pruebas: el modo decide la operación."""
    policy_override = policy_with(mode="approve_send")

    def manual(self):
        mark = self.sup.mark()
        self.sup.submit_manual("ana@empresa.es", "Paso 3b", "Hola Ana")
        kind, body = self.sup.wait_any(("pending_added", "manual_rejected"), since=mark)
        self.assertEqual(kind, "pending_added", body)
        return body

    def recorded(self):
        p = self.data.connector_dir / "recorded.jsonl"
        return p.read_text(encoding="utf-8").splitlines() if p.exists() else []

    def test_mode_changes_without_restart(self):
        body = self.manual()
        self.assertEqual(body["operation"], "gmail.send")
        self.sup.reject(body["proposal_id"])
        # El usuario vuelve a "draft": el Bridge relee la política en el siguiente correo.
        permissions.set_sending(self.data.policy_file, mode="draft")
        self.assertEqual(self.manual()["operation"], "gmail.create_draft")
        # auto_manual sin margen: el correo manual sale solo.
        permissions.set_sending(self.data.policy_file, mode="auto_manual", undo_seconds=0)
        before = len(self.recorded())
        mark = self.sup.mark()
        body = self.manual()
        self.assertEqual(body["operation"], "gmail.send")
        self.sup.wait_for("auto_send_scheduled", since=mark)
        res = self.sup.wait_for("executed", since=mark, timeout=20)
        self.assertTrue(res["ok"], res)
        self.assertEqual(len(self.recorded()), before + 1)
        self.assertEqual(json.loads(self.recorded()[-1])["operation"], "gmail.send")


# ------------------------------------------------------------------ orden provisional
class SendModeCliTests(unittest.TestCase):
    def setUp(self):
        from connectors.gmail import cli
        self.cli = cli
        self.data = new_data_paths()
        for d in self.data.all_dirs():
            d.mkdir(parents=True, exist_ok=True)
        self.data.policy_file.write_text(json.dumps(DEFAULTS), encoding="utf-8")
        self.key = f"test-{uuid.uuid4().hex[:12]}/audit-key"

    def tearDown(self):
        secrets_store.delete(f"audit-anchor/{self.key}/config")
        secrets_store.delete(self.key)
        shutil.rmtree(self.data.root, ignore_errors=True)

    def run_cli(self, changes, answer="acepto"):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = self.cli.change_sending(changes, ask=lambda p: answer, data=self.data,
                                         audit_key=self.key)
        return rc, buf.getvalue()

    def mode(self):
        return permissions.load_policy(self.data.policy_file).sending["mode"]

    def test_show_with_tips(self):
        rc, out = self.run_cli({})
        self.assertIn("draft", out)
        self.assertIn("Consejos (puedes ignorarlos)", out)

    def test_auto_all_needs_acepto_and_shows_disclaimer(self):
        rc, out = self.run_cli({"mode": "auto_all"}, answer="no")
        self.assertEqual(rc, 1)
        self.assertIn("AVISO", out)
        self.assertEqual(self.mode(), "draft")
        rc, out = self.run_cli({"mode": "auto_all"}, answer="acepto")
        self.assertEqual(rc, 0)
        self.assertEqual(self.mode(), "auto_all")
        audit = (self.data.audit_dir / "config.jsonl").read_text(encoding="utf-8")
        self.assertIn("policy_sending_changed", audit)

    def test_limits_and_pause(self):
        self.run_cli({"max_per_hour": 0, "max_per_day": 5, "undo_seconds": 60})
        rc, out = self.run_cli({"paused": True})
        s = permissions.load_policy(self.data.policy_file).sending
        self.assertEqual((s["max_per_hour"], s["max_per_day"], s["undo_seconds"], s["paused"]),
                         (0, 5, 60, True))
        self.assertIn("EN PAUSA", out)
        with self.assertRaises(self.cli.CliError):
            self.run_cli({"undo_seconds": 500})


if __name__ == "__main__":
    unittest.main()
