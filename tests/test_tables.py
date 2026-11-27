"""Lectores de CSV y XLSX y proceso lector aislado (Fase 6, paso 2)."""
from __future__ import annotations

import io
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path

from core import table_reader as tr
from tables import readers as rd
from tables.readers import TableError, read_table

TEST_READER_AC = "Automato.Test.TableReader"

NS = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
WORKBOOK = (f'<workbook {NS} xmlns:r="http://schemas.openxmlformats.org/officeDocument/'
            '2006/relationships"><sheets><sheet name="H" sheetId="1" r:id="rId1"/>'
            '</sheets></workbook>')
RELS = ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>')


def sheet(rows: str) -> str:
    return f"<worksheet {NS}><sheetData>{rows}</sheetData></worksheet>"


def make_xlsx(sheet_xml: str, shared: str | None = None, styles: str | None = None,
              extra: dict | None = None, rels: str = RELS, encrypt_flag: bool = False) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/workbook.xml", WORKBOOK)
        z.writestr("xl/_rels/workbook.xml.rels", rels)
        z.writestr("xl/worksheets/sheet1.xml", sheet_xml)
        if shared is not None:
            z.writestr("xl/sharedStrings.xml", f"<sst {NS}>{shared}</sst>")
        if styles is not None:
            z.writestr("xl/styles.xml", f"<styleSheet {NS}>{styles}</styleSheet>")
        for k, v in (extra or {}).items():
            z.writestr(k, v)
    data = buf.getvalue()
    if encrypt_flag:   # marca de cifrado (bit 0 de flags) en el directorio central
        b = bytearray(data)
        i = b.find(b"PK")
        while i != -1:
            b[i + 8] |= 1
            i = b.find(b"PK", i + 4)
        data = bytes(b)
    return data


def code(raw: bytes, name: str) -> str:
    with self_raises() as box:
        read_table(raw, name)
    return box.code


class self_raises:
    def __enter__(self):
        return self

    def __exit__(self, et, ev, tb):
        if et is None:
            raise AssertionError("no se rechazó")
        if not issubclass(et, TableError):
            return False
        self.code = ev.code
        return True


class CsvTests(unittest.TestCase):
    def test_semicolon_and_comma(self):
        t = read_table("Nombre;Correo\nAna;ana@example.com\n".encode(), "a.csv")
        self.assertEqual((t["headers"], t["rows"]), (["Nombre", "Correo"], [["Ana", "ana@example.com"]]))
        t = read_table(b'Nombre,Correo\r\n"P, Ana",a@b.es\r\n', "a.csv")
        self.assertEqual(t["rows"], [["P, Ana", "a@b.es"]])

    def test_encodings(self):
        self.assertEqual(read_table("\ufeffNombre;Año\nPeña;1\n".encode("utf-8"), "a.csv")["headers"],
                         ["Nombre", "Año"])
        self.assertEqual(read_table("Nombre;Año\nPeña;1\n".encode("cp1252"), "a.csv")["rows"],
                         [["Peña", "1"]])
        self.assertEqual(code(b"a;b\n\x81\x8d;1\n", "a.csv"), "bad_encoding")
        self.assertEqual(code(b"\xef\xbb\xbfa;\xff\n", "a.csv"), "bad_encoding")

    def test_shape_and_padding(self):
        t = read_table(b"a;b;c\n1\n\n;;\n", "a.csv")
        self.assertEqual(t["rows"], [["1", "", ""]])          # filas vacías finales fuera
        t = read_table(b"a;b\n1;2;3\n", "a.csv")
        self.assertEqual(t["headers"], ["a", "b", ""])       # ancho uniforme

    def test_rejections(self):
        self.assertEqual(code(b"", "a.csv"), "empty")
        self.assertEqual(code(b";;\n1;2\n", "a.csv"), "no_headers")
        self.assertEqual(code(b"a;b\n1\x002\n", "a.csv"), "binary_content")
        self.assertEqual(code(b'a;b\n"abc\n', "a.csv"), "bad_csv")
        self.assertEqual(code(b"a\n" + b"x\n" * (rd.MAX_ROWS + 1), "a.csv"), "too_many_rows")
        self.assertEqual(code(";".join(["c"] * (rd.MAX_COLS + 1)).encode(), "a.csv"),
                         "too_many_columns")
        self.assertEqual(code(b"a\n" + b"x" * (rd.MAX_CELL_CHARS + 1), "a.csv"), "cell_too_long")
        self.assertEqual(code(b"a" * (rd.MAX_FILE_BYTES + 1), "a.csv"), "file_too_big")
        self.assertEqual(code(b"a;b\n", "a.exe"), "unsupported_type")

    def test_limits_exact_ok(self):
        t = read_table(b"a\n" + b"x\n" * rd.MAX_ROWS, "a.csv")
        self.assertEqual(len(t["rows"]), rd.MAX_ROWS)


