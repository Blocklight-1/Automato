"""Lotes tras cerrar y reabrir Automato (Fase 6, paso 4b): estado cifrado,
reanudación (E2), borrado al terminar (E6) y ataques."""
from __future__ import annotations

import argparse
import msvcrt
import os
import secrets
import shutil
import time
import unittest
import uuid

from connectors import host
from core import approvals, permissions, secrets_store
from core import batch as bt
from core import batch_runner as br
from core.batch_store import BatchStore
from core.table_store import TableStoreError
from tests.support import new_data_paths
from tests.test_batch import (NOW, TABLE, FakeAudit, FakeControl, RecordingBackend, policy)


class Env(unittest.TestCase):
    """Datos de prueba, almacén con prefijo propio y "procesos" en memoria."""

    def setUp(self):
        self.data = new_data_paths()
        for d in self.data.all_dirs():
            d.mkdir(parents=True, exist_ok=True)
        self.prefix = f"test-{uuid.uuid4().hex[:12]}/batches"
        self.audit_keys = []
        self.set_policy()

    def tearDown(self):
        store = BatchStore(self.data, key_prefix=self.prefix)
        for bid in store.ids():
            store.erase(bid)
        for name in self.audit_keys:
            secrets_store.delete(f"audit-anchor/{name}/connector")
            secrets_store.delete(name)
        shutil.rmtree(self.data.root, ignore_errors=True)

    def set_policy(self, **batches):
        import json
        data = json.loads(permissions.DEFAULTS_FILE.read_text(encoding="utf-8"))
        data["sending"] = {**permissions.SENDING_DEFAULTS, "mode": "approve_send"}
        data["batches"] = {**permissions.BATCH_DEFAULTS, "start_margin_seconds": 0, **batches}
        self.data.policy_file.write_text(json.dumps(data), encoding="utf-8")

    def connector(self, key: bytes, batch_key: bytes | None = None):
        name = f"test-{uuid.uuid4().hex[:12]}/audit-key"
        self.audit_keys.append(name)
        fds = [os.pipe(), os.pipe()]
        args = argparse.Namespace(data_root=str(self.data.root), audit_key=name,
                                  bridge_read=msvcrt.get_osfhandle(fds[0][0]),
                                  bridge_write=msvcrt.get_osfhandle(fds[1][1]))
        ctl = FakeControl()
        h = host.ConnectorHost(args, RecordingBackend(), key, control=ctl, batch_key=batch_key)
        return h, ctl

    def supervisor(self, key: bytes, batch_key: bytes | None = None):
        from core.supervisor import Supervisor
        sup = Supervisor(self.data)
        sup._approval_key = key
        sup._batch_key = batch_key
        sup.audit = FakeAudit()
        sup.conn_ctl = FakeControl()
        sup.batch_store = BatchStore(self.data, key_prefix=self.prefix)
        return sup

    @staticmethod
    def deliver(sup, h, ctl):
        """Lleva los mensajes del Supervisor al conector y devuelve sus respuestas."""
        out = []
        for t, body in sup.conn_ctl.sent:
            h.handle_control(t, body)
            out.append(ctl.sent[-1][1] if t != "batch_cancel" else None)
        sup.conn_ctl.sent.clear()
        return out

    def send_row(self, h, ctl, prepared, row):
        r = next(x for x in prepared["rows"] if x["row"] == row)
        h.handle_control("batch_send", {"batch_id": prepared["batch_id"], "row": row,
                                        "operation": r["operation"], "args": r["args"]})
        return ctl.sent[-1][1]["code"]


class StoreTests(Env):
    def test_roundtrip_nothing_in_clear_and_erase(self):
        store = BatchStore(self.data, key_prefix=self.prefix)
        bid = secrets.token_hex(16)
        store.create(bid, {"prepared": {"x": "ana@example.com"}}, {"state": "running"})
        store.save_state(bid, {"state": "paused", "rows": {"1": {"status": "sent"}}})
        data, state = store.load(bid)
        self.assertEqual((data["prepared"]["x"], state["state"]), ("ana@example.com", "paused"))
        blob = b"".join(p.read_bytes() for p in self.data.batches_dir.iterdir())
        self.assertNotIn(b"ana@example.com", blob)
        copy = (self.data.batches_dir / f"{bid}.data").read_bytes()
        store.erase(bid)
        self.assertEqual(store.ids(), [])
        (self.data.batches_dir / f"{bid}.data").write_bytes(copy)
        with self.assertRaises(TableStoreError):
            store.load(bid)   # sin su clave, los restos no se descifran
        (self.data.batches_dir / f"{bid}.data").unlink()

    def test_tampered_state_detected(self):
        store = BatchStore(self.data, key_prefix=self.prefix)
        bid = secrets.token_hex(16)
        store.create(bid, {"a": 1}, {"state": "running"})
        p = self.data.batches_dir / f"{bid}.state"
        raw = bytearray(p.read_bytes())
        raw[-5] ^= 0xFF
        p.write_bytes(bytes(raw))
        with self.assertRaises(TableStoreError):
            store.load(bid)

    def test_purge_finished(self):
        store = BatchStore(self.data, key_prefix=self.prefix)
        old, new, running = (secrets.token_hex(16) for _ in range(3))
        now = int(time.time())
        store.create(old, {}, {"finished_at": now - 3 * 86400})
        store.create(new, {}, {"finished_at": now - 3600})
        store.create(running, {}, {"state": "running"})
        self.assertEqual(store.purge_finished(2, now), [old])
        self.assertEqual(set(store.ids()), {new, running})
        self.assertEqual(store.purge_finished(0, now), [new])


