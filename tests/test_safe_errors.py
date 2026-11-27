"""Fase 5, paso 5: los registros de stderr no guardan contenido."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import types
import unittest

from common import safe_errors
from core.paths import CODE_ROOT
from core.security_bridge import Bridge
from core.validation import ValidationError
from tests.support import new_data_paths

SECRET_TEXT = "cliente@example.com Presupuesto de parquet"


def _raise(exc):
    raise exc


class DescribeTests(unittest.TestCase):
    def test_message_is_never_written(self):
        for exc in (KeyError(SECRET_TEXT), ValueError(SECRET_TEXT),
                    ValidationError("recipient_not_in_task", SECRET_TEXT)):
            with self.subTest(type(exc).__name__):
                try:
                    _raise(exc)
                except Exception as e:  # noqa: BLE001
                    line = safe_errors.describe(type(e), e, e.__traceback__)
                self.assertNotIn("cliente", line)
                self.assertNotIn("parquet", line)
                self.assertIn(type(exc).__name__, line)
                self.assertIn("test_safe_errors.py:", line)
                self.assertTrue(safe_errors.SAFE_LINE.fullmatch(line.rstrip("\n")), line)

    def test_stable_code_is_kept(self):
        e = ValidationError("recipient_not_in_task", "$.args.to")
        self.assertIn("(recipient_not_in_task)", safe_errors.describe(type(e), e, None))

    def test_uncaught_in_child_process(self):
        code = ("import sys; sys.path.insert(0, r'%s'); from common import safe_errors; "
                "safe_errors.install(); import threading; "
                "t = threading.Thread(target=lambda: {}[%r]); t.start(); t.join(); "
                "raise ValueError(%r)") % (CODE_ROOT, SECRET_TEXT, SECRET_TEXT)
        res = subprocess.run([sys.executable, "-I", "-B", "-c", code], capture_output=True,
                             text=True, timeout=60)
        self.assertNotEqual(res.returncode, 0)
        self.assertNotIn("cliente", res.stderr)
        self.assertIn("KeyError", res.stderr)
        self.assertIn("ValueError", res.stderr)


class WorkerStderrTests(unittest.TestCase):
    def test_only_safe_lines_are_logged(self):
        data = new_data_paths()
        data.logs_dir.mkdir(parents=True, exist_ok=True)
        self.addCleanup(shutil.rmtree, data.root, True)
        bridge = Bridge.__new__(Bridge)
        bridge.data = types.SimpleNamespace(logs_dir=data.logs_dir)
        r, w = os.pipe()
        safe = safe_errors.describe(KeyError, KeyError(SECRET_TEXT), None)
        payload = (f"Traceback: {SECRET_TEXT}\n{safe}" + "x" * 9000 + "\n").encode()
        t = threading.Thread(target=bridge._drain_stderr, args=(r, 3))
        t.start()
        os.write(w, payload)
        os.close(w)
        t.join(10)
        log = (data.logs_dir / "worker-stderr.log").read_text(encoding="utf-8")
        self.assertNotIn("cliente", log)
        self.assertIn("[gen 3] [automato] KeyError", log)
        self.assertIn("bytes de salida no registrados", log)


if __name__ == "__main__":
    unittest.main()
