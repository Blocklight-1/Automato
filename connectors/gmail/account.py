"""Cuenta de Gmail conectada: token guardado, estado y reconexión.

Vive SOLO en el proceso conector.

* El token de renovación, el identificador del cliente y la cuenta se guardan
  juntos en una sola entrada de Credential Manager (`Automato/gmail/oauth`), así
  nunca quedan desparejados. El token de acceso solo existe en memoria.
* Si Google invalida el token (`invalid_grant`: contraseña cambiada, permiso
  revocado, caducidad...), se borra y el estado pasa a `reconnect_needed`.
* Desconectar revoca el permiso en Google y borra el token aunque la
  revocación falle (en ese caso se avisa para revocarlo a mano).
* La auditoría recibe solo códigos y el hash de la cuenta, nunca tokens ni la
  dirección de correo.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import threading
import time

from connectors.gmail import oauth
from connectors.gmail.google_http import GoogleClient, GoogleError
from core.redaction import REGISTRY

SECRET_NAME = "gmail/oauth"
_EMAIL_RE = re.compile(r"[^@\s]{1,64}@[A-Za-z0-9.\-]{1,190}\.[A-Za-z]{2,24}")
STATES = ("disconnected", "connecting", "connected", "reconnect_needed")


def _account_hash(email: str) -> str:
    return hashlib.sha256(email.lower().encode("utf-8")).hexdigest()


class GmailAccount:
    def __init__(self, client: GoogleClient, store, audit, *, secret_name: str = SECRET_NAME):
        """`store` tiene get/put/delete como core.secrets_store; `audit(event, **campos)`."""
        self.client = client
        self.store = store
        self.audit = audit
        self.secret_name = secret_name
        self._lock = threading.RLock()
        self._saved: dict | None = None
        self._access: str | None = None
        self._access_until = 0.0
        self._receiver: oauth.LoopbackReceiver | None = None
        self.state = "disconnected"

    # ------------------------------------------------------------ almacenamiento
    def load(self) -> None:
        """Lee la cuenta guardada. Se llama una vez, cuando la auditoría ya está lista."""
        try:
            raw = self.store.get(self.secret_name)
        except Exception:  # noqa: BLE001 - Credential Manager no disponible
            self.audit("gmail_store_error", op="read")
            return
        if raw is None:
            return
        try:
            data = json.loads(raw.decode("utf-8"))
            ok = (isinstance(data, dict) and set(data) == {"v", "client_id", "client_secret",
                                                            "refresh_token", "account"}
                  and data["v"] == 1 and oauth.valid_client_id(data["client_id"])
                  and (data["client_secret"] is None
                       or oauth.valid_client_secret(data["client_secret"]))
                  and isinstance(data["refresh_token"], str) and data["refresh_token"]
                  and isinstance(data["account"], str) and _EMAIL_RE.fullmatch(data["account"]))
        except (UnicodeDecodeError, ValueError):
            ok = False
        if not ok:
            self.audit("gmail_token_corrupt")
            self._forget()
            return
        REGISTRY.register(data["refresh_token"])
        self._saved = data
        self.state = "connected"

    def _save(self, data: dict) -> None:
        self.store.put(self.secret_name, json.dumps(data, separators=(",", ":")).encode("utf-8"))
        self._saved = data

    def _forget(self) -> None:
        self._saved = None
        self._access, self._access_until = None, 0.0
        try:
            self.store.delete(self.secret_name)
        except Exception:  # noqa: BLE001
            self.audit("gmail_store_error", op="delete")

    # ------------------------------------------------------------ estado
    def status(self) -> dict:
        with self._lock:
            return {"state": self.state,
                    "account": self._saved["account"] if self._saved else None}

    # ------------------------------------------------------------ conectar
    def begin_connect(self, client_id: str, client_secret: str | None) -> tuple[str, dict]:
        """Prepara el inicio de sesión. Devuelve (URL de autorización, contexto)."""
        with self._lock:
            if self._receiver is not None:
                raise oauth.OAuthError("busy")
            if not oauth.valid_client_id(client_id):
                raise oauth.OAuthError("bad_client_id")
            if client_secret is not None and not oauth.valid_client_secret(client_secret):
                raise oauth.OAuthError("bad_client_secret")
            if client_secret:
                REGISTRY.register(client_secret)
            state = secrets.token_urlsafe(32)
            verifier, challenge = oauth.new_pkce()
            receiver = oauth.LoopbackReceiver(state)
            self._receiver = receiver
            self.state = "connecting"
            url = oauth.build_auth_url(client_id, receiver.redirect_uri, state, challenge)
            self.audit("gmail_connect_started")
            return url, {"client_id": client_id, "client_secret": client_secret,
                         "verifier": verifier, "receiver": receiver}

    def cancel_connect(self) -> None:
        with self._lock:
            if self._receiver is not None:
                self._receiver.cancel()

    def finish_connect(self, ctx: dict, timeout: float = 300.0) -> dict:
        """Espera la respuesta del navegador y termina el inicio de sesión.

        Devuelve el estado final; añade "code" si algo ha fallado.
        """
        receiver: oauth.LoopbackReceiver = ctx["receiver"]
        tokens = None
        try:
            code = receiver.wait(timeout)
            tokens = oauth.exchange_code(
                self.client, client_id=ctx["client_id"], client_secret=ctx["client_secret"],
                code=code, verifier=ctx["verifier"], redirect_uri=receiver.redirect_uri)
            if not tokens["scope_ok"]:
                raise oauth.OAuthError("scope_mismatch")
            if tokens.get("missing_refresh"):
                raise oauth.OAuthError("no_refresh_token")
            account = self._profile_email(tokens["access_token"])
            data = {"v": 1, "client_id": ctx["client_id"], "client_secret": ctx["client_secret"],
                    "refresh_token": tokens["refresh_token"], "account": account}
            with self._lock:
                self._save(data)
                self._access = tokens["access_token"]
                self._access_until = time.monotonic() + tokens["expires_in"] - 60
                self.state = "connected"
            self.audit("gmail_connected", account_sha256=_account_hash(account))
            return self.status()
        except oauth.OAuthError as e:
            if tokens:  # tokens recibidos pero no aceptados: se revocan
                for t in (tokens.get("refresh_token"), tokens.get("access_token")):
                    if t:
                        try:
                            oauth.revoke(self.client, t)
                            break
                        except oauth.OAuthError:
                            continue
            with self._lock:
                self.state = "connected" if self._saved else "disconnected"
            self.audit("gmail_connect_failed", code=e.code)
            return {**self.status(), "code": e.code}
        except Exception as e:  # noqa: BLE001 - p. ej. Credential Manager
            with self._lock:
                self.state = "connected" if self._saved else "disconnected"
            self.audit("gmail_connect_failed", code="internal_error", error=type(e).__name__)
            return {**self.status(), "code": "internal_error"}
        finally:
            with self._lock:
                self._receiver = None

    def _profile_email(self, access_token: str) -> str:
        try:
            prof = self.client.get_json("gmail", "/gmail/v1/users/me/profile", bearer=access_token)
        except GoogleError as e:
            raise oauth.OAuthError(f"profile_{e.code}") from None
        email = prof.get("emailAddress")
        if not isinstance(email, str) or not _EMAIL_RE.fullmatch(email):
            raise oauth.OAuthError("bad_profile")
        return email

    # ------------------------------------------------------------ usar
    def access_token(self) -> str:
        """Token de acceso válido (lo renueva si hace falta). Lanza OAuthError."""
        with self._lock:
            if self._saved is None:
                raise oauth.OAuthError(self.state if self.state == "reconnect_needed"
                                       else "not_connected")
            if self._access and time.monotonic() < self._access_until:
                return self._access
            s = self._saved
            try:
                tokens = oauth.refresh_access(self.client, client_id=s["client_id"],
                                              client_secret=s["client_secret"],
                                              refresh_token=s["refresh_token"])
            except oauth.OAuthError as e:
                if e.code == "invalid_grant":
                    self._forget()
                    self.state = "reconnect_needed"
                    self.audit("gmail_token_invalid")
                    raise oauth.OAuthError("reconnect_needed") from None
                self.audit("gmail_refresh_failed", code=e.code)
                raise
            self._access = tokens["access_token"]
            self._access_until = time.monotonic() + tokens["expires_in"] - 60
            return self._access

    def invalidate_access(self) -> None:
        """El token de acceso fue rechazado (401): se pedirá otro la próxima vez."""
        with self._lock:
            self._access, self._access_until = None, 0.0

    # ------------------------------------------------------------ desconectar
    def disconnect(self) -> dict:
        with self._lock:
            if self._saved is None:
                self.state = "disconnected"
                return self.status()
            token = self._saved["refresh_token"]
            code = None
            try:
                oauth.revoke(self.client, token)
            except oauth.OAuthError as e:
                # invalid_token: ya no era válido; no hay nada que revocar.
                if e.code != "invalid_token":
                    code = "revoke_failed"
            self._forget()
            self.state = "disconnected"
            self.audit("gmail_disconnected", revoked=code is None)
            out = self.status()
            if code:
                out["code"] = code
            return out
