"""Aprobaciones, registro de auditoría y redacción de secretos (prueba 9 unitaria)."""
import json
import secrets
import shutil
import time
import unittest
import uuid

from core import approvals, secrets_store
from core.audit_log import AuditLog, verify_file
from core.redaction import REDACTED, REGISTRY, redact, redact_obj
from tests.support import new_data_paths


class ApprovalTests(unittest.TestCase):
    def setUp(self):
        self.key = secrets.token_bytes(32)
        self.pid = secrets.token_hex(16)
        self.sha = "a" * 64
        self.exp = int(time.time()) + 300

    def test_valid(self):
        tok = approvals.sign(self.key, self.pid, self.sha, self.exp)
        self.assertTrue(approvals.verify(self.key, self.pid, self.sha, self.exp, tok))

    def test_any_change_invalidates(self):
        tok = approvals.sign(self.key, self.pid, self.sha, self.exp)
        self.assertFalse(approvals.verify(self.key, secrets.token_hex(16), self.sha, self.exp, tok))
        self.assertFalse(approvals.verify(self.key, self.pid, "b" * 64, self.exp, tok))
        self.assertFalse(approvals.verify(self.key, self.pid, self.sha, self.exp + 1, tok))
        self.assertFalse(approvals.verify(secrets.token_bytes(32), self.pid, self.sha, self.exp, tok))
        self.assertFalse(approvals.verify(self.key, self.pid, self.sha, self.exp, "0" * 64))

    def test_used_approvals_persist(self):
        data = new_data_paths()
        try:
            path = data.root / "used.json"
            used = approvals.UsedApprovals(path)
            self.assertTrue(used.consume(self.pid, self.exp))
            self.assertFalse(used.consume(self.pid, self.exp))
            # Un proceso nuevo (reinicio del conector) recuerda lo consumido.
            self.assertFalse(approvals.UsedApprovals(path).consume(self.pid, self.exp))
            path.write_text("{corrupto", encoding="utf-8")
            with self.assertRaises(RuntimeError):
                approvals.UsedApprovals(path)
        finally:
            shutil.rmtree(data.root, ignore_errors=True)


class RedactionTests(unittest.TestCase):
    def test_patterns(self):
        samples = ["sk-proj-" + "a1B2" * 10, "nvapi-" + "x" * 40, "ya29." + "y" * 40,
                   "1//0g" + "z" * 40, "GOCSPX-" + "q" * 20, "AIza" + "k" * 35,
                   "Bearer abcdefghijklmnop", "api_key=supersecreto123",
                   '"password": "hunter22"', "eyJhbGciOiJIUzI1.eyJzdWIiOiIxMjM0.SflKxwRJSMeKKF2QT4"]
        for s in samples:
            with self.subTest(s=s[:12]):
                out = redact(f"texto {s} fin")
                self.assertIn(REDACTED, out)
                self.assertNotIn(s, out)

    def test_registered_secret(self):
        value = "canario-" + secrets.token_hex(8)
        REGISTRY.register(value)
        self.assertNotIn(value, redact(f"error con {value}"))
        self.assertNotIn(value, json.dumps(redact_obj({"x": [value], value: 1})))


class AuditLogTests(unittest.TestCase):
    def setUp(self):
        self.data = new_data_paths()
        self.data.audit_dir.mkdir(parents=True)
        self.key_name = f"test-{uuid.uuid4().hex[:12]}/audit-key"
        self.path = self.data.audit_dir / "t.jsonl"

    def tearDown(self):
        secrets_store.delete(f"audit-anchor/{self.key_name}/t")
        secrets_store.delete(self.key_name)
        shutil.rmtree(self.data.root, ignore_errors=True)

    def open(self):
        return AuditLog.open(self.path, "t", self.key_name)

    def anchor(self):
        raw = secrets_store.get(f"audit-anchor/{self.key_name}/t")
        return json.loads(raw) if raw else None

    def key(self):
        return secrets_store.get(self.key_name)

    def write_some(self, n=5):
        log = self.open()
        for i in range(n):
            log.write("evento", i=i)
        return log

    def test_chain_valid_and_continues(self):
        self.write_some(3)
        self.write_some(2)  # reapertura: continúa la cadena
        res = verify_file(self.path, self.key(), self.anchor())
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["count"], 5)

    def test_modified_entry_detected(self):
        self.write_some()
        lines = self.path.read_text(encoding="utf-8").splitlines()
        rec = json.loads(lines[2])
        rec["data"]["i"] = 99
        lines[2] = json.dumps(rec, sort_keys=True)
        self.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.assertFalse(verify_file(self.path, self.key(), self.anchor())["ok"])

    def test_deleted_middle_entry_detected(self):
        self.write_some()
        lines = self.path.read_text(encoding="utf-8").splitlines()
        del lines[2]
        self.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.assertFalse(verify_file(self.path, self.key(), self.anchor())["ok"])

    def test_truncated_tail_detected_by_anchor(self):
        self.write_some()
        lines = self.path.read_text(encoding="utf-8").splitlines()
        self.path.write_text("\n".join(lines[:-2]) + "\n", encoding="utf-8")
        res = verify_file(self.path, self.key(), self.anchor())
        self.assertFalse(res["ok"])
        self.assertIn("ancla", res["error"])

    def test_forged_entry_without_key_detected(self):
        self.write_some()
        lines = self.path.read_text(encoding="utf-8").splitlines()
        last = json.loads(lines[-1])
        forged = {"seq": last["seq"] + 1, "ts": last["ts"], "event": "user_approved",
                  "data": {}, "prev": last["mac"], "mac": "f" * 64}
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(forged) + "\n")
        self.assertFalse(verify_file(self.path, self.key(), None)["ok"])

    def test_damaged_chain_preserved_and_flagged(self):
        self.write_some()
        self.path.unlink()
        log = self.open()
        self.assertIsNotNone(log.damaged)
        log.write("audit_chain_broken", reason=log.damaged)
        self.assertTrue(verify_file(self.path, self.key(), self.anchor())["ok"])

    def test_secrets_never_written(self):
        secret = "sk-" + secrets.token_hex(24)
        canary = "canario-" + secrets.token_hex(8)
        REGISTRY.register(canary)
        log = self.open()
        log.write("error", detail=f"fallo con {secret}", extra={"k": canary}, items=[canary])
        text = self.path.read_text(encoding="utf-8")
        self.assertNotIn(secret, text)
        self.assertNotIn(canary, text)
        self.assertNotIn(self.key().hex(), text)


if __name__ == "__main__":
    unittest.main()
