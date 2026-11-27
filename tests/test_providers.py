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
    seen_anthropic: list = []   # (cabeceras, cuerpo) de las peticiones al dialecto anthropic

    def _anthropic(self, body):
        FakeProvider.seen_anthropic.append(({k.lower(): v for k, v in self.headers.items()},
                                            body))
        if self.headers.get("anthropic-version") is None or \
                self.headers.get("x-api-key") != FAKE_KEY:
            return self._json(401, {"type": "error"})
        if body is None:
            return self._json(200, {"data": [{"id": "claude-opus-5-5", "type": "model"},
                                             {"id": "claude-haiku-5-5", "type": "model"}],
                                    "has_more": False})
        mode = body["messages"][0]["content"]
        thinking = {"type": "thinking", "thinking": "t" * 30, "signature": "x"}
        if mode == "ok":
            return self._json(200, {"type": "message", "stop_reason": "end_turn", "content": [
                thinking, {"type": "text", "text": "Hola "}, {"type": "text", "text": "mundo"}]})
        if mode == "maxtokens":
            return self._json(200, {"stop_reason": "max_tokens", "content": [thinking]})
        if mode == "refusal":
            return self._json(200, {"stop_reason": "refusal", "content": []})
        return self._json(200, {"stop_reason": "end_turn", "content": [thinking]})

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
        if self.path == "/anth/v1/models":
            self._anthropic(None)
        elif self.path == "/ok/v1/models":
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
        if self.path == "/anth/v1/messages":
            self._anthropic(body)
        elif self.path == "/ok/v1/chat/completions":
            self._json(200, {"choices": [{"message": {"role": "assistant",
                       "content": f"eco:{body['model']}:{body.get('max_tokens')}"}}]})
        elif self.path == "/nocontent/v1/chat/completions":
            self._json(200, {"choices": [{"message": {"content": None}}]})
        elif self.path == "/length/v1/chat/completions":
            # Modelo de razonamiento que gasta los tokens pensando.
            self._json(200, {"choices": [{"finish_reason": "length", "message": {
                "content": '{"to": "a@b.c", "subj', "reasoning_content": "r" * 500}}]})
        elif self.path == "/thinkonly/v1/chat/completions":
            self._json(200, {"choices": [{"finish_reason": "stop", "message": {
                "content": "  ", "reasoning": "r" * 40}}]})
        elif self.path == "/filtered/v1/chat/completions":
            self._json(200, {"choices": [{"finish_reason": "content_filter",
                                          "message": {"content": ""}}]})
        elif self.path == "/weird/v1/chat/completions":
            self._json(200, {"choices": [{"finish_reason": "<script>alert(1)</script>",
                                          "message": {"content": "hola"}}]})
        elif self.path == "/notext/v1/chat/completions":
            self._json(200, {"choices": [{"message": {"content": ["a"]}}]})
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
                    "file:///C:/x", "https://x .com", "https://exámple.com", "javascript:alert(1)",
                    "https://x.com:abc/v1", "https://x.com:99999/v1", "https://[::ffff:10.0.0.1]/"):
            with self.subTest(url=url), self.assertRaises(v.ValidationError):
                pc.validate_base_url(url)

    def test_presets_valid(self):
        for name, p in pc.PRESETS.items():
            with self.subTest(preset=name):
                pc.validate_provider(dict(p, model=""))

    def test_anthropic_options_enforced(self):
        for over in ({"json_mode": True}, {"token_param": "max_completion_tokens"}):
            with self.subTest(over=over), self.assertRaises(v.ValidationError):
                pc.validate_provider(dict(pc.PRESETS["anthropic"], model="", **over))

    def test_model_limits_validated(self):
        cfg = pc.empty().data
        prov = dict(pc.PRESETS["nvidia"], model="moonshotai/kimi-k3.1-pro")
        cfg["providers"]["nv"] = prov
        prov["model_limits"] = {"moonshotai/kimi-k3.1-pro": {"timeout_seconds": 300,
                                                             "max_output_tokens": 8000}}
        pc.parse(json.dumps(cfg).encode())
        for bad in ({"x y": {"timeout_seconds": 30}},          # nombre de modelo no válido
                    {"m": {"timeout_seconds": 601}},           # fuera de rango
                    {"m": {"timeout_seconds": 4}},
                    {"m": {"max_output_tokens": 100000}},
                    {"m": {"requests_per_day": 10}},           # no ajustable por modelo
                    {"m": {}},
                    {"m": "300"}):
            prov["model_limits"] = bad
            with self.subTest(bad=bad), self.assertRaises(v.ValidationError):
                pc.parse(json.dumps(cfg).encode())

    def test_effective_limits_and_task_wait(self):
        lim = dict(pc.DEFAULT_LIMITS)
        prov = dict(pc.PRESETS["nvidia"], model="a",
                    model_limits={"a": {"timeout_seconds": 200}, "b": {"max_output_tokens": 99}})
        eff = pc.effective_limits(lim, prov)
        self.assertEqual((eff["timeout_seconds"], eff["max_output_tokens"]), (200, 2000))
        self.assertEqual(eff["requests_per_minute"], lim["requests_per_minute"])
        self.assertEqual(pc.effective_limits(lim, dict(prov, model="c")), lim)
        self.assertEqual(pc.effective_limits(lim, None), lim)
        # La espera de la tarea cubre todas las llamadas que permite el Bridge.
        from core import security_bridge
        self.assertEqual(pc.MAX_LLM_CALLS_PER_TASK, security_bridge.MAX_LLM_CALLS_PER_TASK)
        self.assertGreater(pc.task_wait_seconds(eff), 200 * pc.MAX_LLM_CALLS_PER_TASK)

    def test_non_chat_models_detected(self):
        for model, kind in (("nvidia/nv-embedqa-e5-v5", "embeddings"), ("baai/bge-m3", "embeddings"),
                            ("nvidia/llama-3.2-nv-rerankqa-1b-v2", "reranking"),
                            ("meta/llama-guard-4-12b", "filtro de seguridad"),
                            ("nvidia/nemotron-content-safety-reasoning-4b", "filtro de seguridad"),
                            ("openai/whisper-large-v3", "audio"),
                            ("stabilityai/stable-diffusion-3-medium", "imagen"),
                            ("nvidia/nemoretriever-parse", "lectura de documentos (OCR)")):
            with self.subTest(model=model):
                self.assertEqual(pc.non_chat_kind(model), kind)
        for model in ("nvidia/nemotron-3.5-lightning-30b-a3b", "moonshotai/kimi-k3.1-pro",
                      "mistralai/mistral-large-4-1t-a52b", "google/gemma-4-31b-it",
                      "meta/llama-3.2-90b-vision-instruct", "deepseek-ai/deepseek-r1"):
            with self.subTest(model=model):
                self.assertIsNone(pc.non_chat_kind(model))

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
        text, info = dialects.complete(self.client(), p, [{"role": "user", "content": "hola"}],
                                       123)
        self.assertEqual(text, "eco:meta/llama-3.1-8b-instruct:123")
        self.assertEqual(info, {"finish_reason": "none", "reasoning_chars": 0})

    def test_empty_responses_diagnosed(self):
        """Punto 1: distinguir por qué una respuesta no trae texto útil."""
        p = dict(pc.PRESETS["nvidia"], model="m")
        for route, code, detail in (
                ("length", "max_tokens_reached", {"finish_reason": "length",
                                                  "reasoning_chars": 500}),
                ("thinkonly", "empty_content", {"finish_reason": "stop",
                                                "reasoning_chars": 40}),
                ("nocontent", "empty_content", {"finish_reason": "none",
                                                "reasoning_chars": 0}),
                ("filtered", "content_filtered", {"finish_reason": "content_filter",
                                                  "reasoning_chars": 0}),
                ("notext", "unexpected_response", {"finish_reason": "none",
                                                   "reasoning_chars": 0})):
            with self.subTest(route=route), self.assertRaises(ProviderError) as cm:
                dialects.complete(self.client(route), p, [], 10)
            self.assertEqual((cm.exception.code, cm.exception.detail), (code, detail))

    def anth_client(self):
        return PinnedClient(self.base("anth"), api_key=FAKE_KEY, timeout=5,
                            max_response_bytes=1024 * 1024,
                            **dialects.client_options("anthropic"))

    def test_anthropic_dialect(self):
        """Punto 6: cabeceras x-api-key y anthropic-version, system de primer nivel."""
        self.assertEqual(dialects.list_models(self.anth_client(), "anthropic"),
                         ["claude-haiku-5-5", "claude-opus-5-5"])
        headers, _ = FakeProvider.seen_anthropic[-1]
        self.assertEqual(headers["anthropic-version"], dialects.ANTHROPIC_VERSION)
        self.assertNotIn("authorization", headers)      # la clave solo va en x-api-key
        p = dict(pc.PRESETS["anthropic"], model="claude-opus-5-5")
        msgs = [{"role": "system", "content": "reglas"}, {"role": "user", "content": "ok"},
                {"role": "assistant", "content": "previo"}, {"role": "user", "content": "otra"}]
        text, info = dialects.complete(self.anth_client(), p, msgs, 4000)
        self.assertEqual((text, info), ("Hola mundo", {"finish_reason": "stop",
                                                       "reasoning_chars": 30}))
        _, body = FakeProvider.seen_anthropic[-1]
        self.assertEqual(body["system"], "reglas")
        self.assertEqual([m["role"] for m in body["messages"]], ["user", "assistant", "user"])
        self.assertEqual(body["max_tokens"], 4000)
        self.assertEqual(sorted(body), ["max_tokens", "messages", "model", "system"])

    def test_anthropic_failures_diagnosed(self):
        p = dict(pc.PRESETS["anthropic"], model="claude-opus-5-5")
        for mode, code, finish in (("maxtokens", "max_tokens_reached", "length"),
                                   ("refusal", "content_filtered", "content_filter"),
                                   ("thinkonly", "empty_content", "stop")):
            with self.subTest(mode=mode), self.assertRaises(ProviderError) as cm:
                dialects.complete(self.anth_client(), p, [{"role": "user", "content": mode}], 10)
            self.assertEqual((cm.exception.code, cm.exception.detail["finish_reason"]),
                             (code, finish))
        # Con la cabecera de OpenAI (Bearer) el proveedor rechaza la clave.
        with self.assertRaises(ProviderError) as cm:
            dialects.list_models(self.client("anth"), "anthropic")
        self.assertEqual(cm.exception.code, "unauthorized")

    def test_client_rejects_unknown_headers(self):
        for kw in ({"auth": "cookie"}, {"extra_headers": {"Host": "evil.example"}}):
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                PinnedClient(self.base(), api_key=FAKE_KEY, timeout=5,
                             max_response_bytes=1024, **kw)

    def test_unknown_finish_reason_not_logged_verbatim(self):
        p = dict(pc.PRESETS["nvidia"], model="m")
        text, info = dialects.complete(self.client("weird"), p, [], 10)
        self.assertEqual((text, info["finish_reason"]), ("hola", "other"))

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

    def test_model_limits_command(self):
        self.cli.add("fake", None, self.base(), "Proveedor falso", None, None, False,
                     read_key=lambda _: FAKE_KEY)
        with self.assertRaises(CliError):                 # sin modelo elegido
            self.cli.model_limits(120, None, False)
        self.cli.select("fake", "nvidia/nemotron-x")
        self.cli.model_limits(180, 8000, False)
        p = pc.load(self.data.config_dir).provider("fake")
        self.assertEqual(p["model_limits"], {"nvidia/nemotron-x": {"timeout_seconds": 180,
                                                                   "max_output_tokens": 8000}})
        for bad in ((601, None), (None, 10), (None, None)):
            with self.subTest(bad=bad), self.assertRaises(CliError):
                self.cli.model_limits(*bad, False)
        # Un valor rechazado no deja cambios a medias.
        self.assertEqual(pc.load(self.data.config_dir).provider("fake")["model_limits"],
                         p["model_limits"])
        self.cli.model_limits(None, None, True)
        self.assertNotIn("model_limits", pc.load(self.data.config_dir).provider("fake"))
        events = [json.loads(l)["event"] for l in
                  (self.data.audit_dir / "config.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(events.count("model_limits_changed"), 2)

    def test_select_warns_on_non_chat_model(self):
        self.cli.add("fake", None, self.base(), "Proveedor falso", None, None, False,
                     read_key=lambda _: FAKE_KEY)
        self.cli.select("fake", "nvidia/nemotron-x")
        self.cli.select("fake", "nvidia/nv-embedqa-e5-v5", ask=lambda _: "no")
        self.assertEqual(pc.load(self.data.config_dir).provider("fake")["model"],
                         "nvidia/nemotron-x")
        self.cli.select("fake", "nvidia/nv-embedqa-e5-v5", ask=lambda _: "si")
        self.assertEqual(pc.load(self.data.config_dir).provider("fake")["model"],
                         "nvidia/nv-embedqa-e5-v5")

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
