"""Tablas guardadas, asignación de columnas, validación de filas y plantillas
(Fase 6, paso 3)."""
from __future__ import annotations

import shutil
import unittest
import uuid
from datetime import datetime, timedelta

from core import secrets_store
from core import table_rows as tr
from core import table_store as ts
from core import table_templates as tt
from tables.readers import read_table
from tests.support import new_data_paths

TABLE = {"format": "csv", "headers": ["Correo", "Nombre"],
         "rows": [["ana@example.com", "Ana"], ["luis@example.com", "Luis"]], "dates": []}


class FakeAudit:
    def __init__(self):
        self.events = []

    def write(self, event, **fields):
        self.events.append((event, fields))


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.data = new_data_paths()
        self.data.root.mkdir(parents=True, exist_ok=True)
        self.prefix = f"test-{uuid.uuid4().hex[:12]}/tables"
        self.audit = FakeAudit()
        self.store = ts.TableStore(self.data, self.audit, key_prefix=self.prefix)

    def tearDown(self):
        for m in self.store.list():
            secrets_store.delete(f"{self.prefix}/{m['id']}")
        shutil.rmtree(self.data.root, ignore_errors=True)

    def test_save_list_load_roundtrip(self):
        tid = self.store.save("  Clientes   de marzo ", TABLE, {"email": 0})
        [meta] = self.store.list()
        self.assertEqual((meta["id"], meta["name"], meta["rows"], meta["cols"], meta["damaged"]),
                         (tid, "Clientes de marzo", 2, 2, False))
        self.assertEqual(self.store.load(tid), {"table": TABLE, "mapping": {"email": 0}})

    def test_nothing_in_clear_on_disk_or_audit(self):
        tid = self.store.save("Clientes secretos", TABLE)
        blob = b"".join(p.read_bytes() for p in self.data.tables_dir.iterdir())
        for secret in (b"Clientes", b"ana@example.com", "Clientes".encode("utf-16-le"),
                       b"Correo"):
            self.assertNotIn(secret, blob)
        text = repr(self.audit.events)
        self.assertIn("table_saved", text)
        self.assertIn(tid, text)
        for secret in ("Clientes", "ana@example.com", "Correo", "Ana"):
            self.assertNotIn(secret, text)

    def test_crypto_erase(self):
        tid = self.store.save("t", TABLE)
        data_file = self.data.tables_dir / f"{tid}.data"
        copy = data_file.read_bytes()
        self.store.delete(tid)
        self.assertEqual(list(self.data.tables_dir.iterdir()), [])
        self.assertIsNone(secrets_store.get(f"{self.prefix}/{tid}"))
        self.assertEqual(self.audit.events[-1][0], "table_deleted")
        # Un resto en el disco (copia del archivo) ya no se puede descifrar.
        data_file.write_bytes(copy)
        with self.assertRaises(ts.TableStoreError) as cm:
            self.store.load(tid)
        self.assertEqual(cm.exception.code, "damaged")
        data_file.unlink()
        with self.assertRaises(ts.TableStoreError):
            self.store.delete(tid)

    def test_wrong_key_cannot_decrypt(self):
        a = self.store.save("a", TABLE)
        b = self.store.save("b", TABLE)
        (self.data.tables_dir / f"{a}.data").write_bytes(
            (self.data.tables_dir / f"{b}.data").read_bytes())
        with self.assertRaises(ts.TableStoreError) as cm:
            self.store.load(a)
        self.assertEqual(cm.exception.code, "crypto_failed")

    def test_damaged_listed_and_deletable(self):
        tid = self.store.save("t", TABLE)
        (self.data.tables_dir / f"{tid}.meta").write_bytes(b"basura")
        [meta] = self.store.list()
        self.assertTrue(meta["damaged"])
        self.assertEqual(meta["name"], "")
        self.store.delete(tid)
        self.assertEqual(self.store.list(), [])

    def test_limits_and_bad_input(self):
        for bad in ("", " ", "x" * (ts.MAX_NAME + 1), "a\x00b", "a‮b", 5):
            with self.subTest(name=bad), self.assertRaises(ts.TableStoreError):
                self.store.save(bad, TABLE)
        with self.assertRaises(Exception):
            self.store.save("t", {**TABLE, "rows": [["solo una"]]})
        with self.assertRaises(ts.TableStoreError):
            self.store.save("t", TABLE, {"email": 5})
        for bad_id in ("../x", "A" * 32, "", None):
            with self.subTest(id=bad_id), self.assertRaises(ts.TableStoreError):
                self.store.load(bad_id)
        old = ts.MAX_TABLES
        ts.MAX_TABLES = 2
        try:
            self.store.save("1", TABLE)
            self.store.save("2", TABLE)
            with self.assertRaises(ts.TableStoreError) as cm:
                self.store.save("3", TABLE)
            self.assertEqual(cm.exception.code, "too_many_tables")
        finally:
            ts.MAX_TABLES = old

    def test_set_mapping(self):
        tid = self.store.save("t", TABLE)
        self.store.set_mapping(tid, {"email": 0, "name": 1})
        self.assertEqual(self.store.load(tid)["mapping"], {"email": 0, "name": 1})
        with self.assertRaises(ts.TableStoreError) as cm:
            self.store.set_mapping(tid, {"name": 1})
        self.assertEqual(cm.exception.code, "missing_email_column")


