"""Fase 2 (parte 1): configuración de proveedores, cliente HTTP y comandos.

Se usa un PROVEEDOR FALSO local (servidor HTTP en 127.0.0.1) que imita la API
compatible con OpenAI y también se porta mal a propósito. No hay ninguna
llamada a proveedores reales en estas pruebas.
"""
import json
import os
import secrets
import shutil
import threading
import time
import unittest
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from ai_gateway import dialects
from ai_gateway import providers_config as pc
from ai_gateway.cli import CliError, ProviderCli
from ai_gateway.http_client import PinnedClient, ProviderError
from ai_gateway.rate_limit import RateLimiter
from core import secrets_store
from core import validation as v
from tests.support import new_data_paths

FAKE_KEY = "nvapi-FAKE-" + secrets.token_hex(16)


class FakeProvider(BaseHTTPRequestHandler):
    seen_auth: list = []

    def log_message(self, *a):
        pass

    def _json(self, status, obj, ctype="application/json"):
        body = json.dumps(obj).encode() if not isinstance(obj, bytes) else obj
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        FakeProvider.seen_auth.append(self.headers.get("Authorization"))
        route = self.path.split("/")[1]
        if self.path == "/ok/v1/models":
            self._json(200, {"object": "list", "data": [
                {"id": "meta/llama-3.1-8b-instruct"}, {"id": "nvidia/nemotron-x"},
                {"id": "malo; rm -rf /"}, {"id": "<script>alert(1)</script>"},
                {"id": 12}, "texto", {"id": "x" * 500}]})
        elif route == "redirect":
            self.send_response(302)
            self.send_header("Location", "http://evil.example/steal")
            self.end_headers()
        elif route == "big":
            self._json(200, b'{"data":["' + b"a" * (3 * 1024 * 1024) + b'"]}')
        elif route == "html":
            self._json(200, b"<html>hola</html>", "text/html")
        elif route == "unauth":
            # Un proveedor hostil refleja la cabecera con la clave en el error.
            self._json(401, {"error": f"bad key {self.headers.get('Authorization')}"})
        elif route == "slow":
            time.sleep(8)
            self._json(200, {"data": []})
        elif route == "notalist":
            self._json(200, {"models": "ninguno"})
        else:
            self._json(404, {"error": "no"})

    def do_POST(self):
        FakeProvider.seen_auth.append(self.headers.get("Authorization"))
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length))
        if self.path == "/ok/v1/chat/completions":
            self._json(200, {"choices": [{"message": {"role": "assistant",
                       "content": f"eco:{body['model']}:{body.get('max_tokens')}"}}]})
        elif self.path == "/nocontent/v1/chat/completions":
            self._json(200, {"choices": [{"message": {"content": None}}]})
        else:
            self._json(404, {})


class ProviderTestBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeProvider)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def base(self, route="ok"):
        return f"http://127.0.0.1:{self.port}/{route}/v1"

    def client(self, route="ok", timeout=5, max_bytes=1024 * 1024):
        return PinnedClient(self.base(route), api_key=FAKE_KEY, timeout=timeout,
                            max_response_bytes=max_bytes)


class BaseUrlTests(unittest.TestCase):
    def test_accepted(self):
        for url in ("https://integrate.api.nvidia.com/v1", "https://api.openai.com/v1/",
                    "http://127.0.0.1:11434/v1", "http://localhost:1234/v1"):
            with self.subTest(url=url):
                pc.validate_base_url(url)

    def test_rejected(self):
        for url in ("http://api.openai.com/v1", "ftp://x.com", "https://user:pw@x.com/v1",
                    "https://x.com/v1?key=1", "https://x.com/v1#a", "https://xn--80ak6aa92e.com",
                    "https://192.168.1.10/v1", "https://10.0.0.1/v1", "https://169.254.169.254/v1",
                    "file:///C:/x", "https://x .com", "https://exámple.com", "javascript:alert(1)"):
            with self.subTest(url=url), self.assertRaises(v.ValidationError):
                pc.validate_base_url(url)

    def test_presets_valid(self):
        for name, p in pc.PRESETS.items():
            with self.subTest(preset=name):
                pc.validate_provider(dict(p, model=""))

    def test_config_rejects_unknown_fields_and_key_in_file(self):
        cfg = pc.empty().data
        cfg["providers"]["x1"] = dict(pc.PRESETS["nvidia"], model="", api_key="nvapi-123")
        with self.assertRaises(v.ValidationError):
            pc.parse(json.dumps(cfg).encode())


