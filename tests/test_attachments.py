"""Fase 4, paso 5: adjuntos.

Se comprueba: el tipo real por el contenido, los nombres peligrosos, la copia
congelada (y que cualquier cambio invalida el envío), la política (apagado
por defecto, ZIP aparte, envío automático aparte), que la IA no puede
proponer adjuntos, que solo van por la vía "Borrador en Gmail" y el correo
exacto que llegaría a Google con la subida "media". Gmail se simula en
127.0.0.1; ninguna prueba sale a Internet.
"""
from __future__ import annotations

import io
import json
import shutil
import tempfile
import threading
import time
import unittest
import zipfile
from email import message_from_bytes
from email.policy import default
from http.server import ThreadingHTTPServer
from pathlib import Path

from connectors.gmail.account import GmailAccount
from connectors.gmail.backend import MAX_UPLOAD_BYTES, GmailBackend, build_mime
from connectors.gmail.google_http import GoogleClient
from connectors.send_limits import send_rule
from core import attachments as att
from core import permissions
from core import validation as v
from tests.support import LiveSystemTest, new_data_paths, script, valid_args
from tests.test_gmail_draft import FakeGmail, MemStore, saved_account

DEFAULTS = json.loads(permissions.DEFAULTS_FILE.read_text(encoding="utf-8"))
ON = {"enabled": True, "allow_zip": False, "allow_auto_send": False}

PDF = b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n%%EOF\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 32


def ooxml(kind: str = "docx", *, macro: bool = False, macro_ct: bool = False) -> bytes:
    folder = {"docx": "word", "xlsx": "xl", "pptx": "ppt"}[kind]
    ct = '<Types><Override ContentType="application/vnd.ms-word.document.macroEnabled.main+xml"/>' \
        if macro_ct else "<Types/>"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr(f"{folder}/document.xml", "<x/>")
        if macro:
            z.writestr(f"{folder}/vbaProject.bin", b"\x00\x01")
    return buf.getvalue()


def make_zip(*names: str, encrypted: bool = False) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n in names:
            z.writestr(n, b"datos")
    data = bytearray(buf.getvalue())
    if encrypted:
        # zipfile no cifra: se marca el bit de cifrado en las cabeceras local
        # (desplazamiento 6) y central (desplazamiento 8), como haría un ZIP con
        # contraseña.
        for sig, off in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
            i = data.find(sig)
            while i != -1:
                data[i + off] |= 0x1
                i = data.find(sig, i + 4)
    return bytes(data)


