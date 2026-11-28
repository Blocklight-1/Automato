"""Motor de lotes (Fase 6, paso 4a): preparación, lista firmada, conector y
programador."""
from __future__ import annotations

import argparse
import json
import msvcrt
import os
import secrets
import shutil
import threading
import time
import unittest
import uuid
from datetime import datetime, timedelta

from connectors import host
from connectors.base import Backend
from connectors.send_limits import batch_send_rule
from core import approvals, permissions, secrets_store
from core import batch as bt
from core import batch_runner as br
from tests.support import new_data_paths

DEFAULTS = json.loads(permissions.DEFAULTS_FILE.read_text(encoding="utf-8"))
NOW = datetime.now().replace(microsecond=0)
LATER = (NOW + timedelta(days=2)).strftime("%d/%m/%Y %H:%M")
TABLE = {"format": "csv", "headers": ["Correo", "Nombre", "Hora"],
         "rows": [["ana@example.com", "Ana", LATER], ["luis@example.com", "Luis", ""],
                  ["no-es-correo", "X", ""], ["eva@example.com", "", ""]],
         "dates": []}


def policy(**sections) -> permissions.Policy:
    data = json.loads(json.dumps(DEFAULTS))
    for k, val in sections.items():
        data[k] = val
    return permissions.parse_policy(json.dumps(data).encode())


class FakeAudit:
    def __init__(self):
        self.events = []

    def write(self, event, **fields):
        self.events.append((event, fields))


# ------------------------------------------------------------------ ajustes
class BatchSettingsTests(unittest.TestCase):
    def setUp(self):
        self.data = new_data_paths()
        self.data.config_dir.mkdir(parents=True, exist_ok=True)
        permissions.write_default_policy(self.data.policy_file)

    def tearDown(self):
        shutil.rmtree(self.data.root, ignore_errors=True)

    def test_defaults_are_the_recommended_ones(self):
        self.assertEqual(policy().batches, {
            "send_in_draft_mode": False, "resume_without_approval": False,
            "pause_after_failures": 3, "over_limit": "wait", "start_margin_seconds": 30,
            "keep_days": 0, "ai_max_rows": 200, "allow_cell_links": False,
            "drafts_use_daily_limit": False})

    def test_set_batches_validates(self):
        before, after = permissions.set_batches(self.data.policy_file, over_limit="skip",
                                                pause_after_failures=5)
        self.assertEqual((after["over_limit"], after["pause_after_failures"]), ("skip", 5))
        self.assertEqual(permissions.load_policy(self.data.policy_file).batches, after)
        for bad in ({"over_limit": "nada"}, {"pause_after_failures": 0},
                    {"start_margin_seconds": 601}, {"keep_days": 366},
                    {"send_in_draft_mode": 1}, {"otro": True}):
            with self.subTest(bad=bad), self.assertRaises(Exception):
                permissions.set_batches(self.data.policy_file, **bad)
        self.assertEqual(permissions.load_policy(self.data.policy_file).batches, after)


