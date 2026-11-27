"""Fase 4, paso 2: inicio de sesión con Google (OAuth con PKCE) y cuenta conectada.

Google se SIMULA con un servidor en 127.0.0.1 y el navegador con peticiones
locales. Ninguna prueba sale a Internet ni usa cuentas reales. El almacén de
secretos es de memoria, salvo una prueba que usa Credential Manager con un
nombre de prueba único (nunca el real `gmail/oauth`).
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
import threading
import time
import types
import unittest
import urllib.error
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

from connectors.gmail import oauth
from connectors.gmail.account import GmailAccount
from connectors.gmail.google_http import GoogleClient
from connectors.host import ConnectorHost
from core import secrets_store
from core.redaction import REGISTRY
from core.supervisor import Supervisor
from tests.support import LiveSystemTest

CLIENT_ID = "123456789012-abcdefghijklmnopqrstuvwxyz012345.apps.googleusercontent.com"
EMAIL = "prueba@example.com"


class FakeGoogle(BaseHTTPRequestHandler):
    """Imita los endpoints de token, revocación y perfil."""
    log: list = []
    scope = oauth.SCOPE
    give_refresh = True
    refresh_error: str | None = None
    revoke_status = 200

    def log_message(self, *a):
        pass

    def _json(self, status, obj):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        FakeGoogle.log.append(("GET", self.path, self.headers.get("Authorization"), {}))
        if self.path == "/gmail/v1/users/me/profile":
            self._json(200, {"emailAddress": EMAIL, "messagesTotal": 1})
        else:
            self._json(404, {})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        form = {k: v[0] for k, v in parse_qs(self.rfile.read(n).decode()).items()}
        FakeGoogle.log.append(("POST", self.path, None, form))
        if self.path == "/revoke":
            self._json(FakeGoogle.revoke_status, {} if FakeGoogle.revoke_status == 200
                       else {"error": "invalid_request"})
        elif self.path == "/token" and form.get("grant_type") == "authorization_code":
            resp = {"access_token": "ya29.A" + secrets.token_hex(16), "expires_in": 3599,
                    "token_type": "Bearer", "scope": FakeGoogle.scope}
            if FakeGoogle.give_refresh:
                resp["refresh_token"] = "1//R" + secrets.token_hex(16)
            self._json(200, resp)
        elif self.path == "/token" and form.get("grant_type") == "refresh_token":
            if FakeGoogle.refresh_error:
                self._json(400, {"error": FakeGoogle.refresh_error})
            else:
                self._json(200, {"access_token": "ya29.B" + secrets.token_hex(16),
                                 "expires_in": 3599, "token_type": "Bearer",
                                 "scope": oauth.SCOPE})
        else:
            self._json(404, {})


class MemStore:
    def __init__(self):
        self.data: dict[str, bytes] = {}

    def get(self, name):
        return self.data.get(name)

    def put(self, name, value):
        self.data[name] = value

    def delete(self, name):
        self.data.pop(name, None)


def browser_get(url: str, host_header: str | None = None) -> tuple[int, str]:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(url)
    if host_header:
        req.add_header("Host", host_header)
    try:
        with opener.open(req, timeout=5) as r:
            return r.status, r.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        with e:
            return e.code, e.read().decode("utf-8")


class GoogleSim(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeGoogle)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        cls.client = GoogleClient(origins={"oauth": base, "gmail": base},
                                  allow_loopback_http=True, timeout=5)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        FakeGoogle.log = []
        FakeGoogle.scope = oauth.SCOPE
        FakeGoogle.give_refresh = True
        FakeGoogle.refresh_error = None
        FakeGoogle.revoke_status = 200
        self.store = MemStore()
        self.events: list = []
        self.account = self.new_account()

    def new_account(self) -> GmailAccount:
        acc = GmailAccount(self.client, self.store,
                           lambda e, **f: self.events.append((e, f)), secret_name="t/gmail")
        acc.load()
        return acc

    def start_connect(self, client_secret=None):
        url, ctx = self.account.begin_connect(CLIENT_ID, client_secret)
        q = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        result: dict = {}
        t = threading.Thread(target=lambda: result.update(self.account.finish_connect(ctx, 5)))
        t.start()
        return url, q, t, result

    def callback(self, q, **params):
        query = {"state": q["state"], "code": "4/0Abc" + secrets.token_hex(8), **params}
        query = {k: v for k, v in query.items() if v is not None}
        return browser_get(q["redirect_uri"] + "?" + urlencode(query))

    def connect_ok(self):
        url, q, t, result = self.start_connect()
        status, _ = self.callback(q)
        t.join(10)
        self.assertEqual(status, 200)
        self.assertEqual(result, {"state": "connected", "account": EMAIL})
        return q


class PkceAndUrlTests(unittest.TestCase):
    def test_pkce(self):
        v1, c1 = oauth.new_pkce()
        v2, _ = oauth.new_pkce()
        self.assertNotEqual(v1, v2)
        self.assertTrue(43 <= len(v1) <= 128)
        self.assertRegex(v1, r"^[A-Za-z0-9_\-]+$")
        expected = base64.urlsafe_b64encode(hashlib.sha256(v1.encode()).digest()).rstrip(b"=")
        self.assertEqual(c1, expected.decode())

    def test_client_id_format(self):
        self.assertTrue(oauth.valid_client_id(CLIENT_ID))
        for bad in ("", "abc", CLIENT_ID + ".evil.com", "x" + CLIENT_ID, CLIENT_ID.upper(),
                    "123-abc.apps.googleusercontent.com/../", None, 5):
            with self.subTest(bad=bad):
                self.assertFalse(oauth.valid_client_id(bad))

    def good_url(self, **over):
        params = {"client_id": CLIENT_ID,
                  "redirect_uri": "http://127.0.0.1:50123/oauth2callback",
                  "response_type": "code", "scope": oauth.SCOPE, "state": "s" * 43,
                  "code_challenge": "c" * 43, "code_challenge_method": "S256", **over}
        params = {k: v for k, v in params.items() if v is not None}
        return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(params)

    def test_check_auth_url_accepts_built_url(self):
        _, ch = oauth.new_pkce()
        url = oauth.build_auth_url(CLIENT_ID, "http://127.0.0.1:50123/oauth2callback",
                                   secrets.token_urlsafe(32), ch)
        self.assertEqual(oauth.check_auth_url(url, CLIENT_ID), url)
        self.assertEqual(oauth.check_auth_url(self.good_url(), CLIENT_ID), self.good_url())

    def test_check_auth_url_rejects(self):
        bad = [
            self.good_url().replace("https://", "http://"),
            self.good_url().replace("accounts.google.com", "accounts.google.com.evil.com"),
            self.good_url().replace("accounts.google.com", "evil.com"),
            self.good_url().replace("accounts.google.com", "u@accounts.google.com"),
            self.good_url().replace("accounts.google.com", "accounts.google.com:444"),
            self.good_url().replace("/o/oauth2/v2/auth", "/o/oauth2/auth"),
            self.good_url() + "#x",
            self.good_url() + "&prompt=none",
            self.good_url() + "&scope=x",
            self.good_url(scope=oauth.SCOPE + " https://mail.google.com/"),
            self.good_url(scope="https://www.googleapis.com/auth/gmail.send"),
            self.good_url(client_id="999999999999-zzzzzzzzzz.apps.googleusercontent.com"),
            self.good_url(redirect_uri="http://evil.com:50123/oauth2callback"),
            self.good_url(redirect_uri="http://localhost:50123/oauth2callback"),
            self.good_url(redirect_uri="https://127.0.0.1:50123/oauth2callback"),
            self.good_url(redirect_uri="http://127.0.0.1/oauth2callback"),
            self.good_url(redirect_uri="http://127.0.0.1:50123/otra"),
            self.good_url(code_challenge_method="plain"),
            self.good_url(response_type="token"),
            self.good_url(state="corto"),
            self.good_url(code_challenge=None),
            "https://accounts.google.com/o/oauth2/v2/auth",
            "x" * 3000, None, 7,
        ]
        for url in bad:
            with self.subTest(url=str(url)[:90]), self.assertRaises(oauth.OAuthError):
                oauth.check_auth_url(url, CLIENT_ID)


class ConnectTests(GoogleSim):
    def test_connect_happy_path(self):
        q = self.connect_ok()
        token_req = [x for x in FakeGoogle.log if x[1] == "/token"][0][3]
        self.assertEqual(token_req["grant_type"], "authorization_code")
        self.assertEqual(token_req["redirect_uri"], q["redirect_uri"])
        # El verificador corresponde al desafío enviado a Google.
        chal = base64.urlsafe_b64encode(
            hashlib.sha256(token_req["code_verifier"].encode()).digest()).rstrip(b"=").decode()
        self.assertEqual(chal, q["code_challenge"])
        self.assertNotIn("client_secret", token_req)
        saved = json.loads(self.store.data["t/gmail"])
        self.assertEqual(set(saved), {"v", "client_id", "client_secret", "refresh_token",
                                      "account"})
        self.assertEqual(saved["account"], EMAIL)
        self.assertTrue(saved["refresh_token"].startswith("1//R"))
        # Al volver a arrancar, la cuenta sigue conectada.
        self.assertEqual(self.new_account().status(), {"state": "connected", "account": EMAIL})
        # Auditoría sin tokens ni dirección de correo.
        text = json.dumps(self.events)
        self.assertNotIn(saved["refresh_token"], text)
        self.assertNotIn(EMAIL, text)
        self.assertIn("gmail_connected", text)

    def test_client_secret_is_sent_when_given(self):
        url, q, t, result = self.start_connect(client_secret="GOCSPX-abcdefghij")
        self.callback(q)
        t.join(10)
        token_req = [x for x in FakeGoogle.log if x[1] == "/token"][0][3]
        self.assertEqual(token_req["client_secret"], "GOCSPX-abcdefghij")
        self.assertNotIn("GOCSPX-abcdefghij", REGISTRY.redact("x GOCSPX-abcdefghij"))

    def test_state_mismatch_aborts_without_exchange(self):
        url, q, t, result = self.start_connect()
        status, _ = browser_get(q["redirect_uri"] + "?" + urlencode(
            {"state": "otro" * 10, "code": "4/0Abcdefghij"}))
        t.join(10)
        self.assertEqual(status, 400)
        self.assertEqual(result.get("code"), "state_mismatch")
        self.assertEqual(result["state"], "disconnected")
        self.assertFalse([x for x in FakeGoogle.log if x[1] == "/token"])
        self.assertEqual(self.store.data, {})

    def test_missing_state_aborts(self):
        url, q, t, result = self.start_connect()
        self.callback(q, state=None)
        t.join(10)
        self.assertEqual(result.get("code"), "state_mismatch")

    def test_wrong_path_and_host_are_ignored(self):
        url, q, t, result = self.start_connect()
        port = urlsplit(q["redirect_uri"]).port
        self.assertEqual(browser_get(f"http://127.0.0.1:{port}/otra")[0], 404)
        self.assertEqual(browser_get(q["redirect_uri"] + "?" + urlencode(
            {"state": q["state"], "code": "4/0Abcdefghij"}), host_header="evil.com")[0], 400)
        self.assertTrue(t.is_alive())  # sigue esperando la respuesta buena
        self.assertEqual(self.callback(q)[0], 200)
        t.join(10)
        self.assertEqual(result["state"], "connected")

    def test_second_callback_refused(self):
        q = self.connect_ok()
        with self.assertRaises((urllib.error.URLError, ConnectionError, OSError)):
            browser_get(q["redirect_uri"] + "?" + urlencode(
                {"state": q["state"], "code": "4/0Abcdefghij"}))

    def test_user_denied(self):
        url, q, t, result = self.start_connect()
        self.callback(q, code=None, error="access_denied")
        t.join(10)
        self.assertEqual(result.get("code"), "user_denied")
        self.assertEqual(self.store.data, {})

    def test_bad_code_format(self):
        url, q, t, result = self.start_connect()
        self.callback(q, code="<script>")
        t.join(10)
        self.assertEqual(result.get("code"), "bad_callback")

    def test_timeout(self):
        url, ctx = self.account.begin_connect(CLIENT_ID, None)
        t0 = time.monotonic()
        result = self.account.finish_connect(ctx, 1)
        self.assertLess(time.monotonic() - t0, 4)
        self.assertEqual(result.get("code"), "timeout")
        self.assertEqual(self.account.status()["state"], "disconnected")

    def test_cancel(self):
        url, q, t, result = self.start_connect()
        self.account.cancel_connect()
        t.join(10)
        self.assertEqual(result.get("code"), "cancelled")

    def test_busy(self):
        url, q, t, result = self.start_connect()
        with self.assertRaises(oauth.OAuthError) as e:
            self.account.begin_connect(CLIENT_ID, None)
        self.assertEqual(e.exception.code, "busy")
        self.callback(q)
        t.join(10)

    def test_bad_client_id_and_secret(self):
        for cid, sec, code in (("nope", None, "bad_client_id"),
                               (CLIENT_ID, "a b", "bad_client_secret")):
            with self.subTest(code=code), self.assertRaises(oauth.OAuthError) as e:
                self.account.begin_connect(cid, sec)
            self.assertEqual(e.exception.code, code)

    def test_scope_mismatch_revokes_and_stores_nothing(self):
        for scope in (oauth.SCOPE + " https://mail.google.com/",
                      "https://www.googleapis.com/auth/gmail.readonly", ""):
            with self.subTest(scope=scope):
                FakeGoogle.log = []
                FakeGoogle.scope = scope
                url, q, t, result = self.start_connect()
                self.callback(q)
                t.join(10)
                self.assertEqual(result.get("code"), "scope_mismatch")
                self.assertEqual(self.store.data, {})
                revokes = [x for x in FakeGoogle.log if x[1] == "/revoke"]
                self.assertEqual(len(revokes), 1)
                self.assertTrue(revokes[0][3]["token"].startswith("1//R"))

    def test_no_refresh_token_revokes(self):
        FakeGoogle.give_refresh = False
        url, q, t, result = self.start_connect()
        self.callback(q)
        t.join(10)
        self.assertEqual(result.get("code"), "no_refresh_token")
        revokes = [x for x in FakeGoogle.log if x[1] == "/revoke"]
        self.assertTrue(revokes and revokes[0][3]["token"].startswith("ya29.A"))
        self.assertEqual(self.store.data, {})


class UseAndDisconnectTests(GoogleSim):
    def test_access_token_cached_then_refreshed(self):
        self.connect_ok()
        a1 = self.account.access_token()
        self.assertEqual(self.account.access_token(), a1)
        self.assertFalse([x for x in FakeGoogle.log if x[3].get("grant_type") == "refresh_token"])
        self.account.invalidate_access()
        a2 = self.account.access_token()
        self.assertNotEqual(a1, a2)
        self.assertTrue(a2.startswith("ya29.B"))

    def test_fresh_start_refreshes(self):
        self.connect_ok()
        acc = self.new_account()
        self.assertTrue(acc.access_token().startswith("ya29.B"))

    def test_invalid_grant_needs_reconnect(self):
        self.connect_ok()
        acc = self.new_account()
        FakeGoogle.refresh_error = "invalid_grant"
        with self.assertRaises(oauth.OAuthError) as e:
            acc.access_token()
        self.assertEqual(e.exception.code, "reconnect_needed")
        self.assertEqual(acc.status(), {"state": "reconnect_needed", "account": None})
        self.assertEqual(self.store.data, {})
        with self.assertRaises(oauth.OAuthError):
            acc.access_token()

    def test_other_refresh_error_keeps_token(self):
        self.connect_ok()
        acc = self.new_account()
        FakeGoogle.refresh_error = "temporarily_unavailable"
        with self.assertRaises(oauth.OAuthError):
            acc.access_token()
        self.assertEqual(acc.status()["state"], "connected")
        self.assertIn("t/gmail", self.store.data)

    def test_not_connected(self):
        with self.assertRaises(oauth.OAuthError) as e:
            self.account.access_token()
        self.assertEqual(e.exception.code, "not_connected")

    def test_disconnect_revokes_in_body_and_deletes(self):
        self.connect_ok()
        rt = json.loads(self.store.data["t/gmail"])["refresh_token"]
        self.assertEqual(self.account.disconnect(), {"state": "disconnected", "account": None})
        revoke = [x for x in FakeGoogle.log if x[1] == "/revoke"][0]
        self.assertEqual(revoke[3], {"token": rt})
        self.assertEqual(self.store.data, {})
        with self.assertRaises(oauth.OAuthError):
            self.account.access_token()

    def test_disconnect_when_revoke_fails(self):
        self.connect_ok()
        FakeGoogle.revoke_status = 500
        out = self.account.disconnect()
        self.assertEqual(out["code"], "revoke_failed")
        self.assertEqual(out["state"], "disconnected")
        self.assertEqual(self.store.data, {})

    def test_corrupt_store_is_discarded(self):
        for raw in (b"no json", b"[]", json.dumps({"v": 1}).encode(),
                    json.dumps({"v": 1, "client_id": "malo", "client_secret": None,
                                "refresh_token": "x", "account": EMAIL}).encode()):
            with self.subTest(raw=raw[:30]):
                self.store.data["t/gmail"] = raw
                acc = self.new_account()
                self.assertEqual(acc.status()["state"], "disconnected")
                self.assertNotIn("t/gmail", self.store.data)


class CredentialManagerTests(GoogleSim):
    def test_roundtrip_in_credential_manager(self):
        name = f"test-{uuid.uuid4().hex[:12]}/gmail/oauth"
        try:
            self.account = GmailAccount(self.client, secrets_store,
                                        lambda e, **f: None, secret_name=name)
            self.account.load()
            self.connect_ok()
            self.assertIsNotNone(secrets_store.get(name))
            acc = GmailAccount(self.client, secrets_store, lambda e, **f: None, secret_name=name)
            acc.load()
            self.assertEqual(acc.status()["account"], EMAIL)
            acc.disconnect()
            self.assertIsNone(secrets_store.get(name))
        finally:
            secrets_store.delete(name)


class ControlMessageTests(GoogleSim):
    """Mensajes del Supervisor al conector (ConnectorHost.handle_control)."""

    def host(self, account):
        sent = []
        stub = types.SimpleNamespace(account=account, _connecting=None,
                                     control=types.SimpleNamespace(
                                         send=lambda t, b: sent.append((t, b))))
        stub._gmail_state = lambda st: sent.append(("gmail_state", st))
        return stub, sent

    def test_status_and_unavailable(self):
        stub, sent = self.host(self.account)
        ConnectorHost.handle_control(stub, "gmail_status", {})
        self.assertEqual(sent, [("gmail_state", {"state": "disconnected", "account": None})])
        stub, sent = self.host(None)
        ConnectorHost.handle_control(stub, "gmail_status", {})
        self.assertEqual(sent[0][1]["state"], "unavailable")

    def test_bad_messages(self):
        stub, sent = self.host(self.account)
        ConnectorHost.handle_control(stub, "gmail_status", {"x": 1})
        ConnectorHost.handle_control(stub, "gmail_connect", {"client_id": CLIENT_ID, "x": 1})
        ConnectorHost.handle_control(stub, "gmail_connect", {"client_id": "x" * 30})
        self.assertTrue(all(b.get("code") for _, b in sent))
        self.assertFalse([s for s in sent if s[0] == "gmail_auth_url"])

    def test_init_repeated_is_violation(self):
        stub, _ = self.host(self.account)
        from common.ipc import ProtocolError
        with self.assertRaises(ProtocolError):
            ConnectorHost.handle_control(stub, "init", {"approval_key": "0" * 64})

    def test_connect_sends_checked_url(self):
        stub, sent = self.host(self.account)
        ConnectorHost.handle_control(stub, "gmail_connect", {"client_id": CLIENT_ID})
        url = sent[0][1]["url"]
        self.assertEqual(sent[0][0], "gmail_auth_url")
        oauth.check_auth_url(url, CLIENT_ID)
        q = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        self.callback(q)
        stub._connecting.join(10)
        self.assertEqual(sent[-1], ("gmail_state", {"state": "connected", "account": EMAIL}))


class SupervisorAuthUrlTests(unittest.TestCase):
    """El Supervisor comprueba la página antes de abrirla (Supervisor._open_auth_url)."""

    def stub(self, client_id=CLIENT_ID):
        opened, sent, audit = [], [], []
        s = types.SimpleNamespace(
            _gmail_client_id=client_id, url_opener=opened.append, history=[],
            _cond=threading.Condition(),
            conn_ctl=types.SimpleNamespace(send=lambda t, b: sent.append(t)),
            audit=types.SimpleNamespace(write=lambda e, **f: audit.append(e)))
        return s, opened, sent, audit

    def url(self):
        _, ch = oauth.new_pkce()
        return oauth.build_auth_url(CLIENT_ID, "http://127.0.0.1:50999/oauth2callback",
                                    secrets.token_urlsafe(32), ch)

    def test_opens_good_url(self):
        s, opened, sent, audit = self.stub()
        url = self.url()
        Supervisor._open_auth_url(s, url)
        self.assertEqual(opened, [url])
        self.assertEqual(sent, [])
        self.assertIn("gmail_auth_url_opened", audit)

    def test_refuses_bad_url_and_cancels(self):
        for client_id, url in ((CLIENT_ID, "https://evil.example/o/oauth2/v2/auth"),
                               (CLIENT_ID, self.url().replace("gmail.compose", "gmail.send")),
                               (None, self.url())):
            with self.subTest(url=url[:60], client_id=client_id):
                s, opened, sent, audit = self.stub(client_id)
                Supervisor._open_auth_url(s, url)
                self.assertEqual(opened, [])
                self.assertEqual(sent, ["gmail_cancel"])
                self.assertIn("gmail_auth_url_refused", audit)
                self.assertEqual(s.history[0][0], "gmail_auth_refused")


class FakeSup:
    """Supervisor simulado para la orden provisional `gmail`."""

    def __init__(self, state="disconnected", events=()):
        self.state = state
        self.events = list(events)
        self.calls = []

    def gmail_status(self):
        return {"state": self.state, "account": EMAIL if self.state == "connected" else None}

    def mark(self):
        return 0

    def gmail_connect(self, cid, secret):
        self.calls.append(("connect", cid, secret))

    def gmail_cancel(self):
        self.calls.append(("cancel",))

    def wait_any(self, types_, since, timeout):
        return next(e for e in self.events if e[0] in types_)

    def wait_for(self, t, since, timeout):
        return next(e[1] for e in reversed(self.events) if e[0] == t)

    def gmail_disconnect(self):
        self.calls.append(("disconnect",))
        return {"state": "disconnected", "account": None}


class GmailCliTests(unittest.TestCase):
    def setUp(self):
        from connectors.gmail import cli
        self.cli = cli

    def quiet(self, fn, *a, **k):
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = fn(*a, **k)
        return rc, buf.getvalue()

    def test_connect_ok(self):
        sup = FakeSup(events=[("gmail_auth_opened", {}),
                              ("gmail_state", {"state": "connected", "account": EMAIL})])
        rc, out = self.quiet(self.cli.connect, sup, CLIENT_ID, None)
        self.assertEqual(rc, 0)
        self.assertEqual(sup.calls, [("connect", CLIENT_ID, None)])
        self.assertIn("conectada (prueba@example.com)", out)

    def test_connect_refused_url(self):
        sup = FakeSup(events=[("gmail_auth_refused", {"code": "auth_url_invalid"})])
        rc, out = self.quiet(self.cli.connect, sup, CLIENT_ID, None)
        self.assertEqual(rc, 1)
        self.assertIn("rechazó la página", out)

    def test_connect_failure_explained(self):
        sup = FakeSup(events=[("gmail_auth_opened", {}),
                              ("gmail_state", {"state": "disconnected", "account": None,
                                               "code": "scope_mismatch"})])
        rc, out = self.quiet(self.cli.connect, sup, CLIENT_ID, None)
        self.assertEqual(rc, 1)
        self.assertIn("gmail.compose", out)

    def test_connect_refuses_when_connected(self):
        sup = FakeSup(state="connected")
        rc, out = self.quiet(self.cli.connect, sup, CLIENT_ID, None)
        self.assertEqual(rc, 1)
        self.assertEqual(sup.calls, [])

    def test_disconnect_needs_si(self):
        sup = FakeSup(state="connected")
        rc, out = self.quiet(self.cli.disconnect, sup, ask=lambda p: "no")
        self.assertEqual(sup.calls, [])
        rc, out = self.quiet(self.cli.disconnect, sup, ask=lambda p: "si")
        self.assertEqual(sup.calls, [("disconnect",)])
        self.assertIn("sin conectar", out)

    def test_read_client_id(self):
        self.assertEqual(self.cli.read_client_id(ask=lambda p: f"  {CLIENT_ID} "), CLIENT_ID)
        with self.assertRaises(self.cli.CliError):
            self.cli.read_client_id(ask=lambda p: "https://evil.example")


class LiveControlChannelTests(LiveSystemTest):
    """Canal Supervisor<->Conector de extremo a extremo (conector de pruebas sin Gmail)."""

    def test_status_over_real_channel(self):
        self.assertEqual(self.sup.gmail_status(), {"state": "unavailable", "account": None})

    def test_connect_validates_client_id_before_sending(self):
        from core.supervisor import SupervisorError
        with self.assertRaises(SupervisorError):
            self.sup.gmail_connect("no-es-un-id")


class ReceiverStallTests(unittest.TestCase):
    """Fase 5 (2c): una conexión local que no envía nada no bloquea el inicio de sesión."""

    def test_idle_connection_does_not_block_timeout(self):
        import socket
        old = oauth._Handler.timeout
        self.assertTrue(old and old <= 10, "el receptor necesita un tiempo máximo por conexión")
        oauth._Handler.timeout = 0.5
        self.addCleanup(setattr, oauth._Handler, "timeout", old)
        rec = oauth.LoopbackReceiver(secrets.token_urlsafe(32))
        idle = socket.create_connection(("127.0.0.1", rec.port))
        self.addCleanup(idle.close)
        start = time.monotonic()
        with self.assertRaises(oauth.OAuthError) as cm:
            rec.wait(1.0)
        self.assertEqual(cm.exception.code, "timeout")
        self.assertLess(time.monotonic() - start, 4)


if __name__ == "__main__":
    unittest.main()
