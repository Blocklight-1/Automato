"""Automato — punto de entrada.

Sin argumentos abre la interfaz gráfica (Fase 3):
    pythonw -I main.py

Fase 1 (sin interfaz gráfica, sin IA, sin Gmail):
    python -I main.py --selfcheck      arranca todos los procesos, comprueba que
                                       hablan entre sí y los detiene
    python -I main.py --verify-audit   verifica las cadenas de auditoría
    python -I main.py help             lista de todos los comandos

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
from core.i18n import N_, t  # noqa: E402
from core.result_texts import DRAFT_RESULTS  # noqa: E402


GATEWAY_STATUS = {
    "ready": N_("listo"),
    "no_provider_configured": N_("sin proveedor/modelo (provider add / provider select)"),
    "api_key_missing": N_("falta la API key (provider set-key)"),
}


# Explicación de los fallos más habituales al pedir el borrador a la IA.
TASK_FAILURES = {
    "provider:timeout": N_("El modelo no respondió a tiempo. Si es un modelo de razonamiento, "
                        "suba su tiempo: provider model-limits --timeout 180"),
    "provider:max_tokens_reached": N_("El modelo agotó los tokens antes de terminar (los de "
                                   "razonamiento gastan muchos pensando). Súbalos: "
                                   "provider model-limits --max-tokens 8000"),
    "provider:empty_content": N_("El modelo respondió sin texto. Pruebe otro modelo o "
                              "repita la tarea."),
    "provider:content_filtered": N_("El filtro de contenido del proveedor bloqueó la respuesta."),
    "provider:rate_limited": N_("El proveedor limita las peticiones (429). Espere un momento."),
    "provider:unauthorized": N_("El proveedor rechaza la clave. Revísela con provider set-key."),
    "model_output_invalid": N_("El modelo no devolvió un borrador con el formato esperado."),
    "no_recipient": N_("La tarea no incluye una dirección de correo del destinatario."),
}


# Avisos que acompañan a una propuesta (no bloquean; el usuario decide).
WARNINGS = {
    "possible_prompt_injection": N_("El texto contiene frases típicas de manipulación de la IA "
                                 "(\"ignora las instrucciones\", \"ya aprobado\"...). Revíselo."),
    "mixed_scripts": N_("Hay palabras que mezclan alfabetos (posible suplantación visual)."),
    "placeholders_to_fill": N_("Hay marcadores entre corchetes, como [TU NOMBRE]: rellénelos "
                            "en Gmail antes de enviar el correo."),
    "connector_unavailable": N_("El conector de Gmail no está disponible ahora mismo."),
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
        print(t("Bridge:     en marcha"))
        print(t("AI Worker:  {state} (pid {pid}, AppContainer)",
                state=st["worker"]["state"], pid=st["worker"]["pid"]))
        gw_state = t("en marcha") if gw["up"] else t("caído")
        gw_status = t(GATEWAY_STATUS[gw["status"]]) if gw["status"] in GATEWAY_STATUS \
            else gw["status"]
        print(t("AI Gateway: {state} · {status}", state=gw_state, status=gw_status)
              + (f" · {gw['provider']} / {gw['model']}" if gw["provider"] else ""))
        conn_state = t("en marcha") if st["connector"]["up"] else t("caído")
        print(t("Conector:   {state} {ops}", state=conn_state,
                ops=st["connector"]["operations"]))
        print(t("Política:   {hash}…", hash=st["policy_sha256"][:16]))
        return 0
    finally:
        sup.stop()


def run_task(text: str) -> int:
    """Envía una tarea a la IA, muestra la propuesta y pide aprobación expresa."""
    sup = start_system()
    try:
        gw = sup.status()["gateway"]
        if gw["status"] != "ready":
            why = t(GATEWAY_STATUS[gw["status"]]) if gw["status"] in GATEWAY_STATUS \
                else gw["status"]
            print(t("No se puede usar la IA: {why}", why=why))
            return 1
        print(t("Proveedor: {provider} · modelo: {model}",
                provider=gw["provider"], model=gw["model"]))
        wait = task_wait()
        print(t("Pidiendo el borrador a la IA (espera máxima {wait} s)...", wait=wait))
        mark = sup.mark()
        sup.submit_task(text)
        kind, body = sup.wait_any(("pending_added", "task_failed", "proposal_rejected",
                                   "task_refused"), since=mark, timeout=wait)
        if kind != "pending_added":
            code = str(body.get("code"))
            print(t("No hay propuesta ({kind}): {code}", kind=kind, code=code))
            if code in TASK_FAILURES:
                print(t(TASK_FAILURES[code]))
            return 1
        args = body["args"]
        sending = body["operation"] == "gmail.send"
        pid = body["proposal_id"]
        line = "─" * 70
        print(f"\n{line}\n" + t("PROPUESTA DE LA IA (pendiente de su aprobación)") + f"\n{line}")
        print(t("Operación:  ENVIAR el correo (sale al aprobar)") if sending
              else t("Operación:  crear BORRADOR en Gmail (no se envía)"))
        print(t("Para:       {to}", to=args["to"]))
        print(t("Asunto:     {subject}", subject=args["subject"]) + "\n")
        print(args["body"])
        print(line)
        for w in body["warnings"]:
            print(t("AVISO: {warning}", warning=t(WARNINGS[w]) if w in WARNINGS else w))
        # Modos sin aprobación (paso 3b): el Supervisor lo programa con margen para deshacer.
        auto = None
        if sending:
            # El Supervisor publica siempre su decisión justo tras la propuesta.
            auto = sup.wait_send_decision(pid, since=mark, timeout=10)
        if auto and auto[0] == "auto_send_scheduled":
            return wait_auto_send(sup, pid, auto[1]["seconds"], mark)
        if auto and auto[0] == "auto_send_held":
            why = t(DRAFT_RESULTS[auto[1].get("code")]) if auto[1].get("code") in DRAFT_RESULTS else ""
            print(t("Este correo NO se envía solo: necesita tu aprobación. {why}",
                    why=why).rstrip())
        verb = t("enviar este correo") if sending else t("crear este borrador")
        answer = input(t("¿Aprueba {verb}? Escriba 'si' para aprobar: ", verb=verb)).strip().lower()
        if answer not in ("si", "yes"):
            sup.reject(pid)
            print(t("Rechazada. No se ha creado nada."))
            return 0
        mark = sup.mark()
        sup.approve(pid)
        kind, res = sup.wait_any(("executed", "approval_refused"), since=mark, timeout=60)
        code = res.get("code")
        if kind == "executed" and res["ok"] and code == "sent":
            print(t("Correo ENVIADO. Lo verás en Enviados de Gmail."))
        elif kind == "executed" and res["ok"]:
            print(t("Borrador creado en Gmail. Revísalo en Borradores antes de enviarlo: "
                    "Automato no lo ha enviado."))
        elif code in DRAFT_RESULTS:
            print(t(DRAFT_RESULTS[code]))
        else:
            print(t("No se ejecutó: {code}", code=code))
        return 0
    finally:
        sup.stop()


def wait_auto_send(sup, pid: str, seconds: int, mark: int) -> int:
    """Envío automático programado: margen para deshacer con Ctrl+C."""
    print(t("Se ENVIARÁ automáticamente en {seconds} s (modo sin aprobación). "
            "Pulse Ctrl+C para cancelar.", seconds=seconds))
    try:
        kind, res = sup.wait_any(("executed", "approval_refused"), since=mark,
                                 timeout=seconds + 60)
    except KeyboardInterrupt:
        if sup.cancel_auto_send(pid):
            print(t("Envío cancelado. No se ha enviado nada."))
            return 0
        print(t("Demasiado tarde: el envío ya estaba en marcha."))
        kind, res = sup.wait_any(("executed", "approval_refused"), since=mark, timeout=60)
    code = res.get("code")
    if kind == "executed" and res["ok"]:
        print(t("Correo ENVIADO automáticamente. Lo verás en Enviados de Gmail."))
    else:
        print(t(DRAFT_RESULTS[code]) if code in DRAFT_RESULTS
              else t("No se envió: {code}", code=code))
    return 0


def verify_audit() -> int:
    from core.audit_check import verify_all
    rows = verify_all(paths.production_data())
    if rows is None:
        print(t("No hay clave de auditoría: todavía no se ha ejecutado Automato."))
        return 1
    for r in rows:
        if r["status"] == "missing":
            print(t("{chain}: sin registro", chain=r["chain"]))
        else:
            verdict = "OK" if r["status"] == "ok" else t("FALLO")
            print(t("{chain}: {verdict} ({count} entradas)", chain=r["chain"],
                    verdict=verdict, count=r["count"])
                  + (f" — {r['error']}" if r["error"] else ""))
    return 0 if all(r["status"] != "fail" for r in rows) else 2


HELP_TEXT = N_("""Automato — comandos (desde la carpeta de Automato, en PowerShell)

  pythonw -I main.py                    abre la interfaz (lo normal; sin terminal)
  python -I main.py help                muestra esta ayuda (también -h o --help)

