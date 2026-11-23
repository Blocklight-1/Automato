"""Automato — punto de entrada.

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

from core import paths, secrets_store  # noqa: E402
from core.audit_log import KEY_NAME, verify_file  # noqa: E402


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


def task_wait() -> int:
    """Espera máxima de una tarea según los límites del modelo activo."""
    from ai_gateway import providers_config as pc
    cfg = pc.load(paths.production_data().config_dir)
    active = cfg.active()
    return pc.task_wait_seconds(pc.effective_limits(cfg.limits, active[1] if active else None))


def start_system():
    from core.supervisor import Supervisor
    sup = Supervisor(paths.production_data())
    sup.start()
    sup.wait_for("worker_state", predicate=lambda b: b.get("state") == "running")
    sup.wait_for("connector_state", timeout=10)
    sup.wait_for("gateway_state", timeout=10)
    return sup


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
        line = "─" * 70
        print(f"\n{line}\nPROPUESTA DE LA IA (pendiente de su aprobación)\n{line}")
        print(f"Operación:  crear BORRADOR en Gmail (no se envía)")
        print(f"Para:       {args['to']}")
        print(f"Asunto:     {args['subject']}\n")
        print(args["body"])
        print(line)
        for w in body["warnings"]:
            print(f"AVISO: {WARNINGS.get(w, w)}")
        answer = input("¿Aprueba crear este borrador? Escriba 'si' para aprobar: ").strip().lower()
        pid = body["proposal_id"]
        if answer != "si":
            sup.reject(pid)
            print("Rechazada. No se ha creado nada.")
            return 0
        mark = sup.mark()
        sup.approve(pid)
        kind, res = sup.wait_any(("executed", "approval_refused"), since=mark, timeout=60)
        if kind == "executed" and res["ok"]:
            print("Borrador creado.")
        elif res.get("code") == "not_implemented":
            print("Aprobación válida, pero Gmail aún no está conectado (Fase 4): "
                  "no se ha creado nada.")
        else:
            print(f"No se ejecutó: {res.get('code')}")
        return 0
    finally:
        sup.stop()


def verify_audit() -> int:
    key = secrets_store.get(KEY_NAME)
    if key is None:
        print("No hay clave de auditoría: todavía no se ha ejecutado Automato.")
        return 1
    ok = True
    for chain in ("supervisor", "bridge", "connector", "gateway", "config"):
        path = paths.production_data().audit_dir / f"{chain}.jsonl"
        raw = secrets_store.get(f"audit-anchor/{KEY_NAME}/{chain}")
        import json
        anchor = json.loads(raw) if raw else None
        if not path.exists():
            print(f"{chain}: sin registro")
            continue
        res = verify_file(path, key, anchor)
        ok &= res["ok"]
        print(f"{chain}: {'OK' if res['ok'] else 'FALLO'} ({res['count']} entradas)"
              + (f" — {res['error']}" if res["error"] else ""))
    return 0 if ok else 2


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "provider":
        from ai_gateway import cli
        return cli.main(sys.argv[2:])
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
    print("Fase 1: todavía no hay interfaz gráfica. Use --selfcheck o --verify-audit.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