class HttpClientTests(ProviderTestBase):
    def test_models_listed_and_filtered(self):
        ids = dialects.list_models(self.client(), "openai_compatible")
        self.assertEqual(ids, ["meta/llama-3.1-8b-instruct", "nvidia/nemotron-x"])
        self.assertEqual(FakeProvider.seen_auth[-1], f"Bearer {FAKE_KEY}")

    def test_chat_completion(self):
        p = dict(pc.PRESETS["nvidia"], model="meta/llama-3.1-8b-instruct")
        text = dialects.complete(self.client(), p, [{"role": "user", "content": "hola"}], 123)
        self.assertEqual(text, "eco:meta/llama-3.1-8b-instruct:123")
        with self.assertRaises(ProviderError) as cm:
            dialects.complete(self.client("nocontent"), p, [], 10)
        self.assertEqual(cm.exception.code, "unexpected_response")

    def assertCode(self, route, code, **kw):
        with self.assertRaises(ProviderError) as cm:
            dialects.list_models(self.client(route, **kw), "openai_compatible")
        self.assertEqual(cm.exception.code, code)
        return cm.exception

    def test_redirect_refused(self):
        self.assertCode("redirect", "redirect_refused")

    def test_response_too_large(self):
        self.assertCode("big", "response_too_large")

    def test_not_json(self):
        self.assertCode("html", "not_json")

    def test_not_a_model_list(self):
        self.assertCode("notalist", "models_not_supported")

    def test_timeout(self):
        self.assertCode("slow", "timeout", timeout=1)

    def test_reflected_key_never_in_error(self):
        e = self.assertCode("unauth", "unauthorized")
        self.assertNotIn(FAKE_KEY, repr(e) + str(e) + str(e.args))

    def test_cannot_leave_origin(self):
        c = self.client()
        for path in ("//evil.example/x", "/../../x", "/models?x=1", "models"):
            with self.subTest(path=path), self.assertRaises(ProviderError):
                c.request("GET", path)
        with self.assertRaises(ProviderError):
            c.request("DELETE", "/models")

    def test_env_proxy_ignored(self):
        old = os.environ.get("HTTP_PROXY")
        os.environ["HTTP_PROXY"] = "http://127.0.0.1:9"  # puerto cerrado
        try:
            self.assertTrue(dialects.list_models(self.client(), "openai_compatible"))
        finally:
            if old is None:
                os.environ.pop("HTTP_PROXY", None)
            else:
                os.environ["HTTP_PROXY"] = old


class RateLimitTests(unittest.TestCase):
    def test_minute_and_day(self):
        data = new_data_paths()
        try:
            now = [1_800_000_000.0]
            rl = RateLimiter(data.root / "u.json", per_minute=3, per_day=5, clock=lambda: now[0])
            self.assertEqual([rl.acquire() for _ in range(4)], [None, None, None, "minute_limit_reached"])
            now[0] += 61
            self.assertEqual([rl.acquire() for _ in range(3)], [None, None, "daily_limit_reached"])
            # Reiniciar no pone el contador diario a cero.
            rl2 = RateLimiter(data.root / "u.json", per_minute=3, per_day=5, clock=lambda: now[0])
            self.assertEqual(rl2.acquire(), "daily_limit_reached")
        finally:
            shutil.rmtree(data.root, ignore_errors=True)


class CliTests(ProviderTestBase):
    def setUp(self):
        self.data = new_data_paths()
        self.audit_key = f"test-{uuid.uuid4().hex[:12]}/audit-key"
        self.cli = ProviderCli(self.data, audit_key=self.audit_key)

    def tearDown(self):
        for pid in ("fake", "nv"):
            secrets_store.delete(pc.key_name(pid))
        secrets_store.delete(f"audit-anchor/{self.audit_key}/config")
        secrets_store.delete(self.audit_key)
        shutil.rmtree(self.data.root, ignore_errors=True)

    def test_full_flow_and_no_key_on_disk(self):
        self.cli.add("fake", None, self.base(), "Proveedor falso", None, None, False,
                     read_key=lambda _: FAKE_KEY)
        self.assertEqual(self.cli.models("fake"),
                         ["meta/llama-3.1-8b-instruct", "nvidia/nemotron-x"])
        self.cli.select("fake", None, ask=lambda _: "2")
        cfg = pc.load(self.data.config_dir)
        self.assertEqual(cfg.active(), ("fake", cfg.provider("fake")))
        self.assertEqual(cfg.provider("fake")["model"], "nvidia/nemotron-x")
        self.cli.limits(25, 5000, 1500, None)
        self.assertEqual(pc.load(self.data.config_dir).limits["requests_per_day"], 5000)
        with self.assertRaises(CliError):
            self.cli.limits(0, None, None, None)
        self.cli.remove("fake", ask=lambda _: "si")
        self.assertIsNone(secrets_store.get(pc.key_name("fake")))
        for f in list(self.data.config_dir.iterdir()) + list(self.data.audit_dir.iterdir()):
            self.assertNotIn(FAKE_KEY, f.read_text(encoding="utf-8"), f.name)
        events = [json.loads(l)["event"] for l in
                  (self.data.audit_dir / "config.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(events, ["provider_added", "models_listed", "models_listed",
                                  "provider_selected", "limits_changed", "provider_removed"])

    def test_bad_inputs_rejected(self):
        with self.assertRaises(CliError):
            self.cli.add("Mal Id", "nvidia", None, None, None, None, False, read_key=lambda _: FAKE_KEY)
        with self.assertRaises(CliError):
            self.cli.add("nv", None, "http://api.example.com/v1", None, None, None, False,
                         read_key=lambda _: FAKE_KEY)
        with self.assertRaises(CliError):
            self.cli.add("nv", "nvidia", None, None, None, None, False, read_key=lambda _: "")
        # Ctrl+V en una entrada oculta puede llegar como el carácter de control \x16.
        with self.assertRaises(CliError) as cm:
            self.cli.add("nv", "nvidia", None, None, None, None, False, read_key=lambda _: "\x16")
        self.assertIn("--from-clipboard", str(cm.exception))
        # Carácter tipográfico copiado de una web: se describe, la clave no se muestra.
        bad_key = "nvapi-abc‑" + "x" * 20
        with self.assertRaises(CliError) as cm:
            self.cli.add("nv", "nvidia", None, None, None, None, False, read_key=lambda _: bad_key)
        self.assertIn("U+2011", str(cm.exception))
        self.assertNotIn("x" * 20, str(cm.exception))
        self.assertIsNone(secrets_store.get(pc.key_name("nv")))
        self.cli.add("nv", "nvidia", None, None, None, None, False, read_key=lambda _: FAKE_KEY)
        with self.assertRaises(CliError):
            self.cli.select("nv", "modelo con espacios", ask=lambda _: "")


if __name__ == "__main__":
    unittest.main()
