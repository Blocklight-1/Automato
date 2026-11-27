"""Fuzzing de las fronteras de entrada (Fase 5, paso 3). Herramienta de desarrollo.

Un solo programa, sin dependencias. Muta entradas válidas y comprueba que cada
función solo falla con SU error controlado, y que lo que acepta es estable.
No imprime nada salvo los fallos y un resumen final.

    python -I tools\\fuzz.py [segundos_por_objetivo] [semilla]

Cada fallo distinto (objetivo, tipo de excepción, archivo:línea) se guarda una
vez en fuzz-out/<objetivo>-<n>.bin para reproducirlo. Esa carpeta no se sube.
"""
from __future__ import annotations

import io
import json
import os
import random
import sys
import threading
import time
import traceback
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from common.ipc import Channel, ChannelClosed, ProtocolError, canonical_dumps, strict_loads  # noqa: E402
from core import attachments as att  # noqa: E402
from core import permissions  # noqa: E402
from core import validation as v  # noqa: E402
from core.table_reader import TableReadError, validate_table  # noqa: E402
from tables import readers as tables  # noqa: E402

OUT = ROOT / "fuzz-out"
INTERESTING = ["", "\x00", "\ud800", "\udfff", "‮", "​", "﻿", "\r\n", "\n" * 50,
               "a" * 5000, "ﬀ", "İ", "𝐀", "@", "@@", "a@b", "x@example.com\r\nBcc: y@z.com",
               "<b>x</b>", "javascript:alert(1)", "https://evil.com", "[TU NOMBRE]",
               "powershell -c x", "=cmd|' /C calc'!A0", "..\\..\\x", "con", "a.exe.", "%00",
               "\x1b[31m", "\u0000", "é", "𝕩@𝕖.com", "xn--80ak6aa92e.com"]
# Secuencias de escape JSON (texto, no bytes): surrogates sueltos, nulos, BOM...
JSON_ESCAPES = [rb'\ud800', rb'\udfff', rb'\ud83d\ude00', rb'\u0000', rb'\ufeff', rb'\u202e', rb'\"', rb'\\', rb'\/', rb'\x']
INTS = [0, -1, 1, 2**31, 2**63, -2**63, 10**30, True, False, None, 1.5, "1", [], {}]


# ------------------------------------------------------------------ mutadores
def mut_bytes(rng: random.Random, data: bytes) -> bytes:
    b = bytearray(data)
    for _ in range(rng.randint(1, 8)):
        op = rng.random()
        if op < 0.3 and b:
            b[rng.randrange(len(b))] = rng.randrange(256)
        elif op < 0.5:
            b.insert(rng.randrange(len(b) + 1), rng.randrange(256))
        elif op < 0.65 and b:
            del b[rng.randrange(len(b))]
        elif op < 0.8 and b:
            i = rng.randrange(len(b))
            b[i:i] = b[i:i + rng.randint(1, 64)] * rng.randint(1, 20)
        elif op < 0.9:
            b[rng.randrange(len(b) + 1):] = b""
        else:
            s = (rng.choice(INTERESTING).encode("utf-8", "surrogatepass") if rng.random() < 0.7
                 else rng.choice(JSON_ESCAPES))
            i = rng.randrange(len(b) + 1)
            b[i:i] = s
    return bytes(b)


def mut_value(rng: random.Random, value, depth: int = 0):
    r = rng.random()
    if depth > 4 or r < 0.15:
        return rng.choice(INTERESTING + INTS)
    if isinstance(value, dict):
        out = dict(value)
        k = rng.choice(list(out) or ["x"])
        c = rng.random()
        if c < 0.15:
            out.pop(k, None)
        elif c < 0.3:
            out[rng.choice(["x", "origin", "bcc", "attachments", "via", "auto", k + "_"])] = \
                mut_value(rng, "", depth + 1)
        else:
            out[k] = mut_value(rng, out.get(k), depth + 1)
        return out
    if isinstance(value, list):
        out = list(value)
        if out and rng.random() < 0.5:
            i = rng.randrange(len(out))
            out[i] = mut_value(rng, out[i], depth + 1)
        else:
            out.append(mut_value(rng, out[0] if out else "", depth + 1))
        return out
    if isinstance(value, str):
        c = rng.random()
        s = rng.choice(INTERESTING)
        if c < 0.4:
            i = rng.randrange(len(value) + 1)
            return value[:i] + s + value[i:]
        if c < 0.6:
            return value * rng.randint(2, 400)
        return s
    return rng.choice(INTS)


# ------------------------------------------------------------------ objetivos
def target_strict_loads(rng):
    base = rng.choice([b'{"a":1}', b'{"v":1,"seq":1,"type":"x","body":{"k":[1,2,{"z":"y"}]}}',
                       b'[' * 50 + b']' * 50, b'{"a":"\\u00e9"}'])
    data = mut_bytes(rng, base)
    try:
        obj = strict_loads(data)
    except ProtocolError:
        return
    canonical_dumps(obj)   # lo aceptado debe poder volver a serializarse (hashes)