# ------------------------------------------------------------------ preparación
class PrepareTests(unittest.TestCase):
    def prep(self, subject="Hola {Nombre}", body="Hola {nombre},\n\nUn saludo.", out="send",
             mapping=None, pol=None):
        return bt.prepare(TABLE, mapping or {"email": 0}, subject, body, out, pol or policy(),
                          now=NOW)

    def test_rows_and_states(self):
        b = self.prep()
        self.assertEqual(b["operation"], "gmail.send")
        st = [(r["status"], r["errors"]) for r in b["rows"]]
        self.assertEqual(st, [("ready", []), ("ready", []), ("error", ["bad_email"]),
                              ("error", ["empty_field"])])
        r0 = b["rows"][0]
        self.assertEqual(r0["args"], {"to": "ana@example.com", "subject": "Hola Ana",
                                      "body": "Hola Ana,\n\nUn saludo.", "origin": "user"})
        self.assertEqual(r0["sha256"], permissions.content_hash(
            {"operation": "gmail.send", "args": r0["args"]}))
        self.assertEqual(self.prep(out="draft")["operation"], "gmail.create_draft")

    def test_template_errors(self):
        for subject, code in (("Hola {Apellido}", "unknown_field"), ("Hola {", "bad_braces"),
                              ("Hola }", "bad_braces"), (" ", "empty_template"),
                              ("x" * 201, "template_too_long")):
            with self.subTest(subject=subject[:20]), self.assertRaises(bt.TemplateError) as cm:
                self.prep(subject=subject)
            self.assertEqual(cm.exception.code, code)
        b = self.prep(subject="Precio {{fijo}} para {Nombre}")
        self.assertEqual(b["rows"][0]["args"]["subject"], "Precio {fijo} para Ana")

    def test_recipient_only_from_email_column(self):
        # Una celda no puede colar otra dirección ni cabeceras en el correo.
        table = {**TABLE, "rows": [["ana@example.com", "x@evil.com\r\nBcc: y@evil.com", ""]]}
        b = bt.prepare(table, {"email": 0}, "Hola", "Hola {Nombre}", "send", policy(), now=NOW)
        self.assertEqual(b["rows"][0]["args"]["to"], "ana@example.com")
        table = {**TABLE, "rows": [["Ana <ana@example.com>", "A", ""]]}
        b = bt.prepare(table, {"email": 0}, "Hola", "Hola", "send", policy(), now=NOW)
        self.assertEqual(b["rows"][0]["errors"], ["bad_email"])

    def test_filters_apply_to_cells(self):
        table = {**TABLE, "rows": [
            ["ana@example.com", "visita https://evil.com", ""],
            ["luis@example.com", "powershell -c x", ""],
            ["eva@example.com", "[TU NOMBRE]", ""],
            ["bob@bloqueado.com", "Bob", ""]]}
        pol = policy(recipients={"allowed_domains": [], "blocked_domains": ["bloqueado.com"]})
        b = bt.prepare(table, {"email": 0}, "Hola", "Hola {Nombre}", "send", pol, now=NOW)
        self.assertEqual([r["status"] for r in b["rows"]], ["error", "error", "review", "error"])
        self.assertEqual(b["rows"][3]["errors"], ["recipient_blocked"])
        self.assertTrue(b["rows"][2]["warnings"])

    def test_cell_links_blocked_by_default(self):
        # Revisión del paso 8: una celda no mete enlaces aunque el usuario permita los suyos.
        table = {**TABLE, "rows": [["ana@example.com", "https://phish.example/login", ""],
                                   ["luis@example.com", "www.phish.example", ""],
                                   ["eva@example.com", "Eva", ""]]}
        links_on = {"allowed_domains": [], "allow_user_links": True}
        b = bt.prepare(table, {"email": 0}, "Hola", "Hola {Nombre}", "send",
                       policy(links=links_on), now=NOW)
        self.assertEqual([r["errors"] for r in b["rows"]], [["link_in_cell"], ["link_in_cell"], []])
        pol = policy(links=links_on, batches={**permissions.BATCH_DEFAULTS,
                                              "allow_cell_links": True})
        b = bt.prepare(table, {"email": 0}, "Hola", "Hola {Nombre}", "send", pol, now=NOW)
        self.assertEqual(b["rows"][0]["status"], "ready")
        # Con el ajuste encendido siguen mandando las reglas de enlaces del usuario.
        pol = policy(batches={**permissions.BATCH_DEFAULTS, "allow_cell_links": True})
        b = bt.prepare(table, {"email": 0}, "Hola", "Hola {Nombre}", "send", pol, now=NOW)
        self.assertEqual(b["rows"][0]["status"], "error")

    def test_manifest(self):
        t = time.time()
        b = self.prep()   # sin columna de hora: ahora + margen (E5)
        m = bt.manifest(b, include={0, 1, 2, 3}, reviewed=set(), now=t, margin=30)
        self.assertEqual([x["row"] for x in m], [0, 1])
        self.assertEqual({x["not_before"] for x in m}, {int(t) + 30})
        self.assertEqual(bt.manifest(b, include={1}, reviewed=set(), now=t, margin=0)[0]["row"], 1)
        b = self.prep(mapping={"email": 0, "send_at": 2})   # con hora: la de la fila
        self.assertEqual([r["errors"] for r in b["rows"]][1], ["missing_send_at"])
        m = bt.manifest(b, include={0, 1, 2, 3}, reviewed=set(), now=t, margin=30)
        expected = int(datetime.strptime(LATER, "%d/%m/%Y %H:%M").timestamp())
        self.assertEqual([(x["row"], x["not_before"]) for x in m], [(0, expected)])
        self.assertEqual(bt.approval_expiry(m), expected + 86400)


