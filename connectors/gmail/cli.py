"""Orden provisional y oculta para la cuenta de Gmail (Fase 4, paso 2b).

    python -I main.py gmail status
    python -I main.py gmail connect [--from-clipboard]
    python -I main.py gmail disconnect

La sustituirán las pantallas de Ajustes (paso 4). Arranca el sistema completo:
el Supervisor habla con el conector, comprueba la página de Google y la abre
en el navegador. El identificador del cliente no es secreto. El secreto del
cliente se lee oculto, como las API keys: la documentación de Google lo da por
opcional en escritorio, pero en la prueba real (2026-11-25) Google respondió
`invalid_request` sin él, así que se pide siempre.
"""
from __future__ import annotations

import argparse
import getpass

from connectors.gmail import oauth

STATE_TEXT = {
    "disconnected": "sin conectar",
    "connecting": "conectando...",
    "connected": "conectada",
    "reconnect_needed": "hay que volver a conectarla (Google invalidó el permiso)",
    "unavailable": "el conector de Gmail no está disponible",
}

CODE_TEXT = {
    "user_denied": "Has rechazado el permiso en la página de Google. No se ha conectado nada.",
    "timeout": "No llegó la respuesta de Google en 5 minutos. Vuelve a intentarlo.",
    "cancelled": "Inicio de sesión cancelado.",
    "state_mismatch": "La respuesta que llegó no corresponde a este inicio de sesión "
                      "(posible intento de suplantación). No se ha conectado nada.",
    "bad_callback": "Google devolvió una respuesta con formato inesperado.",
    "scope_mismatch": "Google no concedió exactamente el permiso pedido (gmail.compose). "
                      "Se han revocado los tokens y no se ha guardado nada. Si en la página "
                      "de Google desmarcaste la casilla del permiso, repítelo marcándola.",
    "no_refresh_token": "Google no entregó el token de renovación. Se ha revocado lo recibido.",
    "invalid_client": "Google no reconoce el cliente. Revisa el ID de cliente (y el secreto, "
                      "si lo usas).",
    "unauthorized_client": "El cliente no está autorizado para este flujo. Comprueba que es "
                           "de tipo 'Aplicación de escritorio'.",
    "invalid_request": "Google rechazó la petición (invalid_request). Revisa que el secreto "
                       "del cliente sea el del JSON descargado de Google Cloud.",
    "invalid_grant": "Google rechazó el código de autorización. Vuelve a intentarlo.",
    "busy": "Ya hay un inicio de sesión en curso.",
    "bad_client_id": "El ID de cliente no tiene el formato de Google "
                     "(...apps.googleusercontent.com).",
    "bad_client_secret": "El secreto del cliente no tiene un formato válido.",
    "revoke_failed": "No se pudo revocar el permiso en Google (se ha borrado igualmente en "
                     "este equipo). Revócalo a mano en https://myaccount.google.com/permissions",
    "auth_url_invalid": "El Supervisor rechazó la página de Google que preparó el conector. "
                        "No se ha abierto nada.",
    "internal_error": "Error interno (Credential Manager). Revisa los registros.",
}


class CliError(Exception):
    pass


def explain(code: str | None) -> str:
    if not code:
        return ""
    return CODE_TEXT.get(code, f"Error: {code}")


def print_state(st: dict) -> None:
    text = STATE_TEXT.get(st.get("state"), st.get("state"))
    acc = f" ({st['account']})" if st.get("account") else ""
    print(f"Cuenta de Gmail: {text}{acc}")
    if st.get("code"):
        print(explain(st["code"]))


def read_client_id(ask=input) -> str:
    print("Pega el ID de cliente de Google (termina en .apps.googleusercontent.com):")
    cid = ask("ID de cliente: ").strip()
    if not oauth.valid_client_id(cid):
        raise CliError(explain("bad_client_id"))
    return cid


def read_client_secret(from_clipboard: bool, read=getpass.getpass) -> str:
    from ai_gateway.cli import CliError as KeyError_, obtain_key
    try:
        secret = obtain_key("Secreto del cliente: ", from_clipboard, read)
    except KeyError_ as e:
        raise CliError(str(e)) from None
    if not oauth.valid_client_secret(secret):
        raise CliError(explain("bad_client_secret"))
    return secret


def connect(sup, client_id: str, client_secret: str | None, wait: float = 320.0) -> int:
    st = sup.gmail_status()
    if st["state"] == "connected":
        print_state(st)
        print("Ya hay una cuenta conectada. Desconéctala primero: "
              "python -I main.py gmail disconnect")
        return 1
    mark = sup.mark()
    sup.gmail_connect(client_id, client_secret)
    try:
        kind, body = sup.wait_any(("gmail_auth_opened", "gmail_auth_refused", "gmail_state"),
                                  since=mark, timeout=30)
        if kind == "gmail_auth_refused":
            print(explain(body.get("code")))
            return 1
        if kind == "gmail_state":
            print_state(body)
            return 1
        print("Se ha abierto la página de Google en tu navegador.")
        print("Inicia sesión con la cuenta de PRUEBAS y concede el permiso.")
        print("(Tienes 5 minutos. Ctrl+C para cancelar.)")
        st = sup.wait_for("gmail_state", since=mark, timeout=wait)
    except KeyboardInterrupt:
        sup.gmail_cancel()
        st = sup.wait_for("gmail_state", since=mark, timeout=10)
    print_state(st)
    return 0 if st.get("state") == "connected" else 1


def disconnect(sup, ask=input) -> int:
    st = sup.gmail_status()
    if st["state"] != "connected":
        print_state(st)
        return 0
    print_state(st)
    if ask("Se revocará el permiso en Google y se borrará el token. "
           "Escribe 'si' para continuar: ").strip().lower() != "si":
        print("Cancelado. No se ha cambiado nada.")
        return 0
    st = sup.gmail_disconnect()
    print_state(st)
    return 0 if not st.get("code") else 1


def main(argv: list[str], start_system) -> int:
    ap = argparse.ArgumentParser(prog="automato gmail",
                                 description="Cuenta de Gmail (orden provisional).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help="estado de la cuenta")
    c = sub.add_parser("connect", help="conectar una cuenta (abre el navegador)")
    c.add_argument("--from-clipboard", action="store_true",
                   help="leer el secreto del portapapeles (y vaciarlo) ANTES de pedir el ID")
    sub.add_parser("disconnect", help="revocar el permiso y borrar el token")
    args = ap.parse_args(argv)
    try:
        client_id = secret = None
        if args.cmd == "connect":
            if args.from_clipboard:
                # El secreto primero: después, el ID se pega y ocuparía el portapapeles.
                secret = read_client_secret(True)
                client_id = read_client_id()
            else:
                client_id = read_client_id()
                secret = read_client_secret(False)
        sup = start_system()
        try:
            if args.cmd == "status":
                print_state(sup.gmail_status())
                return 0
            if args.cmd == "connect":
                return connect(sup, client_id, secret)
            return disconnect(sup)
        finally:
            sup.stop()
    except CliError as e:
        print(e)
        return 1