def target_channel(rng):
    body = mut_value(rng, {"proposal_id": "a" * 32, "args": {"to": "x@example.com"}})
    env = {"v": 1, "seq": 1, "type": "execute", "body": body}
    env = mut_value(rng, env) if rng.random() < 0.3 else env
    try:
        payload = json.dumps(env, ensure_ascii=rng.random() < 0.5).encode("utf-8", "surrogatepass")
    except (TypeError, ValueError):
        return
    if rng.random() < 0.5:
        payload = mut_bytes(rng, payload)
    header = len(payload).to_bytes(4, "big")
    if rng.random() < 0.1:
        header = mut_bytes(rng, header)[:4].ljust(4, b"\0")
    r, w = os.pipe()

    def writer():
        try:
            os.write(w, header + payload)
        except OSError:
            pass   # el lector ya cerró (p. ej., frame_too_large): es lo esperado
        finally:
            os.close(w)
    t = threading.Thread(target=writer, daemon=True)
    t.start()
    try:
        ch = Channel(r, -1, max_in=64 * 1024, max_out=64 * 1024,
                     allowed_in=frozenset({"execute"}))
        try:
            ch.recv()
        except (ProtocolError, ChannelClosed):
            pass
    finally:
        os.close(r)
        t.join(5)


def _policies():
    raw = json.loads(permissions.DEFAULTS_FILE.read_bytes())
    pols = [permissions.parse_policy(json.dumps(raw).encode())]
    if isinstance(raw.get("attachments"), dict):
        raw["attachments"] = {**raw["attachments"], "enabled": True, "allow_zip": True}
    if isinstance(raw.get("sending"), dict):
        raw["sending"] = {**raw["sending"], "mode": "approve_send"}
    try:
        pols.append(permissions.parse_policy(json.dumps(raw).encode()))
    except v.ValidationError:
        pass
    return raw, pols


POLICY_RAW, POLICIES = _policies()
GOOD_ARGS = {"to": "cliente@example.com", "subject": "Presupuesto de parquet",
             "body": "Hola,\n\nAdjunto la información solicitada.\n\nUn saludo.", "origin": "user"}
ATT = {"name": "informe.pdf", "size": 1200, "type": "pdf", "sha256": "a" * 64}


def target_validate(rng):
    op = rng.choice(["gmail.create_draft", "gmail.send", "mail.open_compose", "x"])
    args = dict(GOOD_ARGS)
    if op == "mail.open_compose":
        args["via"] = rng.choice(["gmail_web", "outlook_web", "mailto"])
    if rng.random() < 0.3:
        args["attachments"] = [dict(ATT)]
    args = mut_value(rng, args)
    policy = rng.choice(POLICIES)
    try:
        canonical, _ = permissions.validate_proposal(op, args, policy)
    except v.ValidationError:
        return
    # Lo aceptado debe ser estable: revalidar da lo mismo, y se puede firmar.
    again, _ = permissions.validate_proposal(canonical["operation"], canonical["args"], policy)
    if again != canonical:
        raise AssertionError("validate_proposal no es idempotente")
    permissions.content_hash(canonical)


def target_policy(rng):
    data = mut_value(rng, POLICY_RAW)
    try:
        raw = json.dumps(data, ensure_ascii=rng.random() < 0.5).encode("utf-8", "surrogatepass")
    except (TypeError, ValueError):
        return
    if rng.random() < 0.3:
        raw = mut_bytes(rng, raw)
    try:
        permissions.parse_policy(raw)
    except (v.ValidationError, ProtocolError):
        return


def _samples():
    def zbytes(entries, method=zipfile.ZIP_DEFLATED):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", method) as z:
            for n, d in entries:
                z.writestr(n, d)
        return buf.getvalue()
    return {
        "a.docx": zbytes([("[Content_Types].xml", "<Types/>"), ("word/document.xml", "<x/>")]),
        "a.xlsx": zbytes([("[Content_Types].xml", "<Types/>"), ("xl/workbook.xml", "<x/>")]),
        "a.zip": zbytes([("dentro/informe.pdf", b"%PDF-1.4 x"), ("b.txt", "hola")]),
        "a.pdf": b"%PDF-1.7\n1 0 obj<<>>endobj\n%%EOF",
        "a.png": b"\x89PNG\r\n\x1a\n" + b"\0" * 40,
        "a.jpg": b"\xff\xd8\xff\xe0" + b"\0" * 40,
        "a.txt": "Hola, ¿qué tal?\r\nAdiós.".encode("utf-8"),
        "a.csv": b"nombre;correo\nana;ana@example.com\n",
    }


SAMPLES = _samples()