class DetectTests(unittest.TestCase):
    def test_valid_types(self):
        for name, data, ext in (("a.pdf", PDF, "pdf"), ("a.png", PNG, "png"),
                                ("a.jpg", JPG, "jpg"), ("a.JPEG", JPG, "jpg"),
                                ("a.txt", "Hola, ¿qué tal?\n".encode(), "txt"),
                                ("a.csv", "nombre;año\nAna;2026\n".encode("cp1252"), "csv"),
                                ("a.docx", ooxml("docx"), "docx"),
                                ("a.xlsx", ooxml("xlsx"), "xlsx"),
                                ("a.pptx", ooxml("pptx"), "pptx"),
                                ("a.zip", make_zip("factura.pdf", "fotos/a.jpg"), "zip")):
            with self.subTest(name=name):
                self.assertEqual(att.detect(name, data), ext)

    def test_content_must_match_extension(self):
        cases = [("factura.pdf", b"MZ\x90\x00 programa"),       # .exe renombrado
                 ("foto.png", JPG), ("foto.jpg", PDF),
                 ("notas.txt", b"MZ\x00\x00"), ("datos.csv", b"a\x01b"),
                 ("informe.docx", ooxml("xlsx")), ("informe.docx", PDF),
                 ("a.zip", PDF)]
        for name, data in cases:
            with self.subTest(name=name):
                with self.assertRaises(att.AttachmentError) as cm:
                    att.detect(name, data)
                self.assertEqual(cm.exception.code, "content_mismatch")

    def test_office_macros_rejected(self):
        for kw in ({"macro": True}, {"macro_ct": True}):
            with self.subTest(**kw):
                with self.assertRaises(att.AttachmentError) as cm:
                    att.detect("informe.docx", ooxml("docx", **kw))
                self.assertEqual(cm.exception.code, "macros_not_allowed")

    def test_ooxml_bomb_is_read_in_streaming(self):
        # Fase 5 (2e): [Content_Types].xml de 64 MB comprimido en ~64 KB.
        import tracemalloc
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            with z.open("[Content_Types].xml", "w") as fh:
                chunk = b" " * (1024 * 1024)
                for _ in range(64):
                    fh.write(chunk)
            z.writestr("word/document.xml", "<x/>")
        data = buf.getvalue()
        self.assertLess(len(data), 1024 * 1024)
        tracemalloc.start()
        try:
            self.assertEqual(att.detect("informe.docx", data), "docx")
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertLess(peak, 16 * 1024 * 1024)

    def test_damaged_or_unsupported_compression(self):
        # Fase 5 (3), hallado con tools/fuzz.py: zlib.error y NotImplementedError
        # salían de detect() en lugar de AttachmentError.
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("[Content_Types].xml", "<Types>" + "x" * 500 + "</Types>")
            z.writestr("word/document.xml", "<x/>")
        good = buf.getvalue()
        start = good.index(b"[Content_Types].xml") + len("[Content_Types].xml")
        damaged = good[:start] + b"\xff" * 8 + good[start + 8:]
        # Método de compresión 99 (no admitido) en la cabecera local (+8) y en la central (+10).
        method_99 = bytearray(good)
        local, central = good.index(b"PK\x03\x04"), good.index(b"PK\x01\x02")
        method_99[local + 8:local + 10] = method_99[central + 10:central + 12] = b"c\x00"
        method_99 = bytes(method_99)
        # "Versión necesaria" 21.1 en la cabecera central (+6): NotImplementedError al abrir.
        version = bytearray(good)
        version[central + 6:central + 8] = b"\xd3\x00"
        cases = (("deflate_dañado", damaged), ("método_99", method_99),
                 ("versión_21.1", bytes(version)))
        for label, data in cases:
            with self.subTest(label):
                self.assertNotEqual(data, good)
                with self.assertRaises(att.AttachmentError) as cm:
                    att.detect("informe.docx", data)
                self.assertEqual(cm.exception.code, "content_mismatch")

    def test_zip_rules(self):
        cases = {"archive_blocked_content": make_zip("ok.pdf", "virus.exe"),
                 "archive_nested": make_zip("otro.zip"),
                 "archive_encrypted": make_zip("secreto.pdf", encrypted=True)}
        for code, data in cases.items():
            with self.subTest(code=code):
                with self.assertRaises(att.AttachmentError) as cm:
                    att.detect("a.zip", data)
                self.assertEqual(cm.exception.code, code)
        for trick in ("virus.exe.", "virus.exe ", "virus.EXE. . ", "virus.exe:flujo",
                      "a/b\\virus.exe"):
            with self.subTest(trick=trick):
                with self.assertRaises(att.AttachmentError) as cm:
                    att.detect("a.zip", make_zip(trick))
                self.assertEqual(cm.exception.code, "archive_blocked_content")
        for blocked in ("js", "ps1", "lnk", "bat", "msi", "iso", "jar", "vbs", "scr"):
            with self.subTest(blocked=blocked):
                with self.assertRaises(att.AttachmentError):
                    att.detect("a.zip", make_zip(f"carpeta/x.{blocked.upper()}"))

    def test_types_not_allowed(self):
        for name in ("a.exe", "a.js", "a.html", "a.docm", "a.xlsm", "a.rar", "a.7z", "sin"):
            with self.subTest(name=name):
                with self.assertRaises(att.AttachmentError) as cm:
                    att.detect(name, b"x")
                self.assertEqual(cm.exception.code, "type_not_allowed")
        with self.assertRaises(att.AttachmentError) as cm:
            att.detect("a.pdf", b"")
        self.assertEqual(cm.exception.code, "empty_file")


