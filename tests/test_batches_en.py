"""Plantillas y mensajes de los lotes en inglés."""
from __future__ import annotations

import unittest
from datetime import datetime

from core import i18n
from core import table_reader as treader
from core import table_rows as tr
from core import table_templates as tt
from tables.readers import read_table

NOW = datetime(2026, 11, 28, 9, 0)
EN_HEADERS = ["Email", "Name", "Company", "Send time", "Request"]


class TemplatesEnglish(unittest.TestCase):
    def setUp(self):
        i18n.set_language("en")

    def tearDown(self):
        i18n.set_language("es")

    def test_templates_in_english_validate_as_is(self):
        for raw, name in ((tt.build_xlsx(NOW), "t.xlsx"), (tt.build_csv(NOW), "t.csv")):
            with self.subTest(name=name):
                table = read_table(raw, name)
                self.assertEqual(table["headers"], EN_HEADERS)
                self.assertIn("Example Inc.", table["rows"][0])
                mapping = tr.suggest_mapping(table["headers"])
                self.assertEqual(mapping, {"email": 0, "name": 1, "send_at": 3, "request": 4})
                res = tr.validate_rows(table, mapping, now=NOW, require_request=True)
                self.assertTrue(all(r["ok"] for r in res), res)

    def test_spanish_is_unchanged_after_restoring(self):
        i18n.set_language("es")
        self.assertEqual(read_table(tt.build_csv(NOW), "t.csv")["headers"], tt.HEADERS)

    def test_english_aliases(self):
        for header, role in (("Email address", "email"), ("Full name", "name"),
                             ("Send date", "send_at"), ("Instructions", "request")):
            with self.subTest(header=header):
                self.assertEqual(tr.suggest_mapping([header]), {role: 0})

    def test_messages_translate(self):
        self.assertEqual(tr.row_message("missing_email"), "The email is missing.")
        self.assertIn("366", tr.row_message("send_at_too_far"))
        self.assertEqual(str(treader.TableReadError("empty")), "The file is empty.")
        self.assertIn("MB", str(treader.TableReadError("file_too_big")))


if __name__ == "__main__":
    unittest.main()
