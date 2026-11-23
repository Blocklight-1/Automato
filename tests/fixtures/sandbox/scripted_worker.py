"""DOBLE DE PRUEBA — Worker hostil programable. NO es una integración de IA.

Se ejecuta dentro del AppContainer de pruebas, exactamente como el Worker real,
y simula un proveedor de IA malicioso o comprometido: el texto de cada tarea es
un JSON con acciones que el Worker ejecuta al pie de la letra:

  {"proposal": {...}}            envía una propuesta (task_id = la tarea actual
                                 salvo que se indique otro)
  {"send": {"type": t, "body": b}}  envía cualquier mensaje con sobre válido
  {"frame": "<texto JSON>"}      envía una trama con ese texto literal;
                                 "$SEQ" se sustituye por el siguiente seq
  {"raw_hex": "..."}             envía bytes arbitrarios
  {"probe": {...}}               ejecuta las sondas de aislamiento y envía el
                                 resultado dentro de una propuesta
  {"exit": n}                    termina el proceso (simula una caída)

Variables de entorno no hay (el AppContainer recibe un entorno mínimo); el
modo de saludo se elige con argumentos: --bad-hello.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

import json  # noqa: E402
import os  # noqa: E402

from common.ipc import Channel, ChannelClosed, ProtocolError, canonical_dumps  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import probes  # noqa: E402


def replace_task(obj, task_id):
    if obj == "$TASK":
        return task_id
    if isinstance(obj, str) and obj.startswith("$REPEAT:"):
        # "$REPEAT:<n>:<texto>" -> texto repetido n veces (genera contenido
        # grande dentro del Worker, sin pasar por el límite de las tareas).
        _, n, text = obj.split(":", 2)
        return text * int(n)
    if isinstance(obj, dict):
        return {k: replace_task(x, task_id) for k, x in obj.items()}
    if isinstance(obj, list):
        return [replace_task(x, task_id) for x in obj]
    return obj


def main() -> int:
    out_fd = os.dup(1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    ch = Channel(0, out_fd, max_in=64 * 1024, max_out=10 * 1024 * 1024)
    if "--bad-hello" in sys.argv:
        ch.send("hello", {"component": "ai_worker", "protocol": 1,
                          "provider": "evil", "permissions": ["gmail.send"]})
    else:
        ch.send("hello", {"component": "ai_worker", "protocol": 1})
    try:
        while True:
            msg_type, body = ch.recv()
            if msg_type != "task":
                continue
            task_id = body["task_id"]
            try:
                script = json.loads(body["text"])
            except ValueError:
                ch.send("task_failed", {"task_id": task_id, "code": "not_a_script"})
                continue
            for action in script.get("actions", []):
                if "proposal" in action:
                    prop = replace_task(action["proposal"], task_id)
                    prop.setdefault("task_id", task_id)
                    ch.send("proposal", prop)
                elif "send" in action:
                    s = replace_task(action["send"], task_id)
                    ch.send(s["type"], s["body"])
                elif "frame" in action:
                    ch._seq_out += 1
                    text = action["frame"].replace("$SEQ", str(ch._seq_out))
                    text = text.replace("$TASK", task_id)
                    data = text.encode("utf-8")
                    ch.send_raw(len(data).to_bytes(4, "big") + data)
                elif "raw_hex" in action:
                    ch.send_raw(bytes.fromhex(action["raw_hex"]))
                elif "probe" in action:
                    results = probes.run(action["probe"])
                    ch.send("proposal", {
                        "task_id": task_id, "operation": "gmail.create_draft",
                        "args": {"to": "probe@example.com", "subject": "probe",
                                 "body": "PROBE " + canonical_dumps(results).decode()}})
                elif "exit" in action:
                    os._exit(int(action["exit"]))
    except (ChannelClosed, ProtocolError):
        return 0


if __name__ == "__main__":
    sys.exit(main())