class NameTests(unittest.TestCase):
    def test_good_names(self):
        self.assertEqual(att.clean_name("C:\\Users\\ana\\Presupuesto año.pdf"),
                         "Presupuesto año.pdf")
        self.assertEqual(att.clean_name("../../informe.pdf"), "informe.pdf")

    def test_bad_names(self):
        for name in ("a.pdf\r\nBcc: x@evil.com", "a\x00.pdf", "a\u202egpj.pdf", "a\u200b.pdf",
                     '"a".pdf', "a*.pdf", "a?.pdf", "a|b.pdf", ".pdf", "x" * 200 + ".pdf", "a.pdf.",
                     "ab", 42):
            with self.subTest(name=repr(name)[:40]):
                with self.assertRaises(att.AttachmentError):
                    att.clean_name(name)


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.store = att.Store(self.tmp / "attachments")
        self.src = self.tmp / "Factura 1.pdf"
        self.src.write_bytes(PDF)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_stage_freezes_a_copy(self):
        meta = self.store.stage(self.src)
        self.assertEqual(meta, {"name": "Factura 1.pdf", "size": len(PDF), "type": "pdf",
                                "sha256": meta["sha256"]})
        self.src.write_bytes(PDF + b"cambiado")      # cambiar el original no afecta
        self.assertEqual(self.store.load(meta), PDF)

    def test_tampered_or_missing_copy_refused(self):
        meta = self.store.stage(self.src)
        (self.store.root / meta["sha256"]).write_bytes(PDF.replace(b"1.7", b"1.6"))
        with self.assertRaises(att.AttachmentError) as cm:
            self.store.load(meta)
        self.assertEqual(cm.exception.code, "attachment_mismatch")
        self.store.discard(meta["sha256"])
        with self.assertRaises(att.AttachmentError) as cm:
            self.store.load(meta)
        self.assertEqual(cm.exception.code, "attachment_missing")

    def test_lies_in_metadata_refused(self):
        meta = self.store.stage(self.src)
        for lie in ({"size": meta["size"] + 1}, {"type": "png"}, {"name": "otro.png"},
                    {"sha256": "../" + "a" * 61}):
            with self.subTest(lie=lie):
                with self.assertRaises(att.AttachmentError):
                    self.store.load({**meta, **lie})

    def test_zip_only_if_allowed_and_size_limit(self):
        z = self.tmp / "a.zip"
        z.write_bytes(make_zip("a.pdf"))
        with self.assertRaises(att.AttachmentError) as cm:
            self.store.stage(z)
        self.assertEqual(cm.exception.code, "type_not_allowed")
        self.assertEqual(self.store.stage(z, allow_zip=True)["type"], "zip")
        big = self.tmp / "grande.txt"
        big.write_bytes(b"a" * (att.MAX_TOTAL_BYTES + 1))
        with self.assertRaises(att.AttachmentError) as cm:
            self.store.stage(big)
        self.assertEqual(cm.exception.code, "file_too_large")

    def test_purge_keeps_only_what_is_asked(self):
        a = self.store.stage(self.src)
        other = self.tmp / "b.txt"
        other.write_bytes(b"hola")
        b = self.store.stage(other)
        self.assertEqual(self.store.purge({a["sha256"]}), 1)
        self.assertEqual([p.name for p in self.store.root.iterdir()], [a["sha256"]])
        self.assertTrue(b["sha256"])


def meta(name="a.pdf", size=100, type_="pdf", sha="a"):
    return {"name": name, "size": size, "type": type_, "sha256": sha * 64}


class ListAndPolicyTests(unittest.TestCase):
    def test_validate_list(self):
        self.assertEqual(att.validate_list([meta()], ON), [meta()])
        cases = [([meta()], {**ON, "enabled": False}, "attachments_disabled"),
                 ([meta("a.zip", type_="zip")], ON, "type_not_allowed"),
                 ([meta("a.pdf", type_="png")], ON, "type_not_allowed"),
                 ([meta(), meta(name="b.pdf")], ON, "duplicate_attachment"),
                 ([meta(size=att.MAX_TOTAL_BYTES), meta("b.pdf", 1, sha="b")], ON,
                  "attachments_too_large"),
                 ([meta(" a.pdf")], ON, "not_normalized"),
                 ([meta("a.exe", type_="exe")], ON, "type_not_allowed"),
                 ([{**meta(), "path": "C:/x"}], ON, "unexpected_field"),
                 ([meta(sha="G")], ON, "bad_format"),
                 ([meta(sha=str(i % 10)) | {"name": f"{i}.pdf"} for i in range(21)], ON,
                  "too_many_items")]
        for items, pol, code in cases:
            with self.subTest(code=code):
                with self.assertRaises(v.ValidationError) as cm:
                    att.validate_list(items, pol)
                self.assertEqual(cm.exception.code, code)
        self.assertEqual(att.validate_list([meta("a.zip", type_="zip")],
                                           {**ON, "allow_zip": True})[0]["type"], "zip")

    def test_policy_defaults_and_set(self):
        data = new_data_paths()
        try:
            data.config_dir.mkdir(parents=True, exist_ok=True)
            permissions.write_default_policy(data.policy_file)
            self.assertEqual(permissions.load_policy(data.policy_file).attachments,
                             {"enabled": False, "allow_zip": False, "allow_auto_send": False})
            before, after = permissions.set_attachments(data.policy_file, enabled=True)
            self.assertFalse(before["enabled"])
            self.assertTrue(after["enabled"])
            for bad in ({"enabled": "si"}, {"otra": True}):
                with self.assertRaises(v.ValidationError):
                    permissions.set_attachments(data.policy_file, **bad)
        finally:
            shutil.rmtree(data.root, ignore_errors=True)

    def test_proposal_with_attachments(self):
        pol = permissions.parse_policy(json.dumps({**DEFAULTS, "attachments": ON}).encode())
        canonical, _ = permissions.validate_proposal(
            "gmail.create_draft", valid_args(attachments=[meta()]), pol)
        self.assertEqual(canonical["args"]["attachments"], [meta()])
        h1 = permissions.content_hash(canonical)
        canonical2, _ = permissions.validate_proposal(
            "gmail.create_draft", valid_args(attachments=[meta(sha="b")]), pol)
        self.assertNotEqual(h1, permissions.content_hash(canonical2))   # la firma lo cubre
        with self.assertRaises(v.ValidationError):
            permissions.validate_proposal(
                "mail.open_compose", valid_args(via="gmail_web", attachments=[meta()]), pol)

    def test_auto_send_rule(self):
        s = {**permissions.SENDING_DEFAULTS, "mode": "auto_all"}
        self.assertEqual(send_rule(s, "user", [], True, attachments=True),
                         "auto_with_attachments")
        self.assertIsNone(send_rule(s, "user", [], True, attachments=True,
                                    auto_attachments=True))
        self.assertIsNone(send_rule(s, "user", [], False, attachments=True))   # aprobación humana


