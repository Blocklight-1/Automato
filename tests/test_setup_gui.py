"""Pruebas del instalador de PySide6 (tools/setup_gui.py), sin red ni Qt."""
from __future__ import annotations

import hashlib
import io
import stat
import tempfile
import unittest
import zipfile
from dataclasses import replace
from pathlib import Path

from core import paths
from tools import setup_gui as sg

TOP = frozenset({"pkg", "pkg-1.0.dist-info"})


def make_wheel(members: list[tuple[str, bytes]] | list, **over) -> tuple[bytes, sg.Wheel]:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for m in members:
            if isinstance(m, zipfile.ZipInfo):
                zf.writestr(m, b"x")
            else:
                zf.writestr(*m)
    data = buf.getvalue()
    wheel = sg.Wheel(name="pkg", url=sg.ALLOWED_URL_PREFIX + "aa/pkg-1.0-py3-none-any.whl",
                     size=len(data), sha256=hashlib.sha256(data).hexdigest(),
                     top_level=TOP, max_unpacked=1 << 20, max_members=50)
    return data, replace(wheel, **over)


class FakeResp(io.BytesIO):
    def __init__(self, data: bytes, url: str):
        super().__init__(data)
        self._url = url

    def geturl(self):
        return self._url


class PinnedDataTests(unittest.TestCase):
    def test_pinned_wheels(self):
        self.assertEqual({w.name for w in sg.WHEELS}, {"PySide6-Essentials", "shiboken6"})
        for w in sg.WHEELS:
            self.assertTrue(w.url.startswith(sg.ALLOWED_URL_PREFIX))
            self.assertIn(f"-{paths.PYSIDE6_VERSION}-", w.filename)
            self.assertTrue(w.filename.endswith("-win_amd64.whl"))
            self.assertRegex(w.sha256, r"^[0-9a-f]{64}$")

    def test_gui_libs_outside_worker_runtime(self):
        self.assertFalse(paths.GUI_LIBS_DIR.is_relative_to(paths.RUNTIME_DIR))
        self.assertTrue(paths.GUI_LIBS_DIR.is_relative_to(paths.APP_HOME))


class DownloadTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dest = Path(self.tmp.name) / "w.whl"
        self.data, self.wheel = make_wheel([("pkg/a.py", b"print(1)")])

    def tearDown(self):
        self.tmp.cleanup()

    def opener(self, data=None, url=None):
        return lambda u, timeout: FakeResp(self.data if data is None else data, url or u)

    def test_ok(self):
        sg.download(self.wheel, self.dest, opener=self.opener())
        self.assertEqual(self.dest.read_bytes(), self.data)

    def test_hash_mismatch(self):
        bad = replace(self.wheel, sha256="0" * 64)
        with self.assertRaisesRegex(sg.InstallError, "SHA-256"):
            sg.download(bad, self.dest, opener=self.opener())

    def test_too_big(self):
        with self.assertRaisesRegex(sg.InstallError, "mayor"):
            sg.download(self.wheel, self.dest, opener=self.opener(self.data + b"x"))

    def test_too_small(self):
        with self.assertRaisesRegex(sg.InstallError, "tamaño"):
            sg.download(self.wheel, self.dest, opener=self.opener(self.data[:-1]))

    def test_url_not_allowed(self):
        bad = replace(self.wheel, url="https://example.com/pkg.whl")
        with self.assertRaisesRegex(sg.InstallError, "no permitida"):
            sg.download(bad, self.dest, opener=self.opener())

    def test_redirect_outside_pypi(self):
        with self.assertRaisesRegex(sg.InstallError, "redirigida"):
            sg.download(self.wheel, self.dest,
                        opener=self.opener(url="https://evil.example/pkg.whl"))


class SafeExtractTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.dest = self.root / "staging"
        self.dest.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def extract(self, members, **over):
        data, wheel = make_wheel(members, **over)
        zp = self.root / "w.whl"
        zp.write_bytes(data)
        return sg.safe_extract(zp, self.dest, wheel)

    def assertRejected(self, members, pattern, **over):
        with self.assertRaisesRegex(sg.InstallError, pattern):
            self.extract(members, **over)
        self.assertEqual(list(self.dest.iterdir()), [], "no debe escribir nada")

    def test_ok(self):
        n = self.extract([("pkg/__init__.py", b"abc"), ("pkg-1.0.dist-info/RECORD", b"r")])
        self.assertEqual(n, 4)
        self.assertEqual((self.dest / "pkg" / "__init__.py").read_bytes(), b"abc")

    def test_traversal(self):
        self.assertRejected([("pkg/../../evil.py", b"x")], "sospechosa")

    def test_absolute(self):
        self.assertRejected([("/pkg/evil.py", b"x")], "sospechosa")

    def test_backslash_and_drive(self):
        # En Windows, zipfile convierte "\" en "/" al leer; el "..." resultante
        # se rechaza igualmente.
        self.assertRejected([("pkg\\..\\..\\evil.py", b"x")], "sospechosa|no permitido")
        self.assertRejected([("C:pkg/evil.py", b"x")], "no permitido")

    def test_unexpected_top_level(self):
        self.assertRejected([("pkg/a.py", b"x"), ("sitecustomize.py", b"x")], "no esperada")

    def test_reserved_windows_name(self):
        self.assertRejected([("pkg/con.txt", b"x")], "reservado")
        self.assertRejected([("pkg/a.py.", b"x")], "reservado")

    def test_symlink(self):
        info = zipfile.ZipInfo("pkg/link")
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        self.assertRejected([info], "Enlace")

    def test_case_duplicate(self):
        self.assertRejected([("pkg/A.py", b"x"), ("pkg/a.py", b"y")], "repetido")

    def test_too_many_members(self):
        self.assertRejected([(f"pkg/{i}.py", b"x") for i in range(5)], "demasiados",
                            max_members=4)

    def test_too_big_unpacked(self):
        self.assertRejected([("pkg/big.bin", b"\0" * 5000)], "demasiado grande",
                            max_unpacked=4000)


class SignatureSummaryTests(unittest.TestCase):
    def test_summary(self):
        s = sg.summarize_signatures([
            {"file": "a.dll", "status": "Valid", "signer": "CN=Q"},
            {"file": "b.dll", "status": "NotSigned", "signer": ""},
        ])
        self.assertEqual(s["by_status"], {"Valid": 1, "NotSigned": 1})
        self.assertEqual(s["valid_signers"], {"CN=Q": 1})
        self.assertEqual(s["not_valid"], ["b.dll"])


class SignatureCheckTests(unittest.TestCase):
    QT = "CN=The QT Company Oy, O=The QT Company Oy, L=Espoo, C=FI"
    MS = "CN=Microsoft Windows, O=Microsoft Corporation, L=Redmond, C=US"

    def test_valid_qt_and_microsoft(self):
        sg.check_signatures([{"file": "a.dll", "status": "Valid", "signer": self.QT},
                             {"file": "b.dll", "status": "Valid", "signer": self.MS}])

    def test_not_signed(self):
        with self.assertRaisesRegex(sg.InstallError, "b.dll"):
            sg.check_signatures([{"file": "a.dll", "status": "Valid", "signer": self.QT},
                                 {"file": "b.dll", "status": "NotSigned", "signer": ""}])

    def test_other_signer(self):
        # Ni otro firmante ni uno que solo contenga el nombre admitido.
        for signer in ("CN=Evil, O=Evil Ltd, C=XX",
                       "CN=X, O=The QT Company Oy Fake, C=XX",
                       "CN=The QT Company Oy, O=Evil Ltd"):
            with self.assertRaises(sg.InstallError, msg=signer):
                sg.check_signatures([{"file": "a.dll", "status": "Valid", "signer": signer}])

    def test_empty(self):
        with self.assertRaises(sg.InstallError):
            sg.check_signatures([])


if __name__ == "__main__":
    unittest.main()