# ------------------------------------------------------------------ conector
class RecordingBackend(Backend):
    name = "recording"
    operations = frozenset({"gmail.create_draft", "gmail.send"})

    def __init__(self):
        self.done = []
        self.reply = (True, "recorded")

    def execute(self, operation, args):
        self.done.append((operation, args))
        return self.reply


class FakeControl:
    def __init__(self):
        self.sent = []

    def send(self, msg_type, body):
        self.sent.append((msg_type, body))


class ConnectorBatchTests(unittest.TestCase):
    def setUp(self):
        self.data = new_data_paths()
        for d in self.data.all_dirs():
            d.mkdir(parents=True, exist_ok=True)
        self.key_name = f"test-{uuid.uuid4().hex[:12]}/audit-key"
        self.key = secrets.token_bytes(32)
        self.fds = [os.pipe(), os.pipe()]
        args = argparse.Namespace(data_root=str(self.data.root), audit_key=self.key_name,
                                  bridge_read=msvcrt.get_osfhandle(self.fds[0][0]),
                                  bridge_write=msvcrt.get_osfhandle(self.fds[1][1]))
        self.backend = RecordingBackend()
        self.control = FakeControl()
        self.host = host.ConnectorHost(args, self.backend, self.key, control=self.control)
        self.set_policy(mode="approve_send")

    def tearDown(self):
        secrets_store.delete(f"audit-anchor/{self.key_name}/connector")
        secrets_store.delete(self.key_name)
        shutil.rmtree(self.data.root, ignore_errors=True)

    def set_policy(self, batches=None, **sending):
        data = json.loads(json.dumps(DEFAULTS))
        data["sending"] = {**permissions.SENDING_DEFAULTS, **sending}
        data["batches"] = {**permissions.BATCH_DEFAULTS, **(batches or {})}
        self.data.policy_file.write_text(json.dumps(data), encoding="utf-8")

    def make(self, out="send", rows=None, not_before=None, reviewed=()):
        b = bt.prepare(TABLE, {"email": 0}, "Hola {Nombre}", "Hola", out, policy(), now=NOW)
        m = bt.manifest(b, include=set(rows or (0, 1)), reviewed=set(reviewed),
                        now=time.time(), margin=0)
        if not_before is not None:
            for x in m:
                x["not_before"] = not_before
        return b, m

    def register(self, b, m, *, token=None, expires=None, rows=None):
        expires = expires or bt.approval_expiry(m)
        token = token or approvals.sign_batch(self.key, b["batch_id"],
                                              approvals.manifest_hash(m), expires)
        self.host.handle_control("batch_register", {"batch_id": b["batch_id"],
                                                    "expires": expires, "token": token,
                                                    "rows": rows if rows is not None else m})
        return self.control.sent[-1][1]

    def send(self, b, row, args=None):
        r = next(x for x in b["rows"] if x["row"] == row)
        self.host.handle_control("batch_send", {"batch_id": b["batch_id"], "row": row,
                                                "operation": r["operation"],
                                                "args": args or r["args"]})
        return self.control.sent[-1][1]

    def test_register_and_send_once(self):
        b, m = self.make(rows=(1,))
        self.assertEqual(self.register(b, m)["code"], "ok")
        self.assertEqual(self.send(b, 1)["code"], "recorded")
        self.assertEqual(self.send(b, 1)["code"], "replay")
        self.assertEqual(len(self.backend.done), 1)

    def test_forged_or_altered_list_refused(self):
        b, m = self.make(rows=(1,))
        self.assertEqual(self.register(b, m, token="0" * 64)["code"], "bad_approval")
        # Firmar con otra clave (p. ej. un Bridge comprometido que no la conoce).
        other = approvals.sign_batch(secrets.token_bytes(32), b["batch_id"],
                                     approvals.manifest_hash(m), bt.approval_expiry(m))
        self.assertEqual(self.register(b, m, token=other)["code"], "bad_approval")
        # Cambiar la lista después de firmarla: adelantar una hora o añadir una fila.
        token = approvals.sign_batch(self.key, b["batch_id"], approvals.manifest_hash(m),
                                     bt.approval_expiry(m))
        altered = [{**m[0], "not_before": 0}]
        self.assertEqual(self.register(b, m, token=token, rows=altered)["code"], "bad_approval")
        extra = m + [{"row": 7, "sha256": "a" * 64, "not_before": 0, "reviewed": False}]
        self.assertEqual(self.register(b, m, token=token, rows=extra)["code"], "bad_approval")
        # Una firma de PROPUESTA no vale como firma de lote.
        prop = approvals.sign(self.key, b["batch_id"], approvals.manifest_hash(m),
                              bt.approval_expiry(m))
        self.assertEqual(self.register(b, m, token=prop)["code"], "bad_approval")
        self.assertEqual(self.send(b, 1)["code"], "unknown_batch")
        self.assertEqual(self.backend.done, [])

    def test_bad_registrations(self):
        b, m = self.make(rows=(1,))
        self.assertEqual(self.register(b, [], token="0" * 64, expires=int(time.time()) + 60)
                         ["code"], "empty_batch")
        dup = m + m
        tok = approvals.sign_batch(self.key, b["batch_id"], approvals.manifest_hash(dup),
                                   bt.approval_expiry(m))
        self.assertEqual(self.register(b, m, token=tok, rows=dup)["code"], "duplicate_rows")
        self.assertEqual(self.register(b, m, expires=int(time.time()) - 5)["code"],
                         "approval_expired")
        self.assertEqual(self.register(b, m, expires=int(time.time()) + 500 * 86400)["code"],
                         "approval_window_invalid")
        self.host.handle_control("batch_register", {"batch_id": "x"})
        self.assertFalse(self.control.sent[-1][1]["ok"])

    def test_content_must_match_row(self):
        b, m = self.make(rows=(0, 1))
        self.register(b, m)
        r1 = b["rows"][1]["args"]
        self.assertEqual(self.send(b, 1, {**r1, "to": "otro@example.com"})["code"], "hash_mismatch")
        self.assertEqual(self.send(b, 1, {**r1, "body": "Otro texto"})["code"], "hash_mismatch")
        # El contenido de la fila 1 no vale para la fila 0.
        self.assertEqual(self.send(b, 0, r1)["code"], "hash_mismatch")
        self.host.handle_control("batch_send", {"batch_id": b["batch_id"], "row": 9,
                                                "operation": "gmail.send", "args": r1})
        self.assertEqual(self.control.sent[-1][1]["code"], "row_not_in_batch")
        self.assertEqual(self.backend.done, [])

    def test_rules_from_current_policy(self):
        b, m = self.make(rows=(1,))
        self.register(b, m)
        self.set_policy(mode="draft")
        self.assertEqual(self.send(b, 1)["code"], "send_disabled")
        self.set_policy(mode="draft", batches={"send_in_draft_mode": True})
        self.set_policy(mode="approve_send", paused=True)
        self.assertEqual(self.send(b, 1)["code"], "sending_paused")
        self.set_policy(mode="draft", batches={"send_in_draft_mode": True})
        self.assertEqual(self.send(b, 1)["code"], "recorded")

    def test_drafts_ignore_send_mode(self):
        self.set_policy(mode="draft")
        b, m = self.make(out="draft", rows=(1,))
        self.register(b, m)
        self.assertEqual(self.send(b, 1)["code"], "recorded")
        self.assertEqual(self.backend.done[0][0], "gmail.create_draft")

    def test_limit_does_not_consume_row(self):
        self.set_policy(mode="approve_send", max_per_hour=1)
        b, m = self.make(rows=(0, 1))
        self.register(b, m)
        self.assertEqual(self.send(b, 1)["code"], "recorded")
        self.assertEqual(self.send(b, 0)["code"], "hourly_send_limit")
        self.set_policy(mode="approve_send", max_per_hour=5)
        self.assertEqual(self.send(b, 0)["code"], "recorded")   # la fila seguía viva

    def test_warnings_need_review(self):
        table = {**TABLE, "rows": [["ana@example.com", "[TU NOMBRE]", ""]]}
        b = bt.prepare(table, {"email": 0}, "Hola", "Hola {Nombre}", "send", policy(), now=NOW)
        self.assertEqual(bt.manifest(b, {0}, set(), now=time.time(), margin=0), [])
        m = bt.manifest(b, {0}, {0}, now=time.time(), margin=0)
        self.assertTrue(m[0]["reviewed"])
        self.register(b, m)
        self.assertEqual(self.send(b, 0)["code"], "recorded")
        # Sin "reviewed" en la lista firmada, el conector no la deja salir.
        b2 = bt.prepare(table, {"email": 0}, "Hola", "Hola {Nombre}", "send", policy(), now=NOW)
        m2 = [{**m[0], "reviewed": False}]
        self.register(b2, m2)
        self.assertEqual(self.send(b2, 0)["code"], "warnings_need_review")

    def test_drafts_daily_limit_is_optional(self):
        def drafts(rows):
            b, m = self.make(out="draft", rows=rows)
            self.register(b, m)
            return [self.send(b, r)["code"] for r in rows]
        self.set_policy(mode="draft")
        self.assertEqual(drafts((0, 1)), ["recorded", "recorded"])     # por defecto no cuentan
        data = json.loads(self.data.policy_file.read_text(encoding="utf-8"))
        data["operations"]["gmail.create_draft"]["max_per_day"] = 1
        data["batches"]["drafts_use_daily_limit"] = True
        self.data.policy_file.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(drafts((0, 1)), ["recorded", "daily_send_limit"])

    def test_too_early(self):
        b, m = self.make(rows=(1,), not_before=int(time.time()) + 3600)
        self.register(b, m)
        self.assertEqual(self.send(b, 1)["code"], "too_early")
        self.assertEqual(self.backend.done, [])

    def test_cancel(self):
        b, m = self.make(rows=(1,))
        self.register(b, m)
        self.host.handle_control("batch_cancel", {"batch_id": b["batch_id"]})
        self.assertEqual(self.send(b, 1)["code"], "unknown_batch")

    def test_audit_without_content(self):
        b, m = self.make(rows=(1,))
        self.register(b, m)
        self.send(b, 1)
        text = (self.data.audit_dir / "connector.jsonl").read_text(encoding="utf-8")
        self.assertIn("batch_row_finished", text)
        for secret in ("luis@example.com", "Luis", "Hola"):
            self.assertNotIn(secret, text)

    def test_send_rule(self):
        s = {**permissions.SENDING_DEFAULTS, "mode": "approve_send"}
        bd = dict(permissions.BATCH_DEFAULTS)
        self.assertIsNone(batch_send_rule("gmail.send", s, bd, [], False))
        self.assertEqual(batch_send_rule("gmail.send", s, bd, ["x"], False), "warnings_need_review")
        self.assertEqual(batch_send_rule("gmail.create_draft", s, bd, ["x"], False),
                         "warnings_need_review")
        self.assertEqual(batch_send_rule("gmail.send", {**s, "mode": "draft"}, bd, [], False),
                         "send_disabled")
        self.assertIsNone(batch_send_rule("gmail.create_draft", {**s, "mode": "draft"}, bd, [],
                                          False))


