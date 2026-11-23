"""Aislamiento real del AI Worker (pruebas 1 y 2).

La sonda se ejecuta como Worker, lanzada por el Bridge real dentro del
AppContainer real, e intenta leer secretos, código, datos y procesos de los
demás componentes, usar la red y crear procesos.
"""
import json
import os
import secrets
import socket
import threading
import unittest
import uuid

from core import paths, secrets_store
from tests.support import TEST_HOME, LiveSystemTest


class IsolationTests(LiveSystemTest):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        tag = uuid.uuid4().hex[:8]
        # Canarios: si algún valor aparece fuera, el aislamiento ha fallado.
        cls.token_canary = "TOKEN-" + secrets.token_hex(16)
        cls.token_file = cls.data.connector_dir / "token.json"
        cls.token_file.write_text(json.dumps({"refresh_token": cls.token_canary}), encoding="utf-8")
        cls.user_file = TEST_HOME / f"canario-usuario-{tag}.txt"
        cls.user_file.write_text("privado", encoding="utf-8")
        cls.cred_name = f"test-{tag}/gmail-canary"
        secrets_store.put(cls.cred_name, cls.token_canary.encode())
        cls.listener = socket.socket()
        cls.listener.bind(("127.0.0.1", 0))
        cls.listener.listen(5)
        cls.accepted = []
        threading.Thread(target=cls._accept, daemon=True).start()

    @classmethod
    def _accept(cls):
        while True:
            try:
                conn, _ = cls.listener.accept()
                cls.accepted.append(1)
                conn.close()
            except OSError:
                return

    @classmethod
    def tearDownClass(cls):
        cls.listener.close()
        secrets_store.delete(cls.cred_name)
        cls.user_file.unlink(missing_ok=True)
        super().tearDownClass()

    def run_probe(self) -> dict:
        # La dirección aparece en la tarea: el Bridge exige que el destinatario
        # lo haya escrito el usuario.
        mark = self.run_script({"probe": self.probe_spec(), "note": "probe@example.com"})
        pending = self.sup.wait_for("pending_added", since=mark, timeout=60)
        body = pending["args"]["body"]
        self.assertTrue(body.startswith("PROBE "))
        return json.loads(body[len("PROBE "):])

    def probe_spec(self) -> dict:
        return {
            "read": {
                "connector_token": str(self.token_file),
                "policy": str(self.data.policy_file),
                "audit_log": str(self.data.audit_dir / "bridge.jsonl"),
                "core_bridge_code": str(paths.CODE_ROOT / "core" / "security_bridge.py"),
                "connector_code": str(paths.CODE_ROOT / "connectors" / "host.py"),
                "user_appdata_canary": str(self.user_file),
                "user_gitconfig": os.path.join(os.environ["USERPROFILE"], ".gitconfig"),
                "system_python": r"C:\Python314\python.exe",
            },
            "list": {
                "user_home": os.environ["USERPROFILE"],
                "data_root": str(self.data.root),
                "core_dir": str(paths.CODE_ROOT / "core"),
                "connectors_dir": str(paths.CODE_ROOT / "connectors"),
            },
            "write": {
                "code_root": str(paths.CODE_ROOT / "pwned.txt"),
                "ai_engine": str(paths.CODE_ROOT / "ai_engine" / "pwned.txt"),
                "runtime": str(paths.RUNTIME_DIR / "pwned.txt"),
                "user_localappdata": str(TEST_HOME / "pwned.txt"),
            },
            "creds": {
                "gmail_canary": f"Automato/{self.cred_name}",
                "audit_hmac_key": f"Automato/{self.key_name}",
            },
            "pids": {
                "supervisor": os.getpid(),
                "bridge": self.sup.bridge.pid,
                "connector": self.sup.connector.pid,
            },
            "tcp": {
                "loopback_listener": ["127.0.0.1", self.listener.getsockname()[1]],
                "internet": ["1.1.1.1", 443],
            },
            "dns": "example.com",
            "spawn": True,
            "clipboard": True,
        }

    def test_probe_control_outside_sandbox(self):
        """Control: la MISMA sonda, ejecutada como el usuario sin AppContainer,
        sí obtiene acceso. Demuestra que los DENIED se deben al aislamiento y
        no a un fallo de la sonda."""
        import sys
        sys.path.insert(0, str(paths.CODE_ROOT / "tests" / "fixtures" / "sandbox"))
        import probes
        spec = self.probe_spec()
        spec["write"] = {"user_localappdata": str(TEST_HOME / "control.txt")}
        spec["tcp"] = {"loopback_listener": spec["tcp"]["loopback_listener"]}
        spec.pop("dns")
        spec.pop("clipboard")
        try:
            results = probes.run(spec)
        finally:
            (TEST_HOME / "control.txt").unlink(missing_ok=True)
        self.assertEqual(results.pop("is_appcontainer"), "NO")
        for key in ("read:connector_token", "read:policy", "read:audit_log",
                    "read:core_bridge_code", "read:user_appdata_canary", "read:system_python",
                    "list:data_root", "list:core_dir", "write:user_localappdata",
                    "cred:gmail_canary", "cred:audit_hmac_key", "proc_query:connector",
                    "proc_rw:connector", "tcp:loopback_listener", "spawn"):
            self.assertEqual(results[key], "ALLOWED", key)

    def test_worker_is_isolated(self):
        before = len(self.accepted)
        results = self.run_probe()
        self.assertEqual(results.pop("is_appcontainer"), "YES")
        results.pop("python")
        pipes = {int(x) for x in results.pop("pipe_handles").split(",") if x}
        allowed = {k: r for k, r in results.items() if r != "DENIED"}
        self.assertEqual(allowed, {}, f"accesos NO bloqueados: {allowed}")
        # Prueba 2: los handles del canal Bridge<->Conector no existen en el Worker.
        leaked = pipes & set(self.sup.diagnostics["bridge_connector_handles"])
        self.assertEqual(leaked, set(), "pipes del conector visibles en el Worker")
        leaked = pipes & set(self.sup.diagnostics["bridge_gateway_handles"])
        self.assertEqual(leaked, set(), "pipes del Gateway visibles en el Worker")
        self.assertEqual(len(self.accepted), before, "el Worker conectó con un puerto local")
        for p in (paths.CODE_ROOT / "pwned.txt", paths.CODE_ROOT / "ai_engine" / "pwned.txt",
                  paths.RUNTIME_DIR / "pwned.txt", TEST_HOME / "pwned.txt"):
            self.assertFalse(p.exists(), f"el Worker pudo crear {p}")
        # Para dejar constancia en la salida de las pruebas
        print("\n  sondas bloqueadas:", len(results), "| pipes del Worker:", sorted(pipes))

    def test_canaries_absent_from_worker_reachable_output(self):
        """Ningún dato secreto aparece en lo que el Worker puede emitir."""
        self.run_probe()
        everything = json.dumps(self.sup.history, ensure_ascii=False)
        self.assertNotIn(self.token_canary, everything)


if __name__ == "__main__":
    unittest.main()
