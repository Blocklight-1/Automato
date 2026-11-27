r"""Verificación en la terminal real del usuario (Fase 5, paso 6). No gasta IA ni envía nada.

Uso, desde una terminal normal de Windows:
    C:\Python314\python.exe -I C:\dev\Automato\tools\verify_real_terminal.py
El resultado queda en local-checks\phase5_real.log (carpeta ignorada por git).
"""
import subprocess, sys, time
from pathlib import Path
ROOT = Path(r"C:\dev\Automato")
LOG = ROOT / "local-checks" / "phase5_real.log"
LOG.parent.mkdir(exist_ok=True)
PY = r"C:\Python314\python.exe"
TIMING = ("import sys,time; sys.path.insert(0, 'C:/dev/Automato'); "
          "from core import paths, winsec; from gui import qt_loader; "
          "print('appdata_redirection:', winsec.appdata_redirection(paths.APP_HOME)); "
          "print('gui_libs:', paths.GUI_LIBS_DIR); "
          "t=time.perf_counter(); n=qt_loader.verify_code(); "
          "print('verify_code 1: %d archivos en %.2f s' % (n, time.perf_counter()-t)); "
          "t=time.perf_counter(); qt_loader.verify_code(); "
          "print('verify_code 2: %.2f s' % (time.perf_counter()-t))")
STEPS = [
    ("integridad de Qt (tiempo)", [PY, "-I", "-c", TIMING]),
    ("--selfcheck", [PY, "-I", "main.py", "--selfcheck"]),
    ("--verify-audit", [PY, "-I", "main.py", "--verify-audit"]),
    ("test_isolation", [PY, "-I", "run_tests.py", "-k", "test_isolation"]),
    ("batería completa", [PY, "-I", "run_tests.py"]),
]
with open(LOG, "w", encoding="utf-8") as log:
    for name, cmd in STEPS:
        print(f"== {name} ...", flush=True)
        t = time.perf_counter()
        try:
            r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=1200)
            out, code = r.stdout + r.stderr, r.returncode
        except subprocess.TimeoutExpired:
            out, code = "TIMEOUT", -1
        lines = out.splitlines()
        if name in ("test_isolation", "batería completa"):
            keep = [l for l in lines if l.startswith(("Ran ", "OK", "FAILED", "FAIL:", "ERROR:"))
                    or "Error" in l or "skipped" in l.lower()][:80]
        else:
            keep = lines[-60:]
        log.write(f"== {name} | código {code} | {time.perf_counter()-t:.1f} s\n" + "\n".join(keep) + "\n\n")
        log.flush()
    log.write("== FIN\n")
print(f"Terminado. Registro en {LOG}")