# ------------------------------------------------------------------ programador
class FakeConnector:
    """Responde a batch_send con los códigos que se le indiquen por fila."""

    def __init__(self, replies=None, silent=()):
        self.replies = replies or {}
        self.silent = set(silent)
        self.runner = None
        self.calls = []

    def send(self, msg_type, body):
        self.calls.append((msg_type, body))
        if msg_type == "batch_send":
            row = body["row"]
            if row in self.silent:
                return
            codes = self.replies.get(row, ["sent"])
            code = codes.pop(0) if len(codes) > 1 else codes[0]
            threading.Thread(target=self.runner.on_result, args=(
                {"batch_id": body["batch_id"], "row": row, "ok": code == "sent",
                 "code": code},), daemon=True).start()


SETTINGS = dict(permissions.BATCH_DEFAULTS)


def make_runner(n=3, replies=None, silent=(), settings=None, not_before=0):
    batch = {"batch_id": "a" * 32, "operation": "gmail.send",
             "rows": [{"row": i, "args": {"to": f"x{i}@example.com"}} for i in range(n)]}
    manifest = [{"row": i, "sha256": "b" * 64, "not_before": not_before, "reviewed": False}
                for i in range(n)]
    fake = FakeConnector(replies, silent)
    runner = br.BatchRunner(batch, manifest, fake.send, FakeAudit(),
                            {**SETTINGS, **(settings or {})})
    fake.runner = runner
    return runner, fake


