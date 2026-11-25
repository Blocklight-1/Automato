"""Automato — punto de entrada.

Sin argumentos abre la interfaz gráfica (Fase 3):
    pythonw -I main.py

Fase 1 (sin interfaz gráfica, sin IA, sin Gmail):
    python -I main.py --selfcheck      arranca todos los procesos, comprueba que
                                       hablan entre sí y los detiene
    python -I main.py --verify-audit   verifica las cadenas de auditoría

Fase 2 (proveedores de IA):
    python -I main.py provider show    proveedor activo, modelo y límites
    python -I main.py provider --help  resto de comandos
    python -I main.py task "..."       pide un borrador a la IA y solicita aprobación
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import argparse  # noqa: E402

from core import paths  # noqa: E402


GATEWAY_STATUS = {
    "ready": "listo",
    "no_provider_configured": "sin proveedor/modelo (provider add / provider select)",
    "api_key_missing": "falta la API key (provider set-key)",
}


# Explicación de los fallos más habituales al pedir el borrador a la IA.
TASK_FAILURES = {
    "provider:timeout": "El modelo no respondió a tiempo. Si es un modelo de razonamiento, "
                        "suba su tiempo: provider model-limits --timeout 180",
    "provider:max_tokens_reached": "El modelo agotó los tokens antes de terminar (los de "
                                   "razonamiento gastan muchos pensando). Súbalos: "
                                   "provider model-limits --max-tokens 8000",
    "provider:empty_content": "El modelo respondió sin texto. Pruebe otro modelo o "
                              "repita la tarea.",
    "provider:content_filtered": "El filtro de contenido del proveedor bloqueó la respuesta.",
    "provider:rate_limited": "El proveedor limita las peticiones (429). Espere un momento.",
    "provider:unauthorized": "El proveedor rechaza la clave. Revísela con provider set-key.",
    "model_output_invalid": "El modelo no devolvió un borrador con el formato esperado.",
    "no_recipient": "La tarea no incluye una dirección de correo del destinatario.",
}


# Avisos que acompañan a una propuesta (no bloquean; el usuario decide).
WARNINGS = {
    "possible_prompt_injection": "El texto contiene frases típicas de manipulación de la IA "
                                 "(\"ignora las instrucciones\", \"ya aprobado\"...). Revíselo.",
    "mixed_scripts": "Hay palabras que mezclan alfabetos (posible suplantación visual).",
    "placeholders_to_fill": "Hay marcadores entre corchetes, como [TU NOMBRE]: rellénelos "
                            "en Gmail antes de enviar el correo.",
    "connector_unavailable": "El conector de Gmail no está disponible ahora mismo.",
}


# Resultado de crear el borrador en Gmail (Fase 4, paso 3).
DRAFT_RESULTS = {
    "not_implemented": "Aprobación válida, pero este conector no crea borradores: "
                       "no se ha creado nada.",
    "gmail_not_connected": "Gmail no está conectado: no se ha creado nada. "
                           "Conéctalo con: python -I main.py gmail connect",
    "gmail_reconnect_needed": "Google ha invalidado el permiso (p. ej., cambio de contraseña): "
                              "no se ha creado nada. Vuelve a conectar con: "
                              "python -I main.py gmail connect",
    "gmail_auth_failed": "No se pudo renovar el acceso a Gmail: no se ha creado nada. "
                         "Inténtalo más tarde.",
    "gmail_forbidden": "Gmail rechazó la operación (permiso insuficiente): no se ha creado nada.",
    "gmail_rate_limited": "Gmail limita las peticiones ahora mismo: no se ha creado nada. "
                          "Espera un momento.",
    "gmail_unsafe_content": "El contenido no superó la comprobación final del conector: "
                            "no se ha creado nada.",
    "gmail_unavailable": "Gmail no respondió con claridad: el borrador PODRÍA haberse creado. "
                         "Revisa tus Borradores antes de repetir la tarea.",
    "gmail_error": "Gmail rechazó la petición: no se ha creado nada.",
    # Envío (paso 3b)
    "gmail_send_uncertain": "Gmail no respondió con claridad: el correo PODRÍA haberse "
                            "enviado. Revisa Enviados antes de repetir.",
    "send_disabled": "El modo de envío es 'borrador': no se ha enviado nada.",
    "auto_not_allowed": "El modo de envío no permite enviar este correo sin aprobación.",
    "auto_with_warnings": "El correo lleva avisos: no se envía sin tu aprobación.",
    "sending_paused": "Los envíos automáticos están en pausa: no se ha enviado nada.",
    "hourly_send_limit": "Se ha alcanzado tu límite de envíos por hora: no se ha enviado nada.",
    "daily_send_limit": "Se ha alcanzado tu límite de envíos por día: no se ha enviado nada.",
    "send_log_corrupt": "El registro de envíos está dañado: por seguridad no se envía nada.",
}


def task_wait() -> int:
    """Espera máxima de una tarea según los límites del modelo activo."""
    from ai_gateway import providers_config as pc
    cfg = pc.load(paths.production_data().config_dir)
    active = cfg.active()
    return pc.task_wait_seconds(pc.effective_limits(cfg.limits, active[1] if active else None))


def start_system():
    from core.supervisor import start_production
    return start_production()


def selfcheck() -> int:
    """Comprueba que todos los procesos arrancan y se comunican.
    No hace ninguna petición al proveedor de IA (no gasta cupo)."""
    sup = start_system()
    try:
        st = sup.status()
        gw = st["gateway"]
        print("Bridge:     en marcha")
        print(f"AI Worker:  {st['worker']['state']} (pid {st['worker']['pid']}, AppContainer)")
        print(f"AI Gateway: {'en marcha' if gw['up'] else 'caído'} · "
              f"{GATEWAY_STATUS.get(gw['status'], gw['status'])}"
              + (f" · {gw['provider']} / {gw['model']}" if gw["provider"] else ""))
        print(f"Conector:   {'en marcha' if st['connector']['up'] else 'caído'} "
              f"{st['connector']['operations']}")
        print(f"Política:   {st['policy_sha256'][:16]}…")
        return 0
    finally:
        sup.stop()


def run_task(text: str) -> int:
    """Envía una tarea a la IA, muestra la propuesta y pide aprobación expresa."""
    sup = start_system()
    try:
        gw = sup.status()["gateway"]
        if gw["status"] != "ready":
            print(f"No se puede usar la IA: {GATEWAY_STATUS.get(gw['status'], gw['status'])}")
            return 1
        print(f"Proveedor: {gw['provider']} · modelo: {gw['model']}")
        wait = task_wait()
        print(f"Pidiendo el borrador a la IA (espera máxima {wait} s)...")
        mark = sup.mark()
        sup.submit_task(text)
        kind, body = sup.wait_any(("pending_added", "task_failed", "proposal_rejected",
                                   "task_refused"), since=mark, timeout=wait)
        if kind != "pending_added":
            code = str(body.get("code"))
            print(f"No hay propuesta ({kind}): {code}")
            if code in TASK_FAILURES:
                print(TASK_FAILURES[code])
            return 1
        args = body["args"]
        sending = body["operation"] == "gmail.send"
        pid = body["proposal_id"]
        line = "─" * 70
        print(f"\n{line}\nPROPUESTA DE LA IA (pendiente de su aprobación)\n{line}")
        print("Operación:  ENVIAR el correo (sale al aprobar)" if sending
              else "Operación:  crear BORRADOR en Gmail (no se envía)")
        print(f"Para:       {args['to']}")
        print(f"Asunto:     {args['subject']}\n")
        print(args["body"])
        print(line)
        for w in body["warnings"]:
            print(f"AVISO: {WARNINGS.get(w, w)}")
        # Modos sin aprobación (paso 3b): el Supervisor lo programa con margen para deshacer.
        auto = None
        if sending:
            from core import permissions
            mode = permissions.load_policy(paths.production_data().policy_file).sending["mode"]
            if mode in ("auto_manual", "auto_all"):
                # El Supervisor publica uno de los dos eventos justo tras la propuesta.
                auto = sup.wait_any(("auto_send_scheduled", "auto_send_held"), since=mark,
                                    timeout=10)
        if auto and auto[0] == "auto_send_scheduled":
            return wait_auto_send(sup, pid, auto[1]["seconds"], mark)
        if auto and auto[0] == "auto_send_held":
            print("Este correo NO se envía solo (lleva avisos o la pausa está activa): "
                  "necesita tu aprobación.")
        verb = "enviar este correo" if sending else "crear este borrador"
        answer = input(f"¿Aprueba {verb}? Escriba 'si' para aprobar: ").strip().lower()
        if answer != "si":
            sup.reject(pid)
            print("Rechazada. No se ha creado nada.")
            return 0
        mark = sup.mark()
        sup.approve(pid)
        kind, res = sup.wait_any(("executed", "approval_refused"), since=mark, timeout=60)
        code = res.get("code")
        if kind == "executed" and res["ok"] and code == "sent":
            print("Correo ENVIADO. Lo verás en Enviados de Gmail.")
        elif kind == "executed" and res["ok"]:
            print("Borrador creado en Gmail. Revísalo en Borradores antes de enviarlo: "
                  "Automato no lo ha enviado.")
        elif code in DRAFT_RESULTS:
            print(DRAFT_RESULTS[code])
        else:
            print(f"No se ejecutó: {code}")
        return 0
    finally:
        sup.stop()


def wait_auto_send(sup, pid: str, seconds: int, mark: int) -> int:
    """Envío automático programado: margen para deshacer con Ctrl+C."""
    print(f"Se ENVIARÁ automáticamente en {seconds} s (modo sin aprobación). "
          "Pulse Ctrl+C para cancelar.")
    try:
        kind, res = sup.wait_any(("executed", "approval_refused"), since=mark,
                                 timeout=seconds + 60)
    except KeyboardInterrupt:
        if sup.cancel_auto_send(pid):
            print("Envío cancelado. No se ha enviado nada.")
            return 0
        print("Demasiado tarde: el envío ya estaba en marcha.")
        kind, res = sup.wait_any(("executed", "approval_refused"), since=mark, timeout=60)
    code = res.get("code")
    if kind == "executed" and res["ok"]:
        print("Correo ENVIADO automáticamente. Lo verás en Enviados de Gmail.")
    else:
        print(DRAFT_RESULTS.get(code, f"No se envió: {code}"))
    return 0


def verify_audit() -> int:
    from core.audit_check import verify_all
    rows = verify_all(paths.production_data())
    if rows is None:
        print("No hay clave de auditoría: todavía no se ha ejecutado Automato.")
        return 1
    for r in rows:
        if r["status"] == "missing":
            print(f"{r['chain']}: sin registro")
        else:
            print(f"{r['chain']}: {'OK' if r['status'] == 'ok' else 'FALLO'} ({r['count']} entradas)"
                  + (f" — {r['error']}" if r["error"] else ""))
    return 0 if all(r["status"] != "fail" for r in rows) else 2


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "provider":
        from ai_gateway import cli
        return cli.main(sys.argv[2:])
    if len(sys.argv) > 1 and sys.argv[1] == "gmail":
        # Orden provisional (Fase 4, paso 2b); la sustituirá Ajustes.
        from connectors.gmail import cli as gmail_cli
        return gmail_cli.main(sys.argv[2:], start_system)
    if len(sys.argv) > 1 and sys.argv[1] == "task":
        if len(sys.argv) != 3 or not sys.argv[2].strip():
            print('Uso: python -I main.py task "texto de la tarea entre comillas"')
            return 1
        return run_task(sys.argv[2])
    ap = argparse.ArgumentParser(prog="automato")
    ap.add_argument("--selfcheck", action="store_true")
    ap.add_argument("--verify-audit", action="store_true")
    args = ap.parse_args()
    if args.selfcheck:
        return selfcheck()
    if args.verify_audit:
        return verify_audit()
    from gui import app
    return app.run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
