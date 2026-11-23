"""Automato — punto de entrada.

Fase 1 (sin interfaz gráfica, sin IA, sin Gmail):
    python -I main.py --selfcheck      arranca todos los procesos, comprueba que
                                       hablan entre sí y los detiene
    python -I main.py --verify-audit   verifica las cadenas de auditoría
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import argparse  # noqa: E402

from core import paths, secrets_store  # noqa: E402
from core.audit_log import KEY_NAME, verify_file  # noqa: E402


def selfcheck() -> int:
    from core.supervisor import Supervisor
    sup = Supervisor(paths.production_data())
    try:
        sup.start()
        sup.wait_for("worker_state", predicate=lambda b: b.get("state") == "running")
        sup.wait_for("connector_state", timeout=10)
        st = sup.status()
        print("Bridge:     en marcha")
        print(f"AI Worker:  {st['worker']['state']} (pid {st['worker']['pid']}, AppContainer)")
        print(f"Conector:   {'en marcha' if st['connector']['up'] else 'caído'} "
              f"{st['connector']['operations']}")
        print(f"Política:   {st['policy_sha256'][:16]}…")
        sup.submit_task("Prueba de diagnóstico")
        sup.wait_for("task_accepted")
        failed = sup.wait_for("task_failed")
        print(f"Tarea de prueba -> {failed['code']} (esperado: no_provider_configured)")
        return 0
    finally:
        sup.stop()


def verify_audit() -> int:
    key = secrets_store.get(KEY_NAME)
    if key is None:
        print("No hay clave de auditoría: todavía no se ha ejecutado Automato.")
        return 1
    ok = True
    for chain in ("supervisor", "bridge", "connector"):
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
