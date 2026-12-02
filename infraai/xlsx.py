"""Write small, deterministic .xlsx workbooks with the standard library only.

Delivery practice reported by the sewer association is a PDF overall report plus an
Excel 이상항목 집계표. This writer covers that second file without adding a runtime
dependency. Strings are written as inline strings, so cell text is never evaluated
as a formula by spreadsheet programs.
"""
from io import BytesIO
import math
import re
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

_INVALID_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")
_SHEET_NAME = re.compile(r"[\[\]:*?/\\]")
MAX_ROWS = 1_048_576


def _col(index):
    name = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        name = chr(65 + rem) + name
    return name


def _text(value):
    return escape(_INVALID_XML.sub("�", value))


def _cell(ref, value, header=False):
    style = ' s="1"' if header else ""
    if value is None or value == "":
        return f'<c r="{ref}"{style}/>'
    if isinstance(value, bool):
        return f'<c r="{ref}" t="b"{style}><v>{int(value)}</v></c>'
    if isinstance(value, (int, float)) and math.isfinite(value):
        return f'<c r="{ref}"{style}><v>{value!r}</v></c>'
    return f'<c r="{ref}" t="inlineStr"{style}><is><t xml:space="preserve">{_text(str(value))}</t></is></c>'


def _display_width(value):
    """Excel column units: Hangul and other wide glyphs take about two."""
    import unicodedata
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in str(value or ""))


def _sheet(headers, rows):
    if len(rows) + 1 > MAX_ROWS:
        raise ValueError("엑셀 시트 행 한도를 초과합니다.")
    lines = []
    for r, values in enumerate([headers] + rows, start=1):
        cells = "".join(_cell(f"{_col(c)}{r}", v, header=r == 1) for c, v in enumerate(values))
        lines.append(f'<row r="{r}">{cells}</row>')
    widths = "".join(
        f'<col min="{i + 1}" max="{i + 1}" width="{min(60, max(8, 2 + max(_display_width(v) for v in [h] + [row[i] for row in rows])) * 1.2):.1f}" customWidth="1"/>'
        for i, h in enumerate(headers))
    pane = ('<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" '
            'state="frozen"/></sheetView></sheetViews>')
    last = f"{_col(max(len(headers) - 1, 0))}{len(rows) + 1}"
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            f'{pane}<cols>{widths}</cols><sheetData>{"".join(lines)}</sheetData>'
            f'<autoFilter ref="A1:{last}"/></worksheet>')


def workbook(sheets):
    """sheets: ordered list of (name, headers, rows). Returns .xlsx bytes."""
    if not sheets:
        raise ValueError("시트가 하나 이상 필요합니다.")
    names = []
    for name, headers, rows in sheets:
        if not name or len(name) > 31 or _SHEET_NAME.search(name) or name in names:
            raise ValueError("엑셀 시트 이름을 확인하세요.")
        if any(len(row) != len(headers) for row in rows):
            raise ValueError("시트 행의 열 수가 머리행과 다릅니다.")
        names.append(name)
    ct = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
          '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
          '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>']
    ct += [f'<Override PartName="/xl/worksheets/sheet{i}.xml" '
           'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
           for i in range(1, len(sheets) + 1)]
    ct.append("</Types>")
    files = {
        "[Content_Types].xml": "".join(ct),
        "_rels/.rels": ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
                        '</Relationships>'),
        "xl/workbook.xml": ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
                            + "".join(f'<sheet name="{_text(n)}" sheetId="{i}" r:id="rId{i}"/>'
                                      for i, n in enumerate(names, start=1))
                            + "</sheets></workbook>"),
        "xl/_rels/workbook.xml.rels": ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                                       '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                                       + "".join(f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>'
                                                 for i in range(1, len(sheets) + 1))
                                       + f'<Relationship Id="rId{len(sheets) + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
                                       '</Relationships>'),
        "xl/styles.xml": ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                          '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                          '<fonts count="2"><font><sz val="11"/><name val="Malgun Gothic"/></font>'
                          '<font><b/><sz val="11"/><name val="Malgun Gothic"/></font></fonts>'
                          '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
                          '<fill><patternFill patternType="solid"><fgColor rgb="FFEDF5F2"/></patternFill></fill></fills>'
                          '<borders count="1"><border/></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
                          '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/></cellXfs>'
                          '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
                          '</styleSheet>'),
    }
    for i, (_, headers, rows) in enumerate(sheets, start=1):
        files[f"xl/worksheets/sheet{i}.xml"] = _sheet(list(headers), [list(r) for r in rows])
    out = BytesIO()
    with ZipFile(out, "w") as archive:
        for name in ["[Content_Types].xml"] + sorted(k for k in files if k != "[Content_Types].xml"):
            archive.writestr(ZipInfo(name), files[name].encode(), compress_type=ZIP_DEFLATED)
    return out.getvalue()