class MappingTests(unittest.TestCase):
    def test_suggest(self):
        h = ["E-mail", "Nombre", "Fecha y hora", "Petición", "Otra"]
        self.assertEqual(tr.suggest_mapping(h), {"email": 0, "name": 1, "send_at": 2, "request": 3})
        self.assertEqual(tr.suggest_mapping(["Correo electrónico", "correo"]), {"email": 0})
        self.assertEqual(tr.suggest_mapping(["a", "b"]), {})

    def test_validate_mapping(self):
        h = ["a", "b"]
        self.assertEqual(tr.validate_mapping({"email": 1}, h), {"email": 1})
        for bad in ({}, {"name": 0}, {"email": 2}, {"email": -1}, {"email": True},
                    {"email": 0, "name": 0}, {"email": 0, "otro": 1}, [], {"email": "0"}):
            with self.subTest(m=bad), self.assertRaises(tr.MappingError):
                tr.validate_mapping(bad, h)


NOW = datetime(2026, 11, 28, 12, 0)


def rows_of(cells, dates=(), mapping=None, **kw):
    table = {"format": "csv", "headers": ["Correo", "Hora", "Petición"],
             "rows": [list(c) for c in cells], "dates": [list(d) for d in dates]}
    return tr.validate_rows(table, mapping or {"email": 0, "send_at": 1, "request": 2},
                            now=NOW, **kw)


class RowTests(unittest.TestCase):
    def test_send_at_formats(self):
        ok = ["01/12/2026 10:00", "1/12/2026 9:05", "2026-12-01 10:00", "2026-12-01T10:00:30",
              "01/12/2026 10:00:00"]
        res = rows_of([("a@example.com", t, "x") for t in ok])
        self.assertTrue(all(r["ok"] for r in res), res)
        self.assertEqual(res[0]["send_at"], "2026-12-01T10:00:00")

    def test_send_at_errors(self):
        cases = {"": "missing_send_at", "01/12/2026": "missing_time", "2026-12-01": "missing_time",
                 "10:00": "missing_date", "12/31/2026 10:00": "bad_send_at",
                 "31/02/2026 10:00": "bad_send_at", "mañana": "bad_send_at",
                 "01/12/26 10:00": "bad_send_at", "27/11/2026 10:00": "send_at_past",
                 "01/12/2062 10:00": "send_at_too_far", "01/12/2026 25:00": "bad_send_at"}
        res = rows_of([("a@example.com", t, "x") for t in cases])
        self.assertEqual([r["errors"] for r in res], [[c] for c in cases.values()])
        self.assertTrue(all(r["send_at"] is None for r in res))

    def test_excel_serials(self):
        when = datetime(2026, 12, 1, 10, 0)
        d = when - tr.EXCEL_EPOCH
        serial = repr(d.days + d.seconds / 86400)
        res = rows_of([("a@example.com", serial, "x"), ("a@example.com", str(d.days), "x"),
                       ("a@example.com", "0.5", "x"), ("a@example.com", serial, "x")],
                      dates=[(0, 1), (1, 1), (2, 1)])
        self.assertEqual(res[0]["send_at"], "2026-12-01T10:00:00")
        self.assertEqual(res[1]["errors"], ["missing_time"])
        self.assertEqual(res[2]["errors"], ["missing_date"])
        self.assertEqual(res[3]["errors"], ["bad_send_at"])   # número sin formato de fecha

    def test_email_and_request(self):
        res = rows_of([("", "01/12/2026 10:00", "x"), ("no-es-correo", "01/12/2026 10:00", "x"),
                       ("a@xn--80ak6aa92e.com", "01/12/2026 10:00", "x"),
                       ("A@Example.COM", "01/12/2026 10:00", ""),
                       ("a@example.com", "01/12/2026 10:00", "x")], require_request=True)
        self.assertEqual([r["errors"] for r in res],
                         [["missing_email"], ["bad_email"], ["idn_not_allowed"],
                          ["missing_request"], []])
        self.assertEqual(res[3]["email"], "A@example.com")
        self.assertEqual(res[3]["warnings"], ["duplicate_email"])
        self.assertEqual(res[4]["warnings"], ["duplicate_email"])
        self.assertTrue(res[4]["ok"])   # un duplicado avisa, no bloquea

    def test_only_email_required(self):
        res = rows_of([("a@example.com", "", "")], mapping={"email": 0})
        self.assertEqual((res[0]["ok"], res[0]["send_at"]), (True, None))

    def test_messages_exist(self):
        res = rows_of([("", "", "")], require_request=True)
        for code in res[0]["errors"]:
            self.assertIn(code, tr.ROW_MESSAGES)


class TemplateTests(unittest.TestCase):
    def test_templates_validate_as_is(self):
        for raw, name in ((tt.build_xlsx(NOW), "p.xlsx"), (tt.build_csv(NOW), "p.csv")):
            with self.subTest(name=name):
                t = read_table(raw, name)
                self.assertEqual(t["headers"], tt.HEADERS)
                m = tr.suggest_mapping(t["headers"])
                self.assertEqual(m, {"email": 0, "name": 1, "send_at": 3, "request": 4})
                res = tr.validate_rows(t, m, now=NOW, require_request=True)
                self.assertTrue(all(r["ok"] for r in res), res)
                self.assertEqual(res[0]["send_at"], "2026-12-05T10:00:00")
                self.assertTrue(all(r["email"].endswith("@example.com") for r in res))


if __name__ == "__main__":
    unittest.main()