class XlsxTests(unittest.TestCase):
    def test_values(self):
        raw = make_xlsx(
            sheet('<row r="1"><c r="A1" t="s"><v>0</v></c><c r="C1" t="inlineStr"><is><t>Hora'
                  '</t></is></c></row><row r="2"><c r="A2" t="s"><v>1</v></c>'
                  '<c r="B2"><f>1+1</f><v>2</v></c><c r="C2" s="1"><v>45000.5</v></c>'
                  '<c r="D2" t="b"><v>1</v></c><c r="E2" t="e"><v>#N/A</v></c></row>'),
            shared='<si><t>Nombre</t></si><si><r><t>Pe</t></r><r><t>ña</t></r>'
                   '<rPh><t>x</t></rPh></si>',
            styles='<cellXfs><xf numFmtId="0"/><xf numFmtId="22"/></cellXfs>')
        t = read_table(raw, "libro.xlsx")
        self.assertEqual(t["headers"], ["Nombre", "", "Hora", "", ""])
        self.assertEqual(t["rows"], [["Peña", "2", "45000.5", "VERDADERO", "#N/A"]])
        self.assertEqual(t["dates"], [[0, 2]])

    def test_custom_date_format(self):
        raw = make_xlsx(sheet('<row r="1"><c r="A1" t="inlineStr"><is><t>h</t></is></c></row>'
                              '<row r="2"><c r="A2" s="1"><v>1</v></c><c r="B2" s="2"><v>2</v></c>'
                              '</row>'),
                        styles='<numFmts><numFmt numFmtId="164" formatCode="dd/mm/yyyy hh:mm"/>'
                               '<numFmt numFmtId="165" formatCode="&quot;d&quot;0.00"/></numFmts>'
                               '<cellXfs><xf numFmtId="0"/><xf numFmtId="164"/>'
                               '<xf numFmtId="165"/></cellXfs>')
        self.assertEqual(read_table(raw, "a.xlsx")["dates"], [[0, 0]])

    def test_hostile_xml(self):
        dtd = ('<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]>'
               + sheet('<row r="1"><c r="A1" t="inlineStr"><is><t>&a;</t></is></c></row>'))
        self.assertEqual(code(make_xlsx(dtd), "a.xlsx"), "xml_dtd")
        xxe = ('<?xml version="1.0"?><!DOCTYPE x SYSTEM "file:///c:/windows/win.ini">'
               + sheet(""))
        self.assertEqual(code(make_xlsx(xxe), "a.xlsx"), "xml_dtd")
        self.assertEqual(code(make_xlsx("<worksheet><sheetData>"), "a.xlsx"), "bad_xml")

    def test_zip_bomb_and_damage(self):
        bomb = make_xlsx(sheet(""), extra={"xl/sharedStrings.xml": "<sst>" + " " * (60 * 1024 * 1024)
                                           + "</sst>"})
        self.assertLess(len(bomb), rd.MAX_FILE_BYTES)
        self.assertEqual(code(bomb, "a.xlsx"), "too_big")
        self.assertEqual(code(b"PK\x03\x04" + b"\x00" * 100, "a.xlsx"), "bad_zip")
        self.assertEqual(code(make_xlsx(sheet(""), encrypt_flag=True), "a.xlsx"), "xls_or_encrypted")

    def test_ole_and_extensions(self):
        self.assertEqual(code(rd.OLE_MAGIC + b"\x00" * 64, "a.xls"), "xls_or_encrypted")
        self.assertEqual(code(rd.OLE_MAGIC + b"\x00" * 64, "a.xlsx"), "xls_or_encrypted")
        self.assertEqual(code(b"hola", "a.xls"), "xls_or_encrypted")
        self.assertEqual(code(make_xlsx(sheet("")), "a.zip"), "unsupported_type")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("word/document.xml", "<w/>")
        self.assertEqual(code(buf.getvalue(), "a.xlsx"), "not_a_spreadsheet")

    def test_relationship_target_is_confined(self):
        rels = RELS.replace("worksheets/sheet1.xml", "../../../secret.xml")
        raw = make_xlsx(sheet('<row r="1"><c r="A1" t="inlineStr"><is><t>ok</t></is></c></row>'),
                        rels=rels, extra={"secret.xml": sheet("")})
        self.assertEqual(read_table(raw, "a.xlsx")["headers"], ["ok"])   # vuelve a sheet1

    def test_limits(self):
        far_col = sheet('<row r="1"><c r="BA1" t="inlineStr"><is><t>x</t></is></c></row>')
        self.assertEqual(code(make_xlsx(far_col), "a.xlsx"), "too_many_columns")
        far_row = sheet('<row r="1"><c r="A1" t="inlineStr"><is><t>h</t></is></c></row>'
                        '<row r="1048576"><c r="A1048576" t="inlineStr"><is><t>x</t></is></c></row>')
        self.assertEqual(code(make_xlsx(far_row), "a.xlsx"), "too_many_rows")
        empty_far = sheet('<row r="1"><c r="A1" t="inlineStr"><is><t>h</t></is></c></row>'
                          '<row r="1048576"><c r="XFD1048576"/></row>')
        self.assertEqual(read_table(make_xlsx(empty_far), "a.xlsx")["headers"], ["h"])
        long_shared = make_xlsx(sheet('<row r="1"><c r="A1" t="s"><v>0</v></c></row>'),
                                shared=f"<si><t>{'x' * (rd.MAX_CELL_CHARS + 1)}</t></si>")
        self.assertEqual(code(long_shared, "a.xlsx"), "cell_too_long")
        unused_long = make_xlsx(sheet('<row r="1"><c r="A1" t="s"><v>1</v></c></row>'),
                                shared=f"<si><t>{'x' * (rd.MAX_CELL_CHARS + 1)}</t></si>"
                                       "<si><t>ok</t></si>")
        self.assertEqual(read_table(unused_long, "a.xlsx")["headers"], ["ok"])
        # Fuzzing (2026-11-27): una celda repetida no duplica su marca de fecha.
        dup = make_xlsx(sheet('<row r="1"><c r="A1" t="inlineStr"><is><t>h</t></is></c></row>'
                              '<row r="2"><c r="A2" s="1"><v>1</v></c><c r="A2" s="1"><v>2</v></c>'
                              '<c r="B2" s="1"><v>3</v></c><c r="B2"><v>4</v></c></row>'),
                        styles='<cellXfs><xf numFmtId="0"/><xf numFmtId="22"/></cellXfs>')
        t = read_table(dup, "a.xlsx")
        self.assertEqual((t["rows"], t["dates"]), ([["2", "4"]], [[0, 0]]))
        tr.validate_table(t)
        # Fuzzing: versión de ZIP no soportada -> error controlado.
        raw = bytearray(make_xlsx(sheet("")))
        i = raw.find(b"PK\x01\x02")
        while i != -1:
            raw[i + 6], raw[i + 7] = 138, 0
            i = raw.find(b"PK\x01\x02", i + 4)
        self.assertEqual(code(bytes(raw), "a.xlsx"), "bad_zip")
        bad_index = make_xlsx(sheet('<row r="1"><c r="A1" t="s"><v>7</v></c></row>'), shared="")
        self.assertEqual(code(bad_index, "a.xlsx"), "bad_xml")