def wait_until(pred, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.02)
    return False


class RunnerTests(unittest.TestCase):
    def test_sends_all_in_order_then_done(self):
        r, fake = make_runner()
        r.on_registered({"ok": True})
        self.assertTrue(wait_until(lambda: r.state == "done"))
        rows = [b["row"] for t, b in fake.calls if t == "batch_send"]
        self.assertEqual(rows, [0, 1, 2])
        self.assertEqual(r.snapshot()["counts"], {"sent": 3})

    def test_refused_registration_does_nothing(self):
        r, fake = make_runner()
        r.on_registered({"ok": False, "code": "bad_approval"})
        time.sleep(0.2)
        self.assertEqual((r.state, fake.calls), ("refused", []))

    def test_waits_for_time(self):
        r, fake = make_runner(n=1, not_before=time.time() + 0.6)
        r.on_registered({"ok": True})
        time.sleep(0.3)
        self.assertEqual(fake.calls, [])
        self.assertTrue(wait_until(lambda: r.state == "done"))

    def test_pause_resume_cancel(self):
        r, fake = make_runner(n=2, not_before=time.time() + 0.5)
        r.on_registered({"ok": True})
        r.pause()
        time.sleep(0.8)
        self.assertEqual(fake.calls, [])
        r.resume()
        self.assertTrue(wait_until(lambda: r.state == "done"))
        r2, fake2 = make_runner(n=2, not_before=time.time() + 5)
        r2.on_registered({"ok": True})
        r2.cancel()
        self.assertEqual(r2.snapshot()["counts"], {"cancelled": 2})
        self.assertEqual(fake2.calls[-1][0], "batch_cancel")

    def test_limit_wait_or_skip(self):
        r, fake = make_runner(n=2, replies={0: ["daily_send_limit", "sent"]})
        old = br.LIMIT_RETRY_SECONDS
        br.LIMIT_RETRY_SECONDS = 0.3
        try:
            r.on_registered({"ok": True})
            self.assertTrue(wait_until(lambda: r.state == "done"))
        finally:
            br.LIMIT_RETRY_SECONDS = old
        self.assertEqual(r.snapshot()["counts"], {"sent": 2})
        r2, _ = make_runner(n=2, replies={0: ["daily_send_limit"]},
                            settings={"over_limit": "skip"})
        r2.on_registered({"ok": True})
        self.assertTrue(wait_until(lambda: r2.state == "done"))
        self.assertEqual(r2.snapshot()["counts"], {"skipped": 1, "sent": 1})

    def test_google_limit_pauses_at_once(self):
        r, fake = make_runner(n=3, replies={0: ["gmail_rate_limited"]})
        r.on_registered({"ok": True})
        self.assertTrue(wait_until(lambda: r.state == "paused"))
        self.assertEqual(r.pause_reason, "google_limit")
        self.assertEqual(len([c for c in fake.calls if c[0] == "batch_send"]), 1)

    def test_failures_pause_after_n(self):
        r, fake = make_runner(n=5, replies={i: ["gmail_error"] for i in range(5)},
                              settings={"pause_after_failures": 2})
        r.on_registered({"ok": True})
        self.assertTrue(wait_until(lambda: r.state == "paused"))
        self.assertEqual(r.pause_reason, "too_many_failures")
        self.assertEqual(r.snapshot()["counts"], {"failed": 2, "queued": 3})

    def test_setting_problem_pauses_without_failing_row(self):
        r, _ = make_runner(n=2, replies={0: ["send_disabled"]})
        r.on_registered({"ok": True})
        self.assertTrue(wait_until(lambda: r.state == "paused"))
        self.assertEqual((r.pause_reason, r.rows[0]["status"]), ("send_disabled", "queued"))

    def test_no_answer_is_uncertain_never_retried(self):
        old = br.RESULT_TIMEOUT
        br.RESULT_TIMEOUT = 0.3
        try:
            r, fake = make_runner(n=2, silent={0})
            r.on_registered({"ok": True})
            self.assertTrue(wait_until(lambda: r.state == "paused"))
        finally:
            br.RESULT_TIMEOUT = old
        self.assertEqual(r.rows[0]["status"], "uncertain")
        r.resume()
        self.assertTrue(wait_until(lambda: r.state == "done"))
        self.assertEqual([b["row"] for t, b in fake.calls if t == "batch_send"], [0, 1])


