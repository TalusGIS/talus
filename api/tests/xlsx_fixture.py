"""Build small `.xlsx` files in memory for the XLSForm tests, with the standard library only.

`make_xlsx({"survey": rows, "choices": rows, "settings": rows})` gives the bytes of a workbook whose sheets hold the
rows as text cells. A cell may be a `Formula(cached, formula)` to hold a formula with (or without) a saved value, or
`Shared(text)` to be written as a shared string. `parts` adds or replaces raw parts (to build hostile files).
"""
from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass
from xml.sax.saxutils import escape

NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
RNS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PNS = "http://schemas.openxmlformats.org/package/2006/relationships"
SHEET_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"


@dataclass
class Formula:
    cached: str | None
    formula: str


@dataclass
class Shared:
    text: str


def _col(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def sheet_xml(rows: list[list[object]], shared: list[str]) -> str:
    out = [f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="{NS}"><sheetData>']
    for ri, row in enumerate(rows, start=1):
        out.append(f'<row r="{ri}">')
        for ci, v in enumerate(row):
            ref = f"{_col(ci)}{ri}"
            if v is None or v == "":
                continue
            if isinstance(v, Formula):
                cached = f"<v>{escape(v.cached)}</v>" if v.cached is not None else ""
                out.append(f'<c r="{ref}" t="str"><f>{escape(v.formula)}</f>{cached}</c>')
            elif isinstance(v, Shared):
                shared.append(v.text)
                out.append(f'<c r="{ref}" t="s"><v>{len(shared) - 1}</v></c>')
            elif isinstance(v, bool):
                out.append(f'<c r="{ref}" t="b"><v>{1 if v else 0}</v></c>')
            elif isinstance(v, (int, float)):
                out.append(f'<c r="{ref}"><v>{v}</v></c>')
            else:
                out.append(f'<c r="{ref}" t="inlineStr"><is><t>{escape(str(v))}</t></is></c>')
        out.append("</row>")
    out.append("</sheetData></worksheet>")
    return "".join(out)


def make_xlsx(sheets: dict[str, list[list[object]]], parts: dict[str, bytes | str] | None = None,
              rel_targets: dict[str, str] | None = None) -> bytes:
    shared: list[str] = []
    names = list(sheets)
    files: dict[str, bytes | str] = {}
    for i, name in enumerate(names, start=1):
        files[f"xl/worksheets/sheet{i}.xml"] = sheet_xml(sheets[name], shared)
    sheets_xml = "".join(f'<sheet name="{escape(n)}" sheetId="{i}" r:id="rId{i}"/>' for i, n in enumerate(names, 1))
    files["xl/workbook.xml"] = (f'<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="{NS}" xmlns:r="{RNS}">'
                                f"<sheets>{sheets_xml}</sheets></workbook>")
    rels = "".join(
        f'<Relationship Id="rId{i}" Type="{SHEET_TYPE}" '
        f'Target="{escape((rel_targets or {}).get(n, f"worksheets/sheet{i}.xml"))}"/>'
        for i, n in enumerate(names, 1))
    files["xl/_rels/workbook.xml.rels"] = f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="{PNS}">{rels}</Relationships>'
    if shared:
        si = "".join(f"<si><t>{escape(t)}</t></si>" for t in shared)
        files["xl/sharedStrings.xml"] = f'<?xml version="1.0" encoding="UTF-8"?><sst xmlns="{NS}">{si}</sst>'
    files["[Content_Types].xml"] = '<?xml version="1.0" encoding="UTF-8"?><Types/>'
    files.update(parts or {})
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


SURVEY_HEAD = ["type", "name", "label", "required", "relevant", "constraint", "calculation", "default", "readonly",
               "choice_filter", "appearance", "bind::esri:fieldType", "hint"]


def survey_row(type_: str, name: str, label: str = "", **cols: str) -> list[object]:
    row: list[object] = [""] * len(SURVEY_HEAD)
    row[0], row[1], row[2] = type_, name, label or name
    for k, v in cols.items():
        row[SURVEY_HEAD.index(k.replace("esri_fieldType", "bind::esri:fieldType"))] = v
    return row