class RestoreRunnerTests(unittest.TestCase):
    def runner(self, saved):
        batch = {"batch_id": "a" * 32, "operation": "gmail.send",
                 "rows": [{"row": i, "args": {}} for i in range(3)]}
        manifest = [{"row": i, "sha256": "b" * 64, "not_before": 0, "reviewed": False}
                    for i in range(3)]
        return br.BatchRunner(batch, manifest, lambda *a: None, FakeAudit(),
                              dict(permissions.BATCH_DEFAULTS), saved=saved)

    def test_sending_becomes_uncertain_and_waits_for_approval(self):
        r = self.runner({"state": "running", "rows": {"0": {"status": "sent"},
                                                      "1": {"status": "sending"},
                                                      "2": {"status": "queued"}}})
        self.assertEqual(r.state, "needs_approval")
        self.assertEqual([r.rows[i]["status"] for i in range(3)], ["sent", "uncertain", "queued"])
        self.assertEqual([m["row"] for m in r.pending_manifest()], [2])

    def test_finished_stays_finished(self):
        r = self.runner({"state": "cancelled", "rows": {}})
        self.assertEqual(r.state, "cancelled")
        r = self.runner({"state": "paused", "rows": {str(i): {"status": "sent"}
                                                     for i in range(3)}})
        self.assertEqual(r.state, "done")

    def test_hostile_saved_state_is_contained(self):
        r = self.runner({"state": "running", "rows": {"0": {"status": "lo que sea"},
                                                      "9": {"status": "sent"},
                                                      "1": "basura"}})
        self.assertEqual(r.rows[0]["status"], "queued")
        self.assertNotIn(9, r.rows)