# ------------------------------------------------------------------ Supervisor -> conector
class SupervisorToConnectorTests(ConnectorBatchTests):
    """approve_batch firma lo que el conector real acepta (sin lanzar procesos)."""

    def test_approve_batch_end_to_end(self):
        from core.supervisor import Supervisor
        sup = Supervisor(self.data)
        sup._approval_key = self.key
        sup.audit = FakeAudit()
        sup.conn_ctl = FakeControl()
        from core.batch_store import BatchStore
        sup.batch_store = BatchStore(self.data, key_prefix=f"test-{uuid.uuid4().hex[:12]}/b")
        self.addCleanup(lambda: [sup.batch_store.erase(i) for i in sup.batch_store.ids()])
        b = sup.prepare_batch(TABLE, {"email": 0}, "Hola {Nombre}", "Hola", "send")
        runner = sup.approve_batch(b, include={0, 1, 2, 3}, reviewed=set())
        t, body = sup.conn_ctl.sent[-1]
        self.assertEqual(t, "batch_register")
        self.host.handle_control(t, body)
        self.assertEqual(self.control.sent[-1][1]["code"], "ok")
        self.assertEqual(sorted(runner.rows), [0, 1])
        events = [e for e, _ in sup.audit.events]
        self.assertIn("batch_prepared", events)
        self.assertIn("user_approved_batch", events)
        # Cambiar el contenido mostrado después de preparar: approve_batch lo detecta.
        b2 = sup.prepare_batch(TABLE, {"email": 0}, "Hola {Nombre}", "Hola", "send")
        b2["rows"][1]["args"] = {**b2["rows"][1]["args"], "body": "Otro"}
        with self.assertRaises(Exception):
            sup.approve_batch(b2, include={1}, reviewed=set())


if __name__ == "__main__":
    unittest.main()
