"""Pruebas de la pantalla Proveedores (Fase 3, paso 2).

SEGURIDAD DE LAS PRUEBAS: los proveedores se crean con identificadores
aleatorios ("falso-xxxx"), así que sus claves en Credential Manager nunca
coinciden con las reales del usuario (p. ej. provider/nvidia/api-key).
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
import unittest
import uuid

from ai_gateway import providers_config as pc
from core import paths, secrets_store
from gui import qt_loader
from gui.providers_service import ProviderService, ServiceError, friendly
from tests.support import new_data_paths
from tests.test_providers import FAKE_KEY, ProviderTestBase

try:
    qt_loader.check_install()
    HAVE_QT = True
except qt_loader.QtUnavailable:
    HAVE_QT = False


class FriendlyTests(unittest.TestCase):
    def test_strips_terminal_hints(self):
        self.assertEqual(friendly("Valor fuera de rango (ver: provider show)."),
                         "Valor fuera de rango.")
        self.assertEqual(friendly("No existe el proveedor 'x'. Use: provider list"),
                         "No existe el proveedor 'x'.")
        self.assertEqual(friendly("El proveedor rechaza la clave (401). Revísela con "
                                  "provider set-key."), "El proveedor rechaza la clave (401).")


class ServiceTests(ProviderTestBase):
    def setUp(self):
        self.data = new_data_paths()
        for d in self.data.all_dirs():
            d.mkdir(parents=True, exist_ok=True)
        self.audit_key = f"test-{uuid.uuid4().hex[:12]}/audit-key"
        self.svc = ProviderService(self.data, audit_key=self.audit_key)
        self.pids: list[str] = []

    def tearDown(self):
        for pid in self.pids:
            self.assertTrue(pid.startswith("falso-"))
            secrets_store.delete(pc.key_name(pid))
        secrets_store.delete(f"audit-anchor/{self.audit_key}/config")
        secrets_store.delete(self.audit_key)
        shutil.rmtree(self.data.root, ignore_errors=True)

    def add(self, route="ok") -> str:
        pid = self.svc.add_custom(f"Falso {uuid.uuid4().hex[:8]}", self.base(route), FAKE_KEY)
        self.pids.append(pid)
        return pid

    def events(self) -> list[str]:
        return [json.loads(l)["event"] for l in
                (self.data.audit_dir / "config.jsonl").read_text(encoding="utf-8").splitlines()]

    def test_full_flow(self):
        pid = self.add()
        self.assertRegex(pid, r"^falso-[0-9a-f]{8}$")
        view = self.svc.snapshot()["providers"][0]
        self.assertTrue(view.key_saved)
        self.assertTrue(view.active)        # el primero queda activo
        self.assertEqual(view.model, "")
        # La lista de modelos llega desde un proceso aparte.
        self.assertEqual(self.svc.list_models(pid),
                         ["meta/llama-3.1-8b-instruct", "nvidia/nemotron-x"])
        # Un modelo que no es de chat no se elige sin aceptarlo expresamente.
        self.assertFalse(self.svc.select(pid, "nvidia/nv-embedqa-e5-v5"))
        self.assertEqual(pc.load(self.data.config_dir).provider(pid)["model"], "")
        self.assertTrue(self.svc.select(pid, "nvidia/nemotron-x"))
        self.svc.set_model_limits(pid, "nvidia/nemotron-x", 180, 8000)
        view = self.svc.snapshot()["providers"][0]
        self.assertEqual(view.effective, {**view.effective, "timeout_seconds": 180,
                                          "max_output_tokens": 8000})
        self.assertEqual(view.own, {"timeout_seconds": 180, "max_output_tokens": 8000})
        self.svc.set_model_limits(pid, "nvidia/nemotron-x", None, None, reset=True)
        self.assertEqual(self.svc.snapshot()["providers"][0].own, {})
        self.svc.set_limits(20, 500, 1500, 90)
        self.assertEqual(self.svc.snapshot()["limits"]["requests_per_day"], 500)
        with self.assertRaisesRegex(ServiceError, "rango") as ctx:
            self.svc.set_limits(0, 500, 1500, 90)
        self.assertNotIn("provider", str(ctx.exception))
        self.svc.remove(pid)
        self.assertIsNone(secrets_store.get(pc.key_name(pid)))
        self.assertEqual(self.svc.snapshot()["providers"], [])
        for f in list(self.data.config_dir.iterdir()) + list(self.data.audit_dir.iterdir()):
            self.assertNotIn(FAKE_KEY, f.read_text(encoding="utf-8"), f.name)
        self.assertEqual(self.events(), [
            "provider_added", "models_listed", "provider_selected", "model_limits_changed",
            "model_limits_changed", "limits_changed", "provider_removed"])

    def test_bad_key_rejected_and_nothing_saved(self):
        with self.assertRaises(ServiceError):
            self.svc.add_custom("Falso malo", self.base(), "clave con espacios")
        self.assertEqual(self.svc.snapshot()["providers"], [])

    def test_models_error_is_friendly(self):
        pid = self.add(route="unauth")
        with self.assertRaises(ServiceError) as ctx:
            self.svc.list_models(pid)
        self.assertIn("401", str(ctx.exception))
        self.assertNotIn("set-key", str(ctx.exception))

    def test_unknown_provider(self):
        with self.assertRaises(ServiceError):
            self.svc.list_models("no-existe")
        with self.assertRaises(ServiceError):
            self.svc.list_models("../x")

    def test_free_id_never_reuses(self):
        pid = self.add()
        self.assertNotEqual(self.svc.free_id(pid), pid)


class ChildProcessTests(unittest.TestCase):
    def test_rejects_bad_id_and_prints_json(self):
        res = subprocess.run([sys.executable, "-I", "-B",
                              str(paths.CODE_ROOT / "ai_gateway" / "models_child.py"), "X;rm"],
                             capture_output=True, text=True, timeout=60)
        out = json.loads(res.stdout.strip().splitlines()[-1])
        self.assertFalse(out["ok"])


@unittest.skipUnless(HAVE_QT, "PySide6 no instalado en gui-libs")
class ProvidersPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from gui import app as gapp
        cls.gapp = gapp
        cls.data = new_data_paths()
        for d in cls.data.all_dirs():
            d.mkdir(parents=True, exist_ok=True)
        cfg = {"version": 1, "active": "falso-pagina", "limits": dict(pc.DEFAULT_LIMITS),
               "providers": {
                   "falso-pagina": dict(pc.PRESETS["nvidia"],
                                        name="<a href='https://x'>Pulsa</a>",
                                        model="modelo-x"),
                   "falso-local": dict(pc.PRESETS["ollama"], model="")}}
        # El nombre lleva HTML: la interfaz debe mostrarlo tal cual.
        pc.save(cls.data.config_dir, pc.parse(json.dumps(cfg).encode()))
        cls.svc = ProviderService(cls.data)
        cls.app, cls.win, cls.ctl = gapp.build(["automato", "-platform", "offscreen"],
                                               starter=lambda: None, provider_service=cls.svc)

    @classmethod
    def tearDownClass(cls):
        cls.win.close()
        cls.win.deleteLater()
        cls.ctl.deleteLater()
        cls.app.processEvents()
        shutil.rmtree(cls.data.root, ignore_errors=True)

    def setUp(self):
        self.page = self.win.providers_page
        self.page.reload()

    def test_list_and_detail(self):
        self.assertEqual([v.pid for v in self.page.views], ["falso-pagina", "falso-local"])
        self.page.list.setCurrentRow(1)
        self.assertEqual(self.page.d_key.text(), "No necesita (funciona en tu equipo)")
        self.assertFalse(self.page.use_btn.isEnabled())       # sin modelo elegido
        self.page.list.setCurrentRow(0)
        self.assertEqual(self.page.d_key.text(), "Falta. Sin clave no puede trabajar.")

    def test_labels_plain_text(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QLabel
        self.page.list.setCurrentRow(0)
        self.assertEqual(self.page.d_name.text(), "<a href='https://x'>Pulsa</a>")
        for lab in self.page.findChildren(QLabel):
            self.assertEqual(lab.textFormat(), Qt.PlainText, lab.text())

    def test_invalid_config_shows_error(self):
        path = self.data.config_dir / "providers.json"
        good = path.read_bytes()
        try:
            path.write_text("{roto", encoding="utf-8")
            self.page.reload()
            self.assertFalse(self.page.error.isHidden())
        finally:
            path.write_bytes(good)
            self.page.reload()

    def test_restart_stops_old_supervisor(self):
        stopped = []

        class FakeSup:
            bridge_lost = False
            pending = {}

            def status(self):
                return {"worker": {"state": "running"}, "gateway": {"up": True},
                        "connector": {"up": True}, "policy_sha256": ""}

            def stop(self):
                stopped.append(self)

        ctl = self.gapp._make_controller()(FakeSup)
        got = []
        ctl.started.connect(got.append)
        ctl.start()
        ctl.restart()
        deadline = time.monotonic() + 5
        while len(got) < 2 and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertEqual(len(got), 2)
        self.assertEqual(len(stopped), 1)
        ctl.shutdown()
        self.assertEqual(len(stopped), 2)


if __name__ == "__main__":
    unittest.main()