def target_attachments(rng):
    name = rng.choice(list(SAMPLES))
    data = mut_bytes(rng, SAMPLES[name])
    if rng.random() < 0.2:
        name = rng.choice(list(SAMPLES))   # contenido de un tipo con el nombre de otro
    try:
        att.detect(name, data)
    except att.AttachmentError:
        return


# ------------------------------------------------------------ tablas (Fase 6)
_NS = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
XLSX_PARTS = {
    "xl/workbook.xml": f'<workbook {_NS} xmlns:r="r"><sheets><sheet name="H" r:id="rId1"/>'
                       '</sheets></workbook>',
    "xl/_rels/workbook.xml.rels": '<Relationships><Relationship Id="rId1" '
                                  'Target="worksheets/sheet1.xml"/></Relationships>',
    "xl/sharedStrings.xml": f'<sst {_NS}><si><t>Nombre</t></si><si><r><t>Pe</t></r>'
                            '<r><t>ña</t></r></si></sst>',
    "xl/styles.xml": f'<styleSheet {_NS}><numFmts><numFmt numFmtId="164" '
                     'formatCode="dd/mm/yyyy hh:mm"/></numFmts><cellXfs><xf numFmtId="0"/>'
                     '<xf numFmtId="164"/></cellXfs></styleSheet>',
    "xl/worksheets/sheet1.xml": f'<worksheet {_NS}><sheetData><row r="1"><c r="A1" t="s">'
                                '<v>0</v></c><c r="B1" t="inlineStr"><is><t>Hora</t></is></c>'
                                '</row><row r="2"><c r="A2" t="s"><v>1</v></c><c r="B2" s="1">'
                                '<v>45000.5</v></c><c r="C2" t="b"><v>1</v></c></row>'
                                '</sheetData></worksheet>',
}
CSV_SAMPLES = ["nombre;correo;hora\nana;ana@example.com;01/12/2026 10:00\n",
               'nombre,correo\r\n"Pérez, Ana",a@b.es\r\n"x""y",z\r\n']


def _check_table(result):
    # Lo que acepta el lector debe pasar SIEMPRE la revalidación del Supervisor.
    try:
        validate_table(result)
    except TableReadError:
        raise AssertionError("el lector devolvió algo que el Supervisor rechaza") from None


def target_table_csv(rng):
    text = rng.choice(CSV_SAMPLES)
    raw = text.encode(rng.choice(["utf-8", "utf-8-sig", "cp1252"]))
    try:
        _check_table(tables.read_table(mut_bytes(rng, raw), "a.csv"))
    except tables.TableError:
        return


def target_table_xlsx(rng):
    parts = dict(XLSX_PARTS)
    if rng.random() < 0.7:   # mutar el XML de dentro (llega al lector de XML)
        name = rng.choice(list(parts))
        parts[name] = mut_bytes(rng, parts[name].encode())
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for n, d in parts.items():
            z.writestr(n, d)
    raw = buf.getvalue()
    if rng.random() < 0.3:   # mutar el ZIP entero
        raw = mut_bytes(rng, raw)
    try:
        _check_table(tables.read_table(raw, "a.xlsx"))
    except tables.TableError:
        return


TARGETS = {"strict_loads": target_strict_loads, "channel": target_channel,
           "validate": target_validate, "policy": target_policy,
           "attachments": target_attachments, "table_csv": target_table_csv,
           "table_xlsx": target_table_xlsx}


def main() -> int:
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 60
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else int(time.time())
    sys.setrecursionlimit(2000)
    found: dict[tuple, int] = {}
    total = 0
    for name, fn in TARGETS.items():
        rng = random.Random(f"{seed}-{name}")
        end, n = time.monotonic() + seconds, 0
        while time.monotonic() < end:
            state = rng.getstate()
            n += 1
            try:
                fn(rng)
            except Exception as e:  # noqa: BLE001 - cualquier otra excepción es un fallo
                tb = traceback.extract_tb(e.__traceback__)
                frame = next((f for f in reversed(tb) if str(ROOT) in f.filename
                              and "fuzz.py" not in f.filename), tb[-1])
                key = (name, type(e).__name__, Path(frame.filename).name, frame.lineno)
                if key not in found:
                    found[key] = 1
                    OUT.mkdir(exist_ok=True)
                    path = OUT / f"{name}-{len(found)}.txt"
                    path.write_text(f"seed={seed} target={name}\n{key}\n{e!r}\n"
                                    f"{''.join(traceback.format_exception(e))}\nstate={state!r}\n",
                                    encoding="utf-8", errors="backslashreplace")
                    print(f"FALLO {name}: {type(e).__name__} en {key[2]}:{key[3]} -> {path.name}",
                          flush=True)
                else:
                    found[key] += 1
        total += n
        print(f"{name}: {n} casos", flush=True)
    print(f"TOTAL {total} casos, {len(found)} fallos distintos (semilla {seed})")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
