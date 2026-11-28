"""Plantillas de ejemplo para los envíos por lotes (Fase 6, paso 3).

XLSX (decisión del usuario, 2026-11-28) y CSV, con la biblioteca estándar. Las
direcciones son de example.com (dominio reservado: nunca llegan a nadie) y la
hora de ejemplo es dentro de una semana, para que la plantilla valide tal cual.
"""
from __future__ import annotations

import io
import zipfile
from datetime import datetime, timedelta
from xml.sax.saxutils import escape

from core.i18n import N_, t
from core.i18n import t as tr
from core.table_rows import EXCEL_EPOCH

# Los textos están en español (clave de traducción); se traducen al generar.
HEADERS = [N_("Correo"), N_("Nombre"), N_("Empresa"), N_("Hora de envío"), N_("Petición")]
EXAMPLES = [
    ("ana@example.com", "Ana", N_("Ejemplo S.L."),
     N_("Recordarle la reunión del jueves y pedirle que confirme.")),
    ("luis@example.com", "Luis", N_("Ejemplo S.L."),
     N_("Agradecerle el pedido y enviarle el horario de entrega.")),
]


def _headers() -> list[str]:
    return [tr(h) for h in HEADERS]


def _examples() -> list[tuple[str, str, str, str]]:
    return [(email, name, tr(company), tr(request)) for email, name, company, request in EXAMPLES]


def _when(now: datetime | None) -> datetime:
    base = (now or datetime.now()) + timedelta(days=7)
    return base.replace(hour=10, minute=0, second=0, microsecond=0)


def build_csv(now: datetime | None = None) -> bytes:
    when = _when(now).strftime("%d/%m/%Y %H:%M")
    lines = [";".join(_headers())]
    for email, name, company, request in _examples():
        lines.append(";".join([email, name, company, when, f'"{request}"']))
    # UTF-8 con BOM: así Excel muestra bien las tildes al abrirlo.
    return ("﻿" + "\r\n".join(lines) + "\r\n").encode("utf-8")


def _col(i: int) -> str:
    return chr(ord("A") + i)


def build_xlsx(now: datetime | None = None) -> bytes:
    when = _when(now)
    serial = (when - EXCEL_EPOCH).days + (when - EXCEL_EPOCH).seconds / 86400

    def text(ref: str, value: str, style: int = 0) -> str:
        return (f'<c r="{ref}" t="inlineStr" s="{style}"><is><t xml:space="preserve">'
                f"{escape(value)}</t></is></c>")

    rows = ['<row r="1">' + "".join(text(f"{_col(i)}1", h, 1) for i, h in enumerate(_headers()))
            + "</row>"]
    for n, (email, name, company, request) in enumerate(_examples(), start=2):
        rows.append(f'<row r="{n}">' + text(f"A{n}", email) + text(f"B{n}", name)
                    + text(f"C{n}", company) + f'<c r="D{n}" s="2"><v>{serial!r}</v></c>'
                    + text(f"E{n}", request) + "</row>")
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    rel_ns = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    pkg_rel = "http://schemas.openxmlformats.org/package/2006/relationships"
    ct = "application/vnd.openxmlformats-officedocument.spreadsheetml"
    parts = {
        "[Content_Types].xml":
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
            'relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
            f'<Override PartName="/xl/workbook.xml" ContentType="{ct}.sheet.main+xml"/>'
            f'<Override PartName="/xl/worksheets/sheet1.xml" ContentType="{ct}.worksheet+xml"/>'
            f'<Override PartName="/xl/styles.xml" ContentType="{ct}.styles+xml"/></Types>',
        "_rels/.rels":
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships '
            f'xmlns="{pkg_rel}"><Relationship Id="rId1" Type="{rel_ns}/officeDocument" '
            'Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml":
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook {ns} '
            f'xmlns:r="{rel_ns}"><sheets><sheet name="{escape(t("Envíos"))}" sheetId="1" r:id="rId1"/>'
            "</sheets></workbook>",
        "xl/_rels/workbook.xml.rels":
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships '
            f'xmlns="{pkg_rel}"><Relationship Id="rId1" Type="{rel_ns}/worksheet" '
            'Target="worksheets/sheet1.xml"/><Relationship Id="rId2" '
            f'Type="{rel_ns}/styles" Target="styles.xml"/></Relationships>',
        "xl/styles.xml":
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><styleSheet {ns}>'
            '<numFmts count="1"><numFmt numFmtId="164" formatCode="dd/mm/yyyy hh:mm"/>'
            '</numFmts><fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
            '<font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
            '<fills count="2"><fill><patternFill patternType="none"/></fill>'
            '<fill><patternFill patternType="gray125"/></fill></fills>'
            '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border>'
            '</borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" '
            'borderId="0"/></cellStyleXfs><cellXfs count="3">'
            '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
            '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>'
            '<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" '
            'applyNumberFormat="1"/></cellXfs></styleSheet>',
        "xl/worksheets/sheet1.xml":
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet {ns}>'
            '<cols><col min="1" max="1" width="24" customWidth="1"/>'
            '<col min="2" max="3" width="16" customWidth="1"/>'
            '<col min="4" max="4" width="18" customWidth="1"/>'
            '<col min="5" max="5" width="60" customWidth="1"/></cols>'
            f'<sheetData>{"".join(rows)}</sheetData></worksheet>',
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, xml in parts.items():
            z.writestr(name, xml.encode("utf-8"))
    return buf.getvalue()
