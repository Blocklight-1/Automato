"""Orden provisional y oculta para la cuenta de Gmail (Fase 4, paso 2b).

    python -I main.py gmail status
    python -I main.py gmail connect [--from-clipboard]
    python -I main.py gmail disconnect
    python -I main.py gmail send-mode [MODO] [--max-per-hour N] [--max-per-day N] [--undo S]
    python -I main.py gmail pause | resume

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
from core.i18n import N_, t

STATE_TEXT = {
    "disconnected": N_("sin conectar"),
    "connecting": N_("conectando..."),
    "connected": N_("conectada"),
    "reconnect_needed": N_("hay que volver a conectarla (Google invalidó el permiso)"),
    "unavailable": N_("el conector de Gmail no está disponible"),
}

CODE_TEXT = {
    "user_denied": N_("Has rechazado el permiso en la página de Google. No se ha conectado nada."),
    "timeout": N_("No llegó la respuesta de Google en 5 minutos. Vuelve a intentarlo."),
    "cancelled": N_("Inicio de sesión cancelado."),
    "state_mismatch": N_("La respuesta que llegó no corresponde a este inicio de sesión "
                      "(posible intento de suplantación). No se ha conectado nada."),
    "bad_callback": N_("Google devolvió una respuesta con formato inesperado."),
    "scope_mismatch": N_("Google no concedió exactamente el permiso pedido (gmail.compose). "
                      "Se han revocado los tokens y no se ha guardado nada. Si en la página "
                      "de Google desmarcaste la casilla del permiso, repítelo marcándola."),
    "no_refresh_token": N_("Google no entregó el token de renovación. Se ha revocado lo recibido."),
    "invalid_client": N_("Google no reconoce el cliente. Revisa el ID de cliente (y el secreto, "
                      "si lo usas)."),
    "unauthorized_client": N_("El cliente no está autorizado para este flujo. Comprueba que es "
                           "de tipo 'Aplicación de escritorio'."),
    "invalid_request": N_("Google rechazó la petición (invalid_request). Revisa que el secreto "
                       "del cliente sea el del JSON descargado de Google Cloud."),
    "invalid_grant": N_("Google rechazó el código de autorización. Vuelve a intentarlo."),
    "busy": N_("Ya hay un inicio de sesión en curso."),
    "bad_client_id": N_("El ID de cliente no tiene el formato de Google "
                     "(...apps.googleusercontent.com)."),
    "bad_client_secret": N_("El secreto del cliente no tiene un formato válido."),
    "revoke_failed": N_("No se pudo revocar el permiso en Google (se ha borrado igualmente en "
                     "este equipo). Revócalo a mano en https://myaccount.google.com/permissions"),
    "auth_url_invalid": N_("El Supervisor rechazó la página de Google que preparó el conector. "
                        "No se ha abierto nada."),
    "internal_error": N_("Error interno (Credential Manager). Revisa los registros."),
}


MODE_TEXT = {
    "draft": N_("borrador con aprobación (tú lo envías desde Gmail) — por defecto"),
    "approve_send": N_("aprobar = enviar"),
    "auto_manual": N_("tus correos manuales se envían sin aprobación; los de la IA, con ella"),
    "auto_all": N_("todo se envía sin aprobación, también lo que redacta la IA"),
}

AUTO_ALL_DISCLAIMER = N_(
    "⚠ AVISO — Envío sin aprobación\n"
    "Automato enviará en tu nombre correos que NO habrás revisado, también los que\n"
    "redacta la IA. Un correo enviado no se puede recuperar. Los que lleven avisos\n"
    "de los filtros esperarán tu aprobación. Tú eres responsable de lo que se envía\n"
    "(incluida la protección de datos y las normas contra el spam).")

AUTO_MANUAL_NOTE = N_("Nota: los correos que escribas tú se enviarán sin pedirte confirmación "
                    "(con el margen para deshacer).")

TIPS = N_(
    "Consejos (puedes ignorarlos):\n"
    "  · Empieza con 10 por hora y 50 al día; súbelos cuando confíes en el modo.\n"
    "  · 0 significa sin límite: un error podría enviar muchos correos antes de que lo veas.\n"
    "  · Gmail tiene sus propios límites y puede bloquear temporalmente el envío si se superan.\n"
    "  · Un margen para deshacer de 30 s da tiempo a cancelar un envío automático.")


class CliError(Exception):
    pass


def explain(code: str | None) -> str:
    if not code:
        return ""
    text = CODE_TEXT.get(code)
    return t(text) if text else t("Error: {code}", code=code)


def print_state(st: dict) -> None:
    raw = STATE_TEXT.get(st.get("state"))
    text = t(raw) if raw else st.get("state")
    acc = f" ({st['account']})" if st.get("account") else ""
    print(t("Cuenta de Gmail: {text}{acc}", text=text, acc=acc))
    if st.get("code"):
        print(explain(st["code"]))


def read_client_id(ask=input) -> str:
    print(t("Pega el ID de cliente de Google (termina en .apps.googleusercontent.com):"))
    cid = ask(t("ID de cliente: ")).strip()
    if not oauth.valid_client_id(cid):
        raise CliError(explain("bad_client_id"))
    return cid


def read_client_secret(from_clipboard: bool, read=getpass.getpass) -> str:
    from ai_gateway.cli import CliError as KeyError_, obtain_key
    try:
        secret = obtain_key(t("Secreto del cliente: "), from_clipboard, read)
    except KeyError_ as e:
        raise CliError(str(e)) from None
    if not oauth.valid_client_secret(secret):
        raise CliError(explain("bad_client_secret"))
    return secret


def connect(sup, client_id: str, client_secret: str | None, wait: float = 320.0) -> int:
    st = sup.gmail_status()
    if st["state"] == "connected":
        print_state(st)
        print(t("Ya hay una cuenta conectada. Desconéctala primero: "
                "python -I main.py gmail disconnect"))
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
        print(t("Se ha abierto la página de Google en tu navegador."))
        print(t("Inicia sesión con la cuenta de PRUEBAS y concede el permiso."))
        print(t("(Tienes 5 minutos. Ctrl+C para cancelar.)"))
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
    if ask(t("Se revocará el permiso en Google y se borrará el token. "
             "Escribe 'si' para continuar: ")).strip().lower() not in ("si", "yes"):
        print(t("Cancelado. No se ha cambiado nada."))
        return 0
    st = sup.gmail_disconnect()
    print_state(st)
    return 0 if not st.get("code") else 1


def print_sending(sending: dict) -> None:
    lim = lambda n: t("sin límite") if n == 0 else str(n)  # noqa: E731
    print(t("Modo de envío: {mode} — {text}", mode=sending["mode"],
            text=t(MODE_TEXT[sending["mode"]])))
    print(t("Límites: {hour} por hora · {day} al día · margen para deshacer {undo} s",
            hour=lim(sending["max_per_hour"]), day=lim(sending["max_per_day"]),
            undo=sending["undo_seconds"]))
    if sending["paused"]:
        print(t("Envíos automáticos: EN PAUSA"))


def _policy_file():
    from core import paths, winsec
    data = paths.production_data()
    if winsec.appdata_redirection(data.root):
        raise CliError(t("Esta terminal redirige AppData (aplicación empaquetada). Ejecuta la "
                         "orden desde PowerShell normal."))
    if not data.policy_file.exists():
        raise CliError(t("Todavía no hay política: abre Automato una vez (o ejecuta "
                         "python -I main.py --selfcheck)."))
    return data


def change_sending(changes: dict, ask=input, data=None, audit_key: str | None = None) -> int:
    """Cambia el modo/límites de envío. Las pruebas pasan `data` y una clave de
    auditoría de prueba: nunca tocan la política ni la auditoría reales."""
    from core import permissions
    from core import validation as v
    from core.audit_log import AuditLog
    data = data or _policy_file()
    current = permissions.load_policy(data.policy_file).sending
    if not changes:
        print_sending(current)
        print(t(TIPS))
        return 0
    new_mode = changes.get("mode", current["mode"])
    if new_mode == "auto_all" and current["mode"] != "auto_all":
        print(t(AUTO_ALL_DISCLAIMER))
        if ask(t("Escribe 'acepto' para activarlo: ")).strip().lower() not in ("acepto", "accept"):
            print(t("Cancelado. No se ha cambiado nada."))
            return 1
    elif new_mode == "auto_manual" and current["mode"] != "auto_manual":
        print(t(AUTO_MANUAL_NOTE))
    try:
        before, after = permissions.set_sending(data.policy_file, **changes)
    except v.ValidationError as e:
        raise CliError(t("Valor no válido ({code}).", code=e.code)) from None
    if before != after:
        kwargs = {"key_name": audit_key} if audit_key else {}
        audit = AuditLog.open(data.audit_dir / "config.jsonl", "config", **kwargs)
        audit.write("policy_sending_changed", before=before, after=after)
    print_sending(after)
    if any(k in changes for k in ("max_per_hour", "max_per_day", "undo_seconds")):
        print(t(TIPS))
    return 0


def main(argv: list[str], start_system) -> int:
    ap = argparse.ArgumentParser(prog="automato gmail",
                                 description=t("Cuenta de Gmail (orden provisional)."))
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help=t("estado de la cuenta"))
    c = sub.add_parser("connect", help=t("conectar una cuenta (abre el navegador)"))
    c.add_argument("--from-clipboard", action="store_true",
                   help=t("leer el secreto del portapapeles (y vaciarlo) ANTES de pedir el ID"))
    sub.add_parser("disconnect", help=t("revocar el permiso y borrar el token"))
    from core.permissions import SEND_MODES
    sm = sub.add_parser("send-mode", help=t("ver o cambiar el modo de envío y sus límites"))
    sm.add_argument("mode", nargs="?", choices=SEND_MODES)
    sm.add_argument("--max-per-hour", type=int, help=t("0 = sin límite"))
    sm.add_argument("--max-per-day", type=int, help=t("0 = sin límite"))
    sm.add_argument("--undo", type=int, help=t("segundos para deshacer (0-120)"))
    sub.add_parser("pause", help=t("pausar los envíos automáticos"))
    sub.add_parser("resume", help=t("reanudar los envíos automáticos"))
    args = ap.parse_args(argv)
    try:
        if args.cmd == "send-mode":
            changes = {k: val for k, val in (("mode", args.mode),
                                             ("max_per_hour", args.max_per_hour),
                                             ("max_per_day", args.max_per_day),
                                             ("undo_seconds", args.undo)) if val is not None}
            return change_sending(changes)
        if args.cmd in ("pause", "resume"):
            return change_sending({"paused": args.cmd == "pause"})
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
