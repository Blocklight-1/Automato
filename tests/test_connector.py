"""El conector se defiende solo (pruebas 8 y 11, defensa en profundidad).

Aquí la prueba actúa como un Security Bridge COMPROMETIDO que habla directamente
con el proceso conector real. Aunque el Bridge cayera, el conector no ejecuta
nada sin una aprobación humana válida para ese contenido exacto.
"""
import msvcrt
import os
import secrets
import shutil
import subprocess
import sys
import time
import unittest
import uuid

from common.ipc import Channel
from core import approvals, paths, permissions, secrets_store, winsec
from tests.support import RECORDING_CONNECTOR, new_data_paths, valid_args


class CompromisedBridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = new_data_paths()
        for d in cls.data.all_dirs():
            d.mkdir(parents=True, exist_ok=True)
        cls.key_name = f"test-{uuid.uuid4().hex[:12]}/audit-key"
        cls.approval_key = secrets.token_bytes(32)
        to_conn_r, to_conn_w = os.pipe()
        from_conn_r, from_conn_w = os.pipe()
        hr = msvcrt.get_osfhandle(to_conn_r)
        hw = msvcrt.get_osfhandle(from_conn_w)
        for h in (hr, hw):
            winsec.make_inheritable(h)
        si = subprocess.STARTUPINFO()
        si.lpAttributeList = {"handle_list": [hr, hw]}
        cls.proc = subprocess.Popen(
            [sys.executable, "-I", "-B", str(RECORDING_CONNECTOR), "--data-root", str(cls.data.root),
             "--audit-key", cls.key_name, "--bridge-read", str(hr), "--bridge-write", str(hw)],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            close_fds=True, startupinfo=si, env=winsec.sanitized_env(), cwd=str(paths.CODE_ROOT))
        os.close(to_conn_r)
        os.close(from_conn_w)
        Channel(-1, cls.proc.stdin.fileno(), max_in=0, max_out=4096).send(
            "init", {"approval_key": cls.approval_key.hex()})
        cls.proc.stdin.close()
        cls.ch = Channel(from_conn_r, to_conn_w, max_in=1 << 17, max_out=1 << 20)
        t, body = cls.ch.recv()
        assert t == "hello", t

    @classmethod
    def tearDownClass(cls):
        cls.proc.kill()
        cls.proc.wait()
        for chain in ("connector",):
            secrets_store.delete(f"audit-anchor/{cls.key_name}/{chain}")
        secrets_store.delete(cls.key_name)
        shutil.rmtree(cls.data.root, ignore_errors=True)

    def recorded(self):
        p = self.data.connector_dir / "recorded.jsonl"
        return p.read_text(encoding="utf-8").splitlines() if p.exists() else []

    def execute(self, *, args=None, operation="gmail.create_draft", key=None, sha=None,
                expires=None, pid=None, token=None, extra=None):
        args = valid_args() if args is None else args
        pid = pid or secrets.token_hex(16)
        expires = expires if expires is not None else int(time.time()) + 300
        sha = sha or permissions.content_hash({"operation": operation, "args": args})
        token = token or approvals.sign(key or self.approval_key, pid, sha, expires)
        body = {"proposal_id": pid, "operation": operation, "args": args, "sha256": sha,
                "expires": expires, "token": token}
        if extra:
            body.update(extra)
        self.ch.send("execute", body)
        t, res = self.ch.recv()
        self.assertEqual(t, "exec_result")
        return res, body

    def test_forged_and_invalid_approvals(self):
        before = len(self.recorded())
        original = valid_args()
        good_sha = permissions.content_hash({"operation": "gmail.create_draft", "args": original})
        cases = {
            "bad_approval": dict(key=secrets.token_bytes(32)),
            "hash_mismatch": dict(args=valid_args(to="espia@evil.com"), sha=good_sha),
            "approval_expired": dict(expires=int(time.time()) - 5),
            "approval_window_invalid": dict(expires=int(time.time()) + 86400),
            "operation_not_supported": dict(operation="gmail.send_draft"),
            "not_canonical": dict(args=valid_args(body="linea1\r\nlinea2")),
            "invalid_content:code_detected:shell": dict(args=valid_args(body="powershell -c x")),
            "invalid_content:unexpected_field": dict(args=valid_args(bcc="x@evil.com")),
            "bad_message:unexpected_field": dict(extra={"force": True}),
            "bad_message:bad_format": dict(token="zz" * 32),
        }
        for code, kw in cases.items():
            with self.subTest(code=code):
                res, _ = self.execute(**kw)
                self.assertFalse(res["ok"])
                self.assertEqual(res["code"], code)
        self.assertEqual(len(self.recorded()), before, "el conector ejecutó algo no aprobado")

    def test_valid_once_then_replay_refused(self):
        before = len(self.recorded())
        res, body = self.execute()
        self.assertEqual((res["ok"], res["code"]), (True, "recorded"))
        self.ch.send("execute", body)
        _, res2 = self.ch.recv()
        self.assertEqual((res2["ok"], res2["code"]), (False, "replay"))
        self.assertEqual(len(self.recorded()), before + 1)


if __name__ == "__main__":
    unittest.main()
