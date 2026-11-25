"""Pruebas de la interfaz (Fase 3, paso 1). Sin ventanas visibles (offscreen).

Se saltan si PySide6 no está instalado en gui-libs (tools/setup_gui.py).
"""
from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from pathlib import Path

from core import paths
from gui import qt_loader

try:
    qt_loader.check_install()
    HAVE_QT = True
except qt_loader.QtUnavailable:
    HAVE_QT = False

STATUS = {"worker": {"state": "running", "pid": 1},
          "gateway": {"up": True, "status": "ready", "provider": "NVIDIA NIM",
                      "model": "modelo-x"},
          "connector": {"up": True, "operations": ["gmail.create_draft"]},
          "policy_sha256": "ab" * 32, "pending": 0}


class LoaderTests(unittest.TestCase):
    def test_scrub_env(self):
        env = {"QT_PLUGIN_PATH": "x", "qt_qpa_platform": "y", "QML_IMPORT_PATH": "z",
               "QSG_INFO": "1", "PATH": "p"}
        removed = qt_loader.scrub_qt_env(env)
        self.assertEqual(env, {"PATH": "p"})
        self.assertEqual(len(removed), 4)

    def test_missing_install(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(qt_loader.QtUnavailable, "setup_gui"):
                qt_loader.check_install(Path(tmp))

    def test_wrong_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "automato_manifest.json").write_text(
                json.dumps({"pyside6_version": "0.0.1"}), encoding="utf-8")
            with self.assertRaisesRegex(qt_loader.QtUnavailable, "distinta"):
                qt_loader.check_install(Path(tmp))


@unittest.skipUnless(HAVE_QT, "PySide6 no instalado en gui-libs")
class GuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from gui import app as gapp
        cls.gapp = gapp
        from gui.providers_service import ProviderService
        from tests.support import new_data_paths
        cls.app, cls.win, cls.ctl = gapp.build(["automato", "-platform", "offscreen"],
                                               starter=lambda: None,
                                               provider_service=ProviderService(new_data_paths()))

    @classmethod
    def tearDownClass(cls):
        cls.win.close()
        cls.win.deleteLater()
        cls.ctl.deleteLater()
        cls.app.processEvents()

    def wait_until(self, cond, timeout=5.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.app.processEvents()
            if cond():
                return True
            time.sleep(0.01)
        return False

    def test_qt_loaded_from_gui_libs(self):
        import PySide6
        self.assertTrue(Path(PySide6.__file__).resolve().is_relative_to(
            paths.GUI_LIBS_DIR.resolve()))
        from PySide6.QtCore import QCoreApplication
        self.assertEqual([Path(p) for p in QCoreApplication.libraryPaths()],
                         [paths.GUI_LIBS_DIR.resolve() / "PySide6" / "plugins"])
        self.assertFalse([k for k in os.environ if k.upper().startswith("QT_")])

    def test_all_labels_plain_text(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QLabel
        evil = dict(STATUS, gateway=dict(STATUS["gateway"],
                                         provider="<a href='https://x'>Pulsa</a>",
                                         model="<b>m</b>"))
        self.win.show_status(evil)
        self.win.show_error("<img src='x'> fallo")
        labels = self.win.findChildren(QLabel)
        self.assertGreater(len(labels), 5)
        for lab in labels:
            self.assertEqual(lab.textFormat(), Qt.PlainText, lab.text())
        self.assertEqual(self.win.banner.text(), "<img src='x'> fallo")
        self.win.show_status(evil)
        self.assertIn("<a href=", self.win.f_provider.text())

    def test_stations_mapping(self):
        from gui.main_window import stations_from_status
        chain, net = stations_from_status(STATUS)
        self.assertEqual([s.title for s in chain], ["IA", "Revisión", "Tú", "Tu correo"])
        self.assertEqual([s.state for s in chain], ["ok", "ok", "ok", "ok"])
        self.assertEqual(net.state, "ok")
        st = dict(STATUS, worker={"state": "crashed"},
                  gateway={"up": True, "status": "api_key_missing", "provider": "P"},
                  pending=2)
        chain, net = stations_from_status(st)
        self.assertEqual(chain[0].state, "fail")
        self.assertIn("2 propuesta", chain[2].detail)
        self.assertEqual(net.state, "warn")
        chain, net = stations_from_status(None, error="x")
        self.assertTrue(all(s.state == "fail" for s in (*chain, net)))

    def test_retry_after_startup_failure(self):
        retries, refreshes = [], []
        self.win.retry_requested.connect(lambda: retries.append(1))
        self.win.refresh_requested.connect(lambda: refreshes.append(1))
        self.win.show_error("icacls timed out")
        self.assertEqual(self.win.check_btn.text(), "Reintentar")
        self.assertTrue(self.win.check_btn.isEnabled())
        self.win.check_btn.click()
        self.assertEqual((len(retries), len(refreshes)), (1, 0))
        self.win.show_status(STATUS)
        self.assertEqual(self.win.check_btn.text(), "Comprobar ahora")
        self.win.check_btn.click()
        self.assertEqual((len(retries), len(refreshes)), (1, 1))

    def test_batches_disabled(self):
        from PySide6.QtCore import Qt
        items = [self.win.nav.item(i) for i in range(self.win.nav.count())]
        batches = [i for i in items if i.data(Qt.UserRole) == "batches"][0]
        self.assertFalse(batches.flags() & Qt.ItemIsEnabled)

    def test_controller_start_ok_and_failure(self):
        class FakeSup:
            bridge_lost = False
            pending = {}
            stopped = False

            def status(self):
                return {k: v for k, v in STATUS.items() if k != "pending"}

            def stop(self):
                FakeSup.stopped = True

        ctl = self.gapp._make_controller()(lambda: FakeSup())
        got = []
        ctl.started.connect(got.append)
        ctl.start()
        self.assertTrue(self.wait_until(lambda: got))
        self.assertEqual(got[0]["pending"], 0)
        ctl.shutdown()
        self.assertTrue(FakeSup.stopped)

        def boom():
            raise RuntimeError("AppData redirigida")
        ctl2 = self.gapp._make_controller()(boom)
        errors = []
        ctl2.failed.connect(errors.append)
        ctl2.start()
        self.assertTrue(self.wait_until(lambda: errors))
        self.assertEqual(errors, ["AppData redirigida"])

    def test_single_instance(self):
        import ctypes
        name = f"Local\\Automato.GUI.test.{os.getpid()}"
        first = self.gapp.acquire_single_instance(name)
        self.assertIsNotNone(first)
        try:
            self.assertIsNone(self.gapp.acquire_single_instance(name))
        finally:
            ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(first))


if __name__ == "__main__":
    unittest.main()
