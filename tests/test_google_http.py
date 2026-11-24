"""Fase 4, paso 1: cliente HTTPS del conector hacia Google.

Se usa un servidor FALSO en 127.0.0.1; ninguna prueba sale a Internet ni usa
cuentas o claves reales.
"""
from __future__ import annotations

import json
import os
import secrets
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from ai_gateway import providers_config
from ai_gateway.http_client import PinnedClient
from connectors.gmail.google_http import GOOGLE_ORIGINS, GoogleClient, GoogleError
from core import validation as v
from core.redaction import REGISTRY

ROOT = Path(__file__).resolve().parent.parent


class FakeGoogle(BaseHTTPRequestHandler):
    seen: list = []

    def log_message(self, *a):
        pass

    def _reply(self, status, body: bytes, ctype="application/json", extra=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, val in (extra or {}).items():
            self.send_header(k, val)
        self.end_headers()
        self.wfile.write(body)

    def _record(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b""
        FakeGoogle.seen.append({"method": self.command, "path": self.path,
                                "ctype": self.headers.get("Content-Type"),
                                "auth": self.headers.get("Authorization"), "body": body})

    def do_GET(self):
        self._record()
        self.route()

    def do_POST(self):
        self._record()
        self.route()

    def route(self):
        p = self.path.split("?")[0]
        if p in ("/token", "/gmail/v1/users/me/profile", "/gmail/v1/users/me/drafts"):
            self._reply(200, b'{"ok": true}')
        elif p == "/revoke":
            self._reply(200, b"")
        elif p == "/redirect":
            self._reply(302, b"", extra={"Location": "https://evil.example/"})
        elif p == "/big":
            self._reply(200, b'{"x":"' + b"a" * 5000 + b'"}')
        elif p == "/html":
            self._reply(200, b"<html></html>", "text/html")
        elif p == "/list":
            self._reply(200, b"[1,2]")
        elif p == "/grant":
            self._reply(400, b'{"error":"invalid_grant","error_description":"tok ya29.SECRET"}')
        elif p == "/gmail_error":
            self._reply(403, b'{"error":{"code":403,"status":"PERMISSION_DENIED","message":"x"}}')
        elif p == "/weird_error":
            self._reply(400, b'{"error":"Has Spaces ya29.SECRET"}')
        elif p == "/server":
            self._reply(503, b"{}")
        elif p == "/slow":
            time.sleep(2)
            self._reply(200, b"{}")
        else:
            self._reply(404, b"{}")


class GoogleClientTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeGoogle)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        FakeGoogle.seen.clear()

    def client(self, **kw) -> GoogleClient:
        base = f"http://127.0.0.1:{self.port}"
        kw.setdefault("timeout", 5)
        return GoogleClient(origins={"oauth": base, "gmail": base},
                            allow_loopback_http=True, **kw)

    # --- destinos ---------------------------------------------------------
    def test_default_origins_are_only_google_https(self):
        self.assertEqual(GOOGLE_ORIGINS, {"oauth": "https://oauth2.googleapis.com",
                                          "gmail": "https://gmail.googleapis.com"})
        GoogleClient()  # se construye sin errores

    def test_origin_rules(self):
        for origins, flag in (({"oauth": "http://oauth2.googleapis.com"}, False),
                              ({"oauth": "http://127.0.0.1:9"}, False),
                              ({"oauth": "http://localhost:9"}, True),
                              ({"oauth": "http://10.0.0.1:9"}, True),
                              ({"oauth": "https://oauth2.googleapis.com/x"}, False),
                              ({"oauth": "https://u:p@oauth2.googleapis.com"}, False),
                              ({"oauth": "https://oauth2.googleapis.com?a=1"}, False)):
            with self.subTest(origins=origins), self.assertRaises(ValueError):
                GoogleClient(origins=origins, allow_loopback_http=flag)

    def test_unknown_target_and_bad_paths(self):
        c = self.client()
        with self.assertRaises(GoogleError) as e:
            c.get_json("evil", "/x", bearer="t")
        self.assertEqual(e.exception.code, "bad_target")
        for path in ("x", "//evil.example/x", "/../x", "/a/../b", "/a?b=1", "/a#b",
                     "/a b", "/a\r\nHost: evil", "/@evil.example", "/" + "a" * 300):
            with self.subTest(path=path), self.assertRaises(GoogleError):
                c.get_json("gmail", path, bearer="t")
        self.assertEqual(FakeGoogle.seen, [])

    def test_bad_query(self):
        c = self.client()
        for q in ({"a b": "1"}, {"x": 1}, {"": "1"}):
            with self.subTest(q=q), self.assertRaises(GoogleError):
                c.post_json("gmail", "/gmail/v1/users/me/drafts", {}, bearer="t", query=q)

    # --- peticiones correctas ---------------------------------------------
    def test_post_form_secrets_in_body_not_url(self):
        rt = "1//" + secrets.token_hex(20)
        self.assertEqual(self.client().post_form("oauth", "/token", {
            "grant_type": "refresh_token", "refresh_token": rt, "client_id": "cid"}), {"ok": True})
        req = FakeGoogle.seen[0]
        self.assertEqual(req["path"], "/token")
        self.assertEqual(req["ctype"], "application/x-www-form-urlencoded")
        self.assertIn(rt.encode().replace(b"/", b"%2F"), req["body"])
        self.assertIsNone(req["auth"])
        self.assertNotIn(rt, REGISTRY.redact(f"x {rt} y"))

    def test_bearer_header_and_registered(self):
        tok = "ya29." + secrets.token_hex(20)
        self.client().get_json("gmail", "/gmail/v1/users/me/profile", bearer=tok)
        self.assertEqual(FakeGoogle.seen[0]["auth"], f"Bearer {tok}")
        self.assertNotIn(tok, FakeGoogle.seen[0]["path"])
        self.assertNotIn(tok, REGISTRY.redact(tok))

    def test_post_json_with_query(self):
        self.client().post_json("gmail", "/gmail/v1/users/me/drafts", {"message": {"raw": "QQ"}},
                                bearer="t", query={"uploadType": "media"})
        req = FakeGoogle.seen[0]
        self.assertEqual(req["path"], "/gmail/v1/users/me/drafts?uploadType=media")
        self.assertEqual(json.loads(req["body"]), {"message": {"raw": "QQ"}})

    def test_empty_body_ok(self):
        self.assertEqual(self.client().post_form("oauth", "/revoke", {"token": "t"}), {})

    # --- respuestas peligrosas o erróneas ----------------------------------
    def code_of(self, fn) -> GoogleError:
        with self.assertRaises(GoogleError) as e:
            fn()
        return e.exception

    def test_redirect_refused(self):
        e = self.code_of(lambda: self.client().get_json("gmail", "/redirect", bearer="t"))
        self.assertEqual(e.code, "redirect_refused")
        self.assertEqual(len(FakeGoogle.seen), 1)

    def test_response_limits_and_types(self):
        c = self.client(max_response_bytes=1000)
        self.assertEqual(self.code_of(lambda: c.get_json("gmail", "/big", bearer="t")).code,
                         "response_too_large")
        self.assertEqual(self.code_of(lambda: c.get_json("gmail", "/html", bearer="t")).code,
                         "not_json")
        self.assertEqual(self.code_of(lambda: c.get_json("gmail", "/list", bearer="t")).code,
                         "invalid_json")

    def test_request_too_large_not_sent(self):
        c = self.client(max_request_bytes=100)
        e = self.code_of(lambda: c.post_json("gmail", "/gmail/v1/users/me/drafts",
                                             {"raw": "a" * 200}, bearer="t"))
        self.assertEqual(e.code, "request_too_large")
        self.assertEqual(FakeGoogle.seen, [])

    def test_error_codes_keep_only_known_google_code(self):
        c = self.client()
        e = self.code_of(lambda: c.post_form("oauth", "/grant", {"a": "b"}))
        self.assertEqual((e.code, e.status, e.google_code), ("bad_request", 400, "invalid_grant"))
        self.assertNotIn("SECRET", repr(e.__dict__))
        e = self.code_of(lambda: c.get_json("gmail", "/gmail_error", bearer="t"))
        self.assertEqual((e.code, e.google_code), ("forbidden", "PERMISSION_DENIED"))
        e = self.code_of(lambda: c.post_form("oauth", "/weird_error", {"a": "b"}))
        self.assertIsNone(e.google_code)
        self.assertNotIn("SECRET", repr(e.__dict__))
        self.assertEqual(self.code_of(lambda: c.get_json("gmail", "/server", bearer="t")).code,
                         "server_error")

    def test_timeout(self):
        e = self.code_of(lambda: self.client(timeout=1).get_json("gmail", "/slow", bearer="t"))
        self.assertEqual(e.code, "timeout")

    def test_connection_failed(self):
        c = GoogleClient(origins={"gmail": "http://127.0.0.1:9"}, allow_loopback_http=True,
                         timeout=2)
        # Windows reintenta la conexión a un puerto cerrado durante ~2 s: según
        # el momento, el resultado es "connection_failed" o "timeout".
        self.assertIn(self.code_of(lambda: c.get_json("gmail", "/x", bearer="t")).code,
                      ("connection_failed", "timeout"))

    def test_env_proxy_ignored(self):
        old = {k: os.environ.get(k) for k in ("HTTP_PROXY", "HTTPS_PROXY")}
        os.environ["HTTP_PROXY"] = os.environ["HTTPS_PROXY"] = "http://127.0.0.1:9"
        try:
            self.assertEqual(self.client().get_json("gmail", "/gmail/v1/users/me/profile",
                                                    bearer="t"), {"ok": True})
        finally:
            for k, val in old.items():
                if val is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = val

    def test_bad_form_fields(self):
        with self.assertRaises(GoogleError):
            self.client().post_form("oauth", "/token", {"a": 1})


class AIIsolationFromGoogleMailTests(unittest.TestCase):
    """Regla del usuario: la IA no habla jamás con la API de Gmail ni con el inicio de sesión."""

    MAIL_URLS = ("https://gmail.googleapis.com", "https://oauth2.googleapis.com/v1",
                 "https://accounts.google.com", "https://GMAIL.googleapis.com.",
                 "https://www.googleapis.com/gmail/v1")

    def test_provider_config_rejects_mail_hosts(self):
        for url in self.MAIL_URLS:
            with self.subTest(url=url), self.assertRaises(v.ValidationError) as e:
                providers_config.validate_base_url(url)
            self.assertEqual(e.exception.code, "mail_host_not_allowed")
        # Gemini (proveedor de IA de Google) sigue permitido.
        providers_config.validate_base_url("https://generativelanguage.googleapis.com/v1beta/openai")

    def test_gateway_client_rejects_mail_hosts(self):
        for url in self.MAIL_URLS:
            with self.subTest(url=url), self.assertRaises(ValueError):
                PinnedClient(url, api_key=None, timeout=5, max_response_bytes=1000)

    def test_no_cross_imports(self):
        for folder in ("ai_gateway", "ai_engine"):
            for f in (ROOT / folder).glob("*.py"):
                text = f.read_text(encoding="utf-8")
                with self.subTest(file=f.name):
                    self.assertNotIn("connectors", text.replace("# ", ""))
        text = (ROOT / "connectors" / "gmail" / "google_http.py").read_text(encoding="utf-8")
        self.assertNotIn("import ai_gateway", text)
        self.assertNotIn("from ai_gateway", text)
        for f in (ROOT / "ai_engine").glob("*.py"):
            with self.subTest(file=f.name):
                self.assertNotIn("googleapis.com", f.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
