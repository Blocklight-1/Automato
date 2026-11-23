"""Utilidades comunes de las pruebas.

Las pruebas de integración arrancan los procesos REALES (Supervisor, Security
Bridge, conector y AI Worker en AppContainer). Usan:
  * un directorio de datos temporal propio (nunca los datos de producción),
  * un AppContainer de pruebas distinto del de producción,
  * claves de Credential Manager con prefijo de prueba, que se borran al acabar.
"""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
import uuid
from pathlib import Path

from core import paths, secrets_store
from core.supervisor import Supervisor

TEST_AC = "Automato.Test.Worker"
FIXTURES = paths.CODE_ROOT / "tests" / "fixtures"
SANDBOX_FIXTURES = FIXTURES / "sandbox"
SCRIPTED_WORKER = SANDBOX_FIXTURES / "scripted_worker.py"
RECORDING_CONNECTOR = FIXTURES / "recording_connector.py"
TEST_HOME = paths.local_appdata() / "Automato-test"


def new_data_paths() -> paths.DataPaths:
    TEST_HOME.mkdir(parents=True, exist_ok=True)
    return paths.DataPaths(Path(tempfile.mkdtemp(prefix="run-", dir=TEST_HOME)))


def valid_args(**over) -> dict:
    args = {"to": "cliente@example.com", "subject": "Presupuesto de parquet",
            "body": "Hola,\n\nAdjunto la información solicitada.\n\nUn saludo."}
    args.update(over)
    return args


def script(*actions) -> str:
    return json.dumps({"actions": list(actions)})


class LiveSystemTest(unittest.TestCase):
    """Arranca un sistema completo por clase de prueba."""

    worker_script: Path = SCRIPTED_WORKER
    worker_args_flag: str | None = None
    breaker_max = 1000
    breaker_window = 1.0
    policy_override: dict | None = None

    @classmethod
    def setUpClass(cls):
        cls.data = new_data_paths()
        cls.key_name = f"test-{uuid.uuid4().hex[:12]}/audit-key"
        cls.data.config_dir.mkdir(parents=True, exist_ok=True)
        if cls.policy_override is not None:
            cls.data.policy_file.write_text(json.dumps(cls.policy_override), encoding="utf-8")
        cls.prepare_data()
        cls.sup = Supervisor(cls.data, ac_name=TEST_AC, audit_key=cls.key_name,
                             worker_script=cls.worker_script,
                             connector_script=RECORDING_CONNECTOR,
                             extra_sandbox_dirs=(SANDBOX_FIXTURES,),
                             breaker_max=cls.breaker_max, breaker_window=cls.breaker_window)
        try:
            cls.sup.start()
            cls.sup.wait_for("connector_state", predicate=lambda b: b.get("up"))
            cls.sup.wait_for("gateway_state", predicate=lambda b: b.get("up"))
        except BaseException:
            # unittest no llama a tearDownClass si setUpClass falla: se limpia aquí
            # para no dejar carpetas, procesos ni credenciales de prueba.
            cls.tearDownClass()
            raise

    @classmethod
    def prepare_data(cls):
        """Gancho para que una clase de prueba prepare datos antes del arranque."""

    @classmethod
    def tearDownClass(cls):
        cls.sup.stop()
        for chain in ("supervisor", "bridge", "connector", "gateway"):
            secrets_store.delete(f"audit-anchor/{cls.key_name}/{chain}")
        secrets_store.delete(cls.key_name)
        shutil.rmtree(cls.data.root, ignore_errors=True)

    # -- ayudas
    def wait_worker_running(self, since: int = 0, timeout: float = 30.0) -> dict:
        return self.sup.wait_for("worker_state", since=since, timeout=timeout,
                                 predicate=lambda b: b.get("state") == "running")

    def ensure_running(self, timeout: float = 40.0) -> None:
        import time
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.sup.status()["worker"]["state"] == "running":
                return
            time.sleep(0.3)
        self.fail("el Worker no vuelve a estar en marcha")

    def run_script(self, *actions) -> int:
        """Envía una tarea con un guion para el Worker hostil y devuelve la marca."""
        self.ensure_running()
        mark = self.sup.mark()
        self.sup.submit_task(script(*actions))
        self.sup.wait_for("task_accepted", since=mark)
        return mark

    def recorded(self) -> list[dict]:
        path = self.data.connector_dir / "recorded.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def audit_events(self, chain: str = "bridge") -> list[dict]:
        path = self.data.audit_dir / f"{chain}.jsonl"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def expect_violation(self, mark: int, code: str | None = None) -> None:
        """El Worker debe ser detenido y la violación quedar auditada."""
        self.sup.wait_for("worker_state", since=mark,
                          predicate=lambda b: b.get("state") in ("restarting", "disabled"))
        events = [e for e in self.audit_events() if e["event"] == "protocol_violation"]
        self.assertTrue(events, "no se auditó la violación")
        if code:
            self.assertIn(code, [e["data"]["code"] for e in events])