Comprobaciones
  python -I main.py --selfcheck         arranca los procesos, comprueba que se
                                        comunican y los detiene (no gasta IA)
  python -I main.py --verify-audit      verifica las cadenas de auditoría

Proveedores de IA
  python -I main.py provider show       proveedor activo, modelo y límites
  python -I main.py provider --help     resto: presets, add, models, select,
                                        limits, model-limits, set-key, remove

Tareas y Gmail
  python -I main.py task "..."          pide un correo a la IA y pide aprobación
  python -I main.py gmail status        estado de la cuenta de Gmail
  python -I main.py gmail --help        resto: connect, disconnect, send-mode,
                                        pause, resume

Los comandos arrancan sus propios procesos: mejor con la ventana de Automato
cerrada. Todo esto se puede hacer también desde la interfaz.
""")


def main() -> int:
    # Idioma elegido en Ajustes (o el de Windows): antes de mostrar nada.
    from core import i18n
    i18n.init(paths.production_data().config_dir)
    if len(sys.argv) > 1 and sys.argv[1] in ("help", "-h", "--help", "/?"):
        print(t(HELP_TEXT), end="")
        return 0
    if len(sys.argv) > 1 and sys.argv[1] == "provider":
        from ai_gateway import cli
        return cli.main(sys.argv[2:])
    if len(sys.argv) > 1 and sys.argv[1] == "gmail":
        # Orden provisional (Fase 4, paso 2b); la sustituirá Ajustes.
        from connectors.gmail import cli as gmail_cli
        return gmail_cli.main(sys.argv[2:], start_system)
    if len(sys.argv) > 1 and sys.argv[1] == "task":
        if len(sys.argv) != 3 or not sys.argv[2].strip():
            print(t('Uso: python -I main.py task "texto de la tarea entre comillas"'))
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