class ValidateReplyTests(unittest.TestCase):
    OK = {"format": "csv", "headers": ["a", "b"], "rows": [["1", "2"]], "dates": [[0, 1]]}

    def test_good(self):
        self.assertEqual(tr.validate_table(dict(self.OK)), self.OK)

    def test_hostile_replies(self):
        bad = [
            {**self.OK, "extra": 1},
            {**self.OK, "format": "xls"},
            {**self.OK, "headers": []},
            {**self.OK, "headers": ["", ""], "rows": []},
            {**self.OK, "rows": [["1"]]},
            {**self.OK, "rows": [["1", 2]]},
            {**self.OK, "rows": [["1", "x" * (rd.MAX_CELL_CHARS + 1)]]},
            {**self.OK, "rows": [["1", "2"]] * (rd.MAX_ROWS + 1)},
            {**self.OK, "headers": ["h"] * (rd.MAX_COLS + 1)},
            {**self.OK, "dates": [[1, 0]]},
            {**self.OK, "dates": [[0, True]]},
            {**self.OK, "dates": [[0]]},
        ]
        for body in bad:
            with self.subTest(body=str(body)[:80]), self.assertRaises(tr.TableReadError) as cm:
                tr.validate_table(body)
            self.assertEqual(cm.exception.code, "reader_failed")

    def test_unknown_code_is_generic(self):
        self.assertEqual(tr.TableReadError("<script>").code, "unreadable")
        for c in tr.MESSAGES:
            self.assertTrue(tr.TableReadError(c).args[0])


