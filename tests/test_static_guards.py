"""Fase 5, paso 2f: comprobaciones del código convertidas en pruebas.

Analizan el código de producción (todo salvo tests/, tools/ y graphify-out/)
con `ast`, no con búsquedas de texto: los comentarios y las cadenas no cuentan.
Si una prueba falla por un cambio legítimo, hay que revisarlo y ampliar la
lista de permitidos A CONCIENCIA, nunca para que pase.
"""
from __future__ import annotations

import ast
import unittest
from pathlib import Path

from core import permissions

ROOT = Path(__file__).resolve().parent.parent
# local-checks/ y fuzz-out/: carpetas locales ignoradas por git (scripts de verificación).
EXCLUDED = {"tests", "tools", "graphify-out", ".git", "local-checks", "fuzz-out"}

NETWORK_MODULES = {"urllib.request", "http.client", "http.server", "socket", "ssl", "asyncio",
                   "smtplib", "ftplib", "imaplib", "poplib", "socketserver", "xmlrpc.client",
                   "xmlrpc.server", "telnetlib", "urllib3", "requests", "httpx"}
NETWORK_ALLOWED = {"ai_gateway/http_client.py", "connectors/gmail/google_http.py",
                   "connectors/gmail/oauth.py"}   # oauth: receptor solo en 127.0.0.1

PROCESS_CALLS = {"Popen", "run", "call", "check_call", "check_output", "system", "popen",
                 "startfile", "CreateProcessW", "CreateProcessAsUserW", "ShellExecuteW",
                 "ShellExecuteExW", "WinExec", "spawnl", "spawnv", "spawnve", "execv", "execve"}
PROCESS_ALLOWED = {
    "core/winsec.py": {"CreateProcessW", "run"},       # Worker en AppContainer; icacls fijo
    "core/supervisor.py": {"Popen", "startfile"},      # procesos propios; URL de OAuth revisada
    "connectors/compose/backend.py": {"startfile"},    # enlace de redacción con prefijo fijo
    "gui/settings_page.py": {"startfile", "Popen"},    # URL constantes; botón "abrir terminal"
    "gui/providers_service.py": {"run"},               # models_child.py con argumentos fijos
}
# `run` y `call` son nombres comunes: solo cuentan como subprocess.<x>, os.<x>, kernel32.<x>...
PROCESS_OWNERS = {"subprocess", "os", "kernel32", "shell32", "advapi32"}

# Campos que delatarían contenido o datos personales en la auditoría.
AUDIT_BANNED = {"to", "cc", "bcc", "subject", "body", "text", "content", "email", "address",
                "recipient", "name", "filename", "path", "url", "summary", "messages", "prompt",
                "key", "token", "secret", "client_secret", "password", "code_verifier"}
# Excepciones revisadas: `path` es la ruta JSON del fallo de validación ($.args.to), no un archivo.
AUDIT_ALLOWED = {"path"}
# **kwargs revisados en la Fase 5: solo metadatos (proveedor, modelo, límites,
# finish_reason, reasoning_chars) o reenvío de un envoltorio que ya se comprueba.
# gui/batches_service.py (Fase 6, paso 6a): _ConfigAudit reenvía a la cadena
# "config" lo que escriben TableStore y table_reader, con campos explícitos que
# esta misma prueba revisa (ids, tamaños, hashes, códigos y tipo de plantilla).
AUDIT_KWARGS_ALLOWED = {"ai_gateway/cli.py", "ai_gateway/gateway.py", "connectors/host.py",
                        "gui/batches_service.py"}

SEND_OPERATIONS = {"gmail.create_draft", "gmail.send", "mail.open_compose"}


def production_files():
    for p in ROOT.rglob("*.py"):
        rel = p.relative_to(ROOT)
        if rel.parts[0] in EXCLUDED:
            continue
        yield rel.as_posix(), ast.parse(p.read_text(encoding="utf-8"), filename=str(rel))


def _owner(node: ast.expr) -> str | None:
    while isinstance(node, ast.Attribute):
        node = node.value
    return node.id if isinstance(node, ast.Name) else None


class StaticGuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = dict(production_files())

    def test_network_only_in_allowed_files(self):
        bad = []
        for rel, tree in self.files.items():
            for node in ast.walk(tree):
                mods = []
                if isinstance(node, ast.Import):
                    mods = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    mods = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
                hit = [m for m in mods if m in NETWORK_MODULES or m.split(".")[0] in
                       {"socket", "ssl", "asyncio", "requests", "httpx", "urllib3"}]
                if hit and rel not in NETWORK_ALLOWED:
                    bad.append(f"{rel}:{node.lineno} {hit}")
        self.assertEqual(bad, [], "red fuera de los módulos permitidos")

    def test_no_new_process_launchers(self):
        bad = []
        for rel, tree in self.files.items():
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                f = node.func
                if isinstance(f, ast.Attribute) and f.attr in PROCESS_CALLS:
                    if _owner(f.value) not in PROCESS_OWNERS:
                        continue
                    if f.attr not in PROCESS_ALLOWED.get(rel, set()):
                        bad.append(f"{rel}:{node.lineno} {f.attr}")
        self.assertEqual(bad, [], "lanzador de procesos o de URL no revisado")

    def test_audit_never_gets_content(self):
        bad = []
        for rel, tree in self.files.items():
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                f = node.func
                # audit.write(...), self.audit.write(...) y los envoltorios audit(...)
                is_audit = ((isinstance(f, ast.Attribute) and f.attr == "write"
                             and "audit" in ast.unparse(f.value))
                            or (isinstance(f, ast.Name) and f.id == "audit")
                            or (isinstance(f, ast.Attribute) and f.attr == "audit"))
                if is_audit:
                    for kw in node.keywords:
                        if kw.arg is None and rel in AUDIT_KWARGS_ALLOWED:
                            continue
                        if kw.arg is None:
                            bad.append(f"{rel}:{node.lineno} **kwargs")
                        elif kw.arg in AUDIT_BANNED and kw.arg not in AUDIT_ALLOWED:
                            bad.append(f"{rel}:{node.lineno} {kw.arg}")
        self.assertEqual(bad, [], "la auditoría recibe un campo de contenido")

    def test_send_routes_are_fixed(self):
        self.assertEqual(set(permissions.OPERATIONS), SEND_OPERATIONS)

    def test_test_shortcuts_not_used_in_production(self):
        # Parámetros que solo existen para las pruebas (Fase 5, paso 5): Worker o
        # conector guionizados, carpetas extra en el AppContainer, cortacircuitos
        # distinto, http hacia loopback. (`audit_key` no está: solo reenvía el nombre
        # de la clave de auditoría, que por defecto es la real, y no desactiva nada.)
        test_only = {"allow_loopback_http", "worker_script", "connector_script",
                     "extra_sandbox_dirs", "breaker_max", "breaker_window", "ac_name",
                     "url_opener"}
        bad = [f"{rel}:{node.lineno} {kw.arg}"
               for rel, tree in self.files.items() for node in ast.walk(tree)
               if isinstance(node, ast.Call) for kw in node.keywords if kw.arg in test_only]
        self.assertEqual(bad, [], "atajo de prueba activado en producción")

    def test_only_two_execution_paths(self):
        # Fase 6 (paso 4b): el conector ejecuta en DOS sitios, ambos revisados:
        # run() (propuestas del Bridge, firma por propuesta) y handle_batch()
        # (filas de un lote, lista firmada). Ninguno más, en ningún archivo.
        found = []
        for rel, tree in self.files.items():
            for fn in ast.walk(tree):
                if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                for node in ast.walk(fn):
                    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                            and node.func.attr == "execute" \
                            and isinstance(node.func.value, ast.Attribute) \
                            and node.func.value.attr == "backend":
                        found.append(f"{rel}:{fn.name}")
        self.assertEqual(sorted(found), ["connectors/host.py:handle_batch",
                                         "connectors/host.py:run"])
        from connectors import host
        self.assertEqual(host.CONTROL_IN, frozenset({
            "init", "gmail_connect", "gmail_cancel", "gmail_disconnect", "gmail_status",
            "batch_register", "batch_send", "batch_cancel"}))

    def test_table_reader_is_confined(self):
        # Fase 6 (paso 2): tables/ lee archivos HOSTILES dentro del AppContainer
        # del lector. Solo puede usar esta lista: nada de red, procesos, core/,
        # ni otros lectores de XML (xml.etree, minidom y sax no se blindan igual
        # que expat sin DTD).
        allowed = {"__future__", "base64", "binascii", "csv", "io", "os", "re", "sys",
                   "pathlib", "zipfile", "zlib", "xml.parsers", "xml.parsers.expat",
                   "common", "common.ipc", "common.safe_errors", "tables", "tables.readers"}
        bad = []
        for rel, tree in self.files.items():
            if not rel.startswith("tables/"):
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    mods = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom):
                    mods = [node.module or ""]
                else:
                    continue
                bad += [f"{rel}:{node.lineno} {m}" for m in mods if m not in allowed]
        self.assertEqual(bad, [], "el lector de tablas importa un módulo no revisado")
        self.assertIn("tables/readers.py", self.files)


if __name__ == "__main__":
    unittest.main()