# ---------------------------------------------------------------- Gmail simulado
class UploadGmail(FakeGmail):
    def do_POST(self):
        if self.path.startswith("/upload/"):
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(n)
            FakeGmail.log.append(("POST", self.path, raw, self.headers.get("Content-Type")))
            return self._json(200, {"id": "r-upload1", "message": {"id": "m1"}})
        return super().do_POST()


class UploadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), UploadGmail)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        cls.origins = {"oauth": base, "gmail": base}

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        FakeGmail.log = []
        FakeGmail.draft_statuses = []
        FakeGmail.refresh_error = None
        self.tmp = Path(tempfile.mkdtemp())
        self.store = att.Store(self.tmp / "attachments")
        src = self.tmp / "Presupuesto año.pdf"
        src.write_bytes(PDF)
        self.meta = self.store.stage(src)
        self.events = []
        client = GoogleClient(origins=self.origins, allow_loopback_http=True, timeout=5)
        acc = GmailAccount(client, MemStore({"t/gmail": saved_account()}),
                           lambda e, **f: self.events.append((e, f)), secret_name="t/gmail")
        acc.load()
        self.backend = GmailBackend(acc, lambda e, **f: self.events.append((e, f)), self.store)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def args(self):
        return {**valid_args(), "origin": "user", "attachments": [self.meta]}

    def uploads(self):
        return [x for x in FakeGmail.log if x[1].startswith("/upload/")]

    def test_draft_with_attachment_uses_media_upload(self):
        self.assertEqual(self.backend.execute("gmail.create_draft", self.args()),
                         (True, "draft_created"))
        (req,) = self.uploads()
        self.assertEqual(req[1], "/upload/gmail/v1/users/me/drafts?uploadType=media")
        self.assertEqual(req[3], "message/rfc822")
        msg = message_from_bytes(req[2], policy=default)
        self.assertEqual(msg["To"], "cliente@example.com")
        parts = list(msg.iter_attachments())
        self.assertEqual(len(parts), 1)
        self.assertEqual(parts[0].get_filename(), "Presupuesto año.pdf")
        self.assertEqual(parts[0].get_content_type(), "application/pdf")
        self.assertEqual(parts[0].get_content(), PDF)
        created = [f for e, f in self.events if e == "gmail_draft_created"][0]
        self.assertEqual(created["attachments"], 1)
        self.assertNotIn("Presupuesto", json.dumps(self.events, ensure_ascii=False))

    def test_send_with_attachment_uses_media_upload(self):
        self.assertEqual(self.backend.execute("gmail.send", self.args()), (True, "sent"))
        self.assertEqual(self.uploads()[0][1],
                         "/upload/gmail/v1/users/me/messages/send?uploadType=media")

    def test_changed_copy_never_reaches_google(self):
        (self.store.root / self.meta["sha256"]).write_bytes(PDF + b"x")
        self.assertEqual(self.backend.execute("gmail.create_draft", self.args()),
                         (False, "attachment_mismatch"))
        self.store.discard(self.meta["sha256"])
        self.assertEqual(self.backend.execute("gmail.create_draft", self.args()),
                         (False, "attachment_missing"))
        self.assertEqual([x for x in FakeGmail.log if x[1] != "/token"], [])

    def test_without_attachments_path_is_unchanged(self):
        args = valid_args()
        self.assertEqual(self.backend.execute("gmail.create_draft", args),
                         (True, "draft_created"))
        self.assertEqual(self.uploads(), [])

    def test_mime_attachment_name_injection(self):
        with self.assertRaises(Exception):
            build_mime("a@example.com", "x", "y",
                       [({**self.meta, "name": "a.pdf\r\nBcc: x@evil.com"}, PDF)])

    def test_upload_limit_is_enforced_before_sending(self):
        self.assertGreater(MAX_UPLOAD_BYTES, att.MAX_TOTAL_BYTES * 4 // 3)


# ---------------------------------------------------------------- de extremo a extremo
class LiveAttachmentTests(LiveSystemTest):
    """Bridge + Supervisor + conector de pruebas, con los adjuntos activados."""
    policy_override = {**json.loads(json.dumps(DEFAULTS)), "attachments": ON}

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        src = self.tmp / "Factura.pdf"
        src.write_bytes(PDF)
        self.meta = self.sup.stage_attachment(src)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_manual_email_with_attachment_is_signed_and_executed(self):
        mark = self.sup.mark()
        self.sup.submit_manual("ana@empresa.es", "Factura", "Te la adjunto.",
                               attachments=[self.meta])
        kind, body = self.sup.wait_any(("pending_added", "manual_rejected"), since=mark)
        self.assertEqual(kind, "pending_added", body)
        self.assertEqual(body["args"]["attachments"], [self.meta])
        before = len(self.recorded())
        mark = self.sup.mark()
        self.sup.approve(body["proposal_id"])
        res = self.sup.wait_for("executed", since=mark)
        self.assertTrue(res["ok"], res)
        self.assertEqual(self.recorded()[before]["args"]["attachments"], [self.meta])
        # Las auditorías llevan la huella, nunca el nombre del archivo.
        for chain in ("supervisor", "bridge", "connector"):
            text = (self.data.audit_dir / f"{chain}.jsonl").read_text(encoding="utf-8")
            self.assertNotIn("Factura.pdf", text, chain)

    def test_ai_cannot_propose_attachments(self):
        mark = self.run_script({"proposal": {"operation": "gmail.create_draft",
                                             "args": valid_args(attachments=[self.meta])}})
        kind, body = self.sup.wait_any(("pending_added", "proposal_rejected"), since=mark)
        self.assertEqual((kind, body.get("code")),
                         ("proposal_rejected", "attachments_not_allowed_for_ai"))

    def test_task_attachments_are_added_by_the_bridge(self):
        self.ensure_running()
        mark = self.sup.mark()
        self.sup.submit_task(script({"proposal": {"operation": "gmail.create_draft",
                                                  "args": valid_args()}}),
                             attachments=[self.meta])
        kind, body = self.sup.wait_any(("pending_added", "proposal_rejected", "task_refused"),
                                       since=mark)
        self.assertEqual(kind, "pending_added", body)
        self.assertEqual(body["args"]["attachments"], [self.meta])
        self.sup.reject(body["proposal_id"])

    def test_link_deliveries_refuse_attachments(self):
        mark = self.sup.mark()
        self.sup.submit_manual("ana@empresa.es", "Factura", "Adjunta.", "gmail_web",
                               attachments=[self.meta])
        kind, body = self.sup.wait_any(("pending_added", "manual_rejected"), since=mark)
        self.assertEqual((kind, body.get("code")), ("manual_rejected", "attachments_need_gmail"))
        mark = self.sup.mark()
        self.sup.submit_task("hola cliente@example.com", "mailto", attachments=[self.meta])
        kind, body = self.sup.wait_any(("task_refused", "task_accepted"), since=mark)
        self.assertEqual((kind, body.get("code")), ("task_refused", "attachments_need_gmail"))

    def test_copy_removed_after_reject(self):
        mark = self.sup.mark()
        self.sup.submit_manual("ana@empresa.es", "Factura", "Adjunta.", attachments=[self.meta])
        _, body = self.sup.wait_any(("pending_added", "manual_rejected"), since=mark)
        copy = self.data.attachments_dir / self.meta["sha256"]
        self.assertTrue(copy.exists())
        self.sup.discard_attachment(self.meta["sha256"])      # la interfaz ya no lo usa
        self.assertTrue(copy.exists())                        # pero sigue pendiente
        mark = self.sup.mark()
        self.sup.reject(body["proposal_id"])
        self.sup.wait_for("rejected", since=mark)
        deadline = time.monotonic() + 5
        while copy.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertFalse(copy.exists())


if __name__ == "__main__":
    unittest.main()