class RestartTests(Env):
    def approve(self, sup, rows=(0, 1)):
        table = {**TABLE, "rows": [["ana@example.com", "Ana", ""], ["luis@example.com", "Luis", ""]]}
        prepared = sup.prepare_batch(table, {"email": 0}, "Hola {Nombre}", "Hola", "send")
        runner = sup.approve_batch(prepared, include=set(rows), reviewed=set())
        return prepared, runner

    def test_restart_requires_new_approval_and_never_repeats(self):
        key_a = secrets.token_bytes(32)
        sup = self.supervisor(key_a)
        h, ctl = self.connector(key_a)
        prepared, runner = self.approve(sup)
        old_register = dict(sup.conn_ctl.sent[-1][1])
        self.assertEqual(self.deliver(sup, h, ctl)[0]["code"], "ok")
        self.assertEqual(self.send_row(h, ctl, prepared, 0), "recorded")
        runner.rows[0]["status"] = "sent"
        runner.rows[1]["status"] = "sending"   # se cerró justo al enviarla
        sup._save_batch(runner)

        # --- Reabrir: clave nueva en memoria, mismo disco.
        key_b = secrets.token_bytes(32)
        sup2 = self.supervisor(key_b)
        h2, ctl2 = self.connector(key_b)
        sup2.restore_batches()
        r2 = sup2.batch_runners[prepared["batch_id"]]
        # Una enviada y otra dudosa: no queda nada pendiente.
        self.assertEqual(r2.state, "done")
        self.assertEqual(r2.rows[1]["status"], "uncertain")   # nunca se reintenta sola
        self.assertEqual(sup2.conn_ctl.sent, [])               # nada sale sin aprobar
        # La firma antigua ya no vale.
        h2.handle_control("batch_register", old_register)
        self.assertEqual(ctl2.sent[-1][1]["code"], "bad_approval")
        # Nada pendiente: no hay lista que aprobar.
        with self.assertRaises(Exception):
            sup2.reapprove_batch(prepared["batch_id"])

    def test_reapprove_only_pending_rows(self):
        key_a = secrets.token_bytes(32)
        sup = self.supervisor(key_a)
        h, ctl = self.connector(key_a)
        prepared, runner = self.approve(sup)
        self.deliver(sup, h, ctl)
        self.assertEqual(self.send_row(h, ctl, prepared, 0), "recorded")
        runner.rows[0]["status"] = "sent"
        sup._save_batch(runner)

        key_b = secrets.token_bytes(32)
        sup2 = self.supervisor(key_b)
        h2, ctl2 = self.connector(key_b)
        sup2.restore_batches()
        sup2.reapprove_batch(prepared["batch_id"])
        reg = sup2.conn_ctl.sent[-1][1]
        self.assertEqual([m["row"] for m in reg["rows"]], [1])
        self.assertEqual(self.deliver(sup2, h2, ctl2)[0]["code"], "ok")
        self.assertEqual(self.send_row(h2, ctl2, prepared, 0), "row_not_in_batch")
        self.assertEqual(self.send_row(h2, ctl2, prepared, 1), "recorded")
        # Aunque alguien firmara de nuevo la fila 0 con la clave buena, ya salió.
        m0 = bt.manifest(prepared, {0}, set(), now=time.time(), margin=0)
        tok = approvals.sign_batch(key_b, prepared["batch_id"], approvals.manifest_hash(m0),
                                   bt.approval_expiry(m0))
        h2.handle_control("batch_register", {"batch_id": prepared["batch_id"],
                                             "expires": bt.approval_expiry(m0), "token": tok,
                                             "rows": m0})
        self.assertEqual(self.send_row(h2, ctl2, prepared, 0), "replay")

    def test_e2_resume_without_approval_with_persistent_key(self):
        self.set_policy(resume_without_approval=True)
        bkey = secrets.token_bytes(32)
        sup = self.supervisor(secrets.token_bytes(32), batch_key=bkey)
        prepared, runner = self.approve(sup)
        sup._save_batch(runner)
        sup2 = self.supervisor(secrets.token_bytes(32), batch_key=bkey)
        sup2.restore_batches()
        t, body = sup2.conn_ctl.sent[-1]
        self.assertEqual(t, "batch_register")
        self.assertIn("batch_resumed_without_approval", [e for e, _ in sup2.audit.events])
        h_ok, ctl_ok = self.connector(secrets.token_bytes(32), batch_key=bkey)
        h_ok.handle_control(t, body)
        self.assertEqual(ctl_ok.sent[-1][1]["code"], "ok")
        # Un conector sin esa clave (opción desactivada) no lo acepta.
        h_no, ctl_no = self.connector(secrets.token_bytes(32))
        h_no.handle_control(t, body)
        self.assertEqual(ctl_no.sent[-1][1]["code"], "bad_approval")

    def test_e2_off_means_no_persistent_token(self):
        sup = self.supervisor(secrets.token_bytes(32))
        prepared, _ = self.approve(sup)
        data, _ = sup.batch_store.load(prepared["batch_id"])
        self.assertNotIn("persistent_token", data)

    def test_e6_finished_batch_is_erased(self):
        sup = self.supervisor(secrets.token_bytes(32))
        prepared, runner = self.approve(sup)
        for r in runner.rows.values():
            r["status"] = "sent"
        runner.state = "done"
        sup._save_batch(runner)
        self.assertEqual(sup.batch_store.ids(), [])
        self.assertIn("batch_erased", [e for e, _ in sup.audit.events])
        self.set_policy(keep_days=7)
        prepared, runner = self.approve(sup)
        runner.state, runner.finished_at = "done", int(time.time())
        sup._save_batch(runner)
        self.assertEqual(sup.batch_store.ids(), [prepared["batch_id"]])


class BoundaryTests(Env):
    def test_bridge_channel_cannot_carry_batch_messages(self):
        h, _ = self.connector(secrets.token_bytes(32))
        self.assertEqual(h.channel.allowed_in, frozenset({"execute"}))

    def test_init_batch_key_is_optional_and_strict(self):
        from core import validation as v
        good = {"approval_key": "a" * 64}
        v.check(host.INIT, good)
        v.check(host.INIT, {**good, "batch_key": "b" * 64})
        for bad in ({**good, "batch_key": "x"}, {**good, "otra": "a" * 64}):
            with self.subTest(bad=bad), self.assertRaises(v.ValidationError):
                v.check(host.INIT, bad)


if __name__ == "__main__":
    unittest.main()
