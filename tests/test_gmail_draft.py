"""Fase 4, paso 3: crear el borrador en Gmail (users.drafts.create).

Gmail se SIMULA en 127.0.0.1. Ninguna prueba sale a Internet ni usa cuentas
reales. Se comprueba el correo exacto que llegaría a Google, la defensa contra
la inyección de cabeceras, los reintentos (sin duplicar borradores) y que no
existe ninguna ruta de envío.
"""
from __future__ import annotations

import base64
import json
import secrets
import threading
import time
import unittest
from email import message_from_bytes
from email.policy import default
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

from connectors.gmail import oauth
from connectors.gmail.account import GmailAccount
from connectors.gmail.backend import GmailBackend, build_mime, UnsafeContent
from connectors.gmail.google_http import GoogleClient

ROOT = Path(__file__).resolve().parent.parent
CLIENT_ID = "123456789012-abcdefghijklmnopqrstuvwxyz012345.apps.googleusercontent.com"


class FakeGmail(BaseHTTPRequestHandler):
    log: list = []
    draft_statuses: list = []      # estados a devolver, en orden (después: 200)
    refresh_error: str | None = None
    slow = False
    bad_response = False

    def log_message(self, *a):
        pass

    def _json(self, status, obj):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except ConnectionError:
            pass  # el cliente ya cortó (prueba de tiempo agotado)

    def do_GET(self):
        FakeGmail.log.append(("GET", self.path, None))
        self._json(404, {})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n)
        FakeGmail.log.append(("POST", self.path, raw))
        if self.path == "/token":
            form = {k: v[0] for k, v in parse_qs(raw.decode()).items()}
            if FakeGmail.refresh_error:
                return self._json(400, {"error": FakeGmail.refresh_error})
            assert form["grant_type"] == "refresh_token"
            return self._json(200, {"access_token": "ya29." + secrets.token_hex(16),
                                    "expires_in": 3599, "token_type": "Bearer",
                                    "scope": oauth.SCOPE})
        if self.path == "/gmail/v1/users/me/drafts":
            if FakeGmail.slow:
                time.sleep(2)
            if FakeGmail.draft_statuses:
                status = FakeGmail.draft_statuses.pop(0)
                if status != 200:
                    return self._json(status, {"error": {"code": status, "status": "X"}})
            if FakeGmail.bad_response:
                return self._json(200, {"nada": 1})
            return self._json(200, {"id": "r-" + secrets.token_hex(8),
                                    "message": {"id": "m1", "labelIds": ["DRAFT"]}})
        self._json(404, {})


class MemStore:
    def __init__(self, data=None):
        self.data = dict(data or {})

    def get(self, name):
        return self.data.get(name)

    def put(self, name, value):
        self.data[name] = value

    def delete(self, name):
        self.data.pop(name, None)


def saved_account() -> bytes:
    return json.dumps({"v": 1, "client_id": CLIENT_ID, "client_secret": "GOCSPX-test1234",
                       "refresh_token": "1//R" + secrets.token_hex(16),
                       "account": "prueba@example.com"}).encode()


class DraftTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeGmail)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        cls.origins = {"oauth": base, "gmail": base}

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        FakeGmail.log = []
        FakeGmail.draft_statuses = []
        FakeGmail.refresh_error = None
        FakeGmail.slow = False
        FakeGmail.bad_response = False
        self.events = []
        self.store = MemStore({"t/gmail": saved_account()})
        self.backend = self.make_backend()

    def make_backend(self, timeout=5, connected=True):
        client = GoogleClient(origins=self.origins, allow_loopback_http=True, timeout=timeout)
        if not connected:
            self.store.data.clear()
        acc = GmailAccount(client, self.store, lambda e, **f: self.events.append((e, f)),
                           secret_name="t/gmail")
        acc.load()
        return GmailBackend(acc, lambda e, **f: self.events.append((e, f)))

    def args(self, **over):
        return {"to": "ana@example.com", "subject": "Reunión del jueves ✅",
                "body": "Hola Ana,\n\n¿Nos vemos el jueves? 🙂\n\nUn saludo", **over}

    def drafts_requests(self):
        return [x for x in FakeGmail.log if x[1] == "/gmail/v1/users/me/drafts"]

    def sent_message(self):
        raw = json.loads(self.drafts_requests()[-1][2])["message"]["raw"]
        return base64.urlsafe_b64decode(raw)

    # --- correcto -------------------------------------------------------------
    def test_draft_created_with_exact_message(self):
        self.assertEqual(self.backend.execute("gmail.create_draft", self.args()),
                         (True, "draft_created"))
        req = json.loads(self.drafts_requests()[0][2])
        self.assertEqual(list(req), ["message"])
        self.assertEqual(list(req["message"]), ["raw"])
        msg = message_from_bytes(self.sent_message(), policy=default)
        headers = {k.lower() for k in msg.keys()}
        self.assertEqual(headers, {"to", "subject", "content-type",
                                   "content-transfer-encoding", "mime-version"})
        self.assertEqual(msg["To"], "ana@example.com")
        self.assertEqual(msg["Subject"], "Reunión del jueves ✅")
        self.assertEqual(msg.get_content_type(), "text/plain")
        self.assertEqual(msg.get_content_charset(), "utf-8")
        self.assertEqual(msg.get_content().replace("\r\n", "\n").rstrip("\n"),
                         self.args()["body"])

    def test_audit_has_hash_not_id_or_content(self):
        self.backend.execute("gmail.create_draft", self.args())
        created = [f for e, f in self.events if e == "gmail_draft_created"][0]
        self.assertEqual(set(created), {"draft_sha256", "bytes", "attachments"})
        text = json.dumps(self.events, ensure_ascii=False)
        self.assertNotIn("ana@example.com", text)
        self.assertNotIn("Reunión", text)
        self.assertNotIn("r-", text)

    # --- inyección de cabeceras -------------------------------------------------
    def test_header_injection_never_reaches_google(self):
        bad = [
            {"to": "ana@example.com\r\nBcc: espia@evil.com"},
            {"to": "ana@example.com\nBcc: espia@evil.com"},
            {"to": "ana@example.com, espia@evil.com"},
            {"to": "Ana <ana@example.com>"},
            {"to": "ana@EXAMPLE.com"},          # no canónico
            {"to": ""},
            {"subject": "Hola\r\nBcc: espia@evil.com"},
            {"subject": "Hola\nX-Otra: 1"},
            {"subject": "Hola\x00"},
            {"subject": "Hola Bcc: espia@evil.com"},
            {"subject": "Hola\x85x"},
            {"subject": ""},
            {"subject": "a" * 201},
            {"body": ""},
            {"body": "a\x00b"},
            {"body": "a" * 20001},
            {"to": None},
        ]
        for over in bad:
            with self.subTest(over=str(over)[:60]):
                self.assertEqual(self.backend.execute("gmail.create_draft", self.args(**over)),
                                 (False, "gmail_unsafe_content"))
        self.assertEqual(FakeGmail.log, [])

    def test_build_mime_has_no_injected_headers(self):
        raw = build_mime("ana@example.com", "Asunto: Bcc trampa", "Bcc: espia@evil.com\n\nhola")
        msg = message_from_bytes(raw, policy=default)
        self.assertIsNone(msg["Bcc"])
        with self.assertRaises(UnsafeContent):
            build_mime("ana@example.com", "x\ry", "hola")

    # --- reintentos ------------------------------------------------------------
    def test_401_refreshes_once_then_succeeds(self):
        FakeGmail.draft_statuses = [401]
        self.assertEqual(self.backend.execute("gmail.create_draft", self.args()),
                         (True, "draft_created"))
        self.assertEqual(len(self.drafts_requests()), 2)
        self.assertEqual(len([x for x in FakeGmail.log if x[1] == "/token"]), 2)

    def test_401_twice_fails(self):
        FakeGmail.draft_statuses = [401, 401]
        self.assertEqual(self.backend.execute("gmail.create_draft", self.args()),
                         (False, "gmail_error"))
        self.assertEqual(len(self.drafts_requests()), 2)

    def test_no_retry_when_uncertain(self):
        for status in (500, 503):
            with self.subTest(status=status):
                FakeGmail.log = []
                FakeGmail.draft_statuses = [status]
                self.assertEqual(self.backend.execute("gmail.create_draft", self.args()),
                                 (False, "gmail_unavailable"))
                self.assertEqual(len(self.drafts_requests()), 1)

    def test_no_retry_on_timeout(self):
        FakeGmail.slow = True
        backend = self.make_backend(timeout=1)
        self.assertEqual(backend.execute("gmail.create_draft", self.args()),
                         (False, "gmail_unavailable"))
        time.sleep(1.5)  # deja terminar la petición lenta del servidor simulado
        self.assertEqual(len(self.drafts_requests()), 1)

    def test_bad_response_is_uncertain(self):
        FakeGmail.bad_response = True
        self.assertEqual(self.backend.execute("gmail.create_draft", self.args()),
                         (False, "gmail_unavailable"))

    def test_other_errors(self):
        for status, code in ((403, "gmail_forbidden"), (429, "gmail_rate_limited"),
                             (400, "gmail_error")):
            with self.subTest(status=status):
                FakeGmail.draft_statuses = [status]
                self.assertEqual(self.backend.execute("gmail.create_draft", self.args()),
                                 (False, code))

    # --- cuenta ----------------------------------------------------------------
    def test_not_connected(self):
        backend = self.make_backend(connected=False)
        self.assertEqual(backend.execute("gmail.create_draft", self.args()),
                         (False, "gmail_not_connected"))
        self.assertEqual(GmailBackend().execute("gmail.create_draft", self.args()),
                         (False, "gmail_not_connected"))
        self.assertEqual(FakeGmail.log, [])

    def test_reconnect_needed(self):
        FakeGmail.refresh_error = "invalid_grant"
        self.assertEqual(self.backend.execute("gmail.create_draft", self.args()),
                         (False, "gmail_reconnect_needed"))
        self.assertEqual(self.drafts_requests(), [])
        self.assertEqual(self.store.data, {})

    def test_refresh_failure(self):
        FakeGmail.refresh_error = "temporarily_unavailable"
        self.assertEqual(self.backend.execute("gmail.create_draft", self.args()),
                         (False, "gmail_auth_failed"))
        self.assertEqual(self.drafts_requests(), [])

    def test_unknown_operation(self):
        self.assertEqual(self.backend.execute("gmail.send_draft", self.args()),
                         (False, "operation_not_supported"))

    # --- nunca enviar --------------------------------------------------------------
    def test_only_token_and_drafts_paths_are_used(self):
        FakeGmail.draft_statuses = [401]
        self.backend.execute("gmail.create_draft", self.args())
        self.assertEqual({p for _, p, _ in FakeGmail.log},
                         {"/token", "/gmail/v1/users/me/drafts"})

    def test_only_one_send_route_in_code(self):
        """Paso 3b: la ÚNICA ruta de envío es SEND_PATH en backend.py (usada solo por
        gmail.send). Ni enviar borradores, ni insertar o importar mensajes."""
        never = ("drafts/send", "drafts.send", "messages.insert", "messages/import",
                 "/messages/batch", "users.settings")
        for f in (ROOT / "connectors").rglob("*.py"):
            text = f.read_text(encoding="utf-8")
            for word in never:
                with self.subTest(file=f.name, word=word):
                    self.assertNotIn(word, text)
            if f.name != "backend.py" or f.parent.name != "gmail":
                with self.subTest(file=f.name):
                    self.assertNotIn("/send", text)
        backend = (ROOT / "connectors" / "gmail" / "backend.py").read_text(encoding="utf-8")
        self.assertEqual(backend.count("/messages/send"), 1)
        self.assertEqual(backend.count('SEND_PATH = "'), 1)    # una definición
        self.assertEqual(backend.count("= SEND_PATH,"), 1)     # y un único uso (gmail.send)


if __name__ == "__main__":
    unittest.main()