class FakeAudit:
    def __init__(self):
        self.events = []

    def write(self, event, **fields):
        self.events.append((event, fields))


class IsolatedReaderTests(unittest.TestCase):
    """El lector de verdad, en su AppContainer de pruebas."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_csv_and_xlsx_end_to_end_and_audit(self):
        f = self.dir / "Clientes secretos.csv"
        f.write_bytes("Nombre;Correo\nAna;ana@example.com\n".encode())
        audit = FakeAudit()
        t = tr.read_file(f, audit=audit, ac_name=TEST_READER_AC)
        self.assertEqual(t["rows"], [["Ana", "ana@example.com"]])
        x = self.dir / "b.xlsx"
        x.write_bytes(make_xlsx(sheet('<row r="1"><c r="A1" t="inlineStr"><is><t>Correo</t></is>'
                                      '</c></row>')))
        self.assertEqual(tr.read_file(x, audit=audit, ac_name=TEST_READER_AC)["headers"], ["Correo"])
        text = repr(audit.events)
        self.assertIn("table_read", text)
        for secret in ("Clientes", "secretos", "ana@example.com", "Ana"):
            self.assertNotIn(secret, text)

    def test_errors_cross_the_boundary_as_codes(self):
        audit = FakeAudit()
        f = self.dir / "viejo.xls"
        f.write_bytes(rd.OLE_MAGIC + b"\x00" * 64)
        with self.assertRaises(tr.TableReadError) as cm:
            tr.read_file(f, audit=audit, ac_name=TEST_READER_AC)
        self.assertEqual(cm.exception.code, "xls_or_encrypted")
        self.assertIn("guárdalo como .xlsx", str(cm.exception))
        self.assertEqual(audit.events[-1][0], "table_rejected")

    def test_file_checks_in_supervisor(self):
        with self.assertRaises(tr.TableReadError) as cm:
            tr.read_file(self.dir / "no-existe.csv", ac_name=TEST_READER_AC)
        self.assertEqual(cm.exception.code, "not_a_file")
        with self.assertRaises(tr.TableReadError) as cm:
            tr.read_file(self.dir, ac_name=TEST_READER_AC)
        self.assertEqual(cm.exception.code, "not_a_file")
        big = self.dir / "grande.csv"
        big.write_bytes(b"a" * (rd.MAX_FILE_BYTES + 1))
        with self.assertRaises(tr.TableReadError) as cm:
            tr.read_file(big, ac_name=TEST_READER_AC)
        self.assertEqual(cm.exception.code, "file_too_big")


if __name__ == "__main__":
    unittest.main()
