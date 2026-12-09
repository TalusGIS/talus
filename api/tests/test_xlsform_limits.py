"""The XLSForm importer against files built to hurt it, and against the largest forms it should still read.

Three things are held here:

* Reading costs memory and time in step with what is kept, not with what the file can be made to unpack into: a
  small file dense with elements, attributes, nesting, names or namespaces is refused before it is built, a text that
  thousands of cells point at is held once, and the largest form the row limits allow is read without holding a whole
  sheet at once.
* Every file that cannot be read ends in `XlsxError` with a sentence, whatever is wrong with the zip or its parts; and
  no expression under the length cap, of any shape, ends in anything but a report entry.
* What the preview accepts, the database accepts: a choice name, a number or a choice past a list's cut that could not
  be stored is reported on its row and left out.
"""
from __future__ import annotations

import gc
import io
import json
import random
import time
import tracemalloc
import zipfile

import pytest

from app.xlsform import convert as C
from app.xlsform import expr as X
from app.xlsform import reader as R
from app.xlsform.convert import convert
from app.xlsform.reader import XlsxError, read_xlsform
from tests.xlsx_fixture import NS, PNS, RNS, SHEET_TYPE, SURVEY_HEAD, Shared, make_xlsx, survey_row as r

MB = 1024 * 1024
DECL = '<?xml version="1.0" encoding="UTF-8"?>'


def _zip(files: dict[str, bytes | str], method: int = zipfile.ZIP_DEFLATED) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", method) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _parts(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return {n: zf.read(n) for n in zf.namelist()}


GOOD = make_xlsx({"survey": [SURVEY_HEAD, r("geopoint", "loc"), r("text", "a")]})


def _good_with(**parts: bytes | str) -> bytes:
    """The good file with some of its parts replaced: workbook, rels, strings, sheet."""
    names = {"workbook": "xl/workbook.xml", "rels": "xl/_rels/workbook.xml.rels",
             "strings": "xl/sharedStrings.xml", "sheet": "xl/worksheets/sheet1.xml"}
    files = _parts(GOOD)
    for k, v in parts.items():
        files[names[k]] = v
    return _zip(files)


def _sheet(inner: str, before: str = "", after: str = "") -> str:
    return f'{DECL}<worksheet xmlns="{NS}">{before}<sheetData>{inner}</sheetData>{after}</worksheet>'


def _cell(ref: str, text: str) -> str:
    return f'<c r="{ref}" t="inlineStr"><is><t>{text}</t></is></c>'


HEAD_ROW = f'<row r="1">{_cell("A1", "type")}{_cell("B1", "name")}</row>'


def _peak(fn):
    """What `fn` returns or raises, and the most memory held at one time while it ran."""
    gc.collect()
    tracemalloc.start()
    try:
        try:
            out = fn()
        except XlsxError as exc:
            out = exc
        return out, tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


# --- memory: a small file must not cost what it can be made to unpack into ----------------------------------------

JUNK = "<a/>" * 2_490_000          # just under the cap on one part's bytes


def _dense_file() -> bytes:
    """A valid form of a few kilobytes whose workbook, relationships and shared strings are packed with empty
    elements."""
    wb = (f'{DECL}<workbook xmlns="{NS}" xmlns:r="{RNS}"><sheets><sheet name="survey" sheetId="1" r:id="rId1"/>'
          f"</sheets><x>{JUNK}</x></workbook>")
    rels = (f'{DECL}<Relationships xmlns="{PNS}"><Relationship Id="rId1" Type="{SHEET_TYPE}" '
            f'Target="worksheets/sheet1.xml"/><x>{JUNK}</x></Relationships>')
    strings = f'{DECL}<sst xmlns="{NS}">' + "<si/>" * 1_000_000 + "</sst>"
    return _zip({"xl/workbook.xml": wb, "xl/_rels/workbook.xml.rels": rels, "xl/sharedStrings.xml": strings,
                 "xl/worksheets/sheet1.xml": _sheet(HEAD_ROW)})


def test_a_small_file_dense_with_elements_is_refused_and_never_built():
    data = _dense_file()
    assert len(data) < 100_000
    got, peak = _peak(lambda: read_xlsform(data))
    assert isinstance(got, XlsxError) and "far more than an XLSForm" in str(got), got
    # one part's bytes (10 MB) and a piece of it built; read whole, the three parts were some 560 MB
    assert peak < 24 * MB, f"{peak / MB:.0f} MB held"


@pytest.mark.parametrize("part, xml, words", [
    ("workbook", f'{DECL}<workbook xmlns="{NS}" xmlns:r="{RNS}"><sheets><sheet name="survey" sheetId="1" '
                 f'r:id="rId1"/></sheets><x>{"<a/>" * 30_000}</x></workbook>', "far more than an XLSForm"),
    ("rels", f'{DECL}<Relationships xmlns="{PNS}"><Relationship Id="rId1" Type="{SHEET_TYPE}" '
             f'Target="worksheets/sheet1.xml"/><x>{"<a/>" * 30_000}</x></Relationships>', "far more than an XLSForm"),
    ("strings", f'{DECL}<sst xmlns="{NS}">{"<si/>" * 300_000}</sst>', "more distinct texts"),
    ("strings", f'{DECL}<sst xmlns="{NS}"><x>{JUNK}</x></sst>', "far more than an XLSForm"),
    ("sheet", _sheet(HEAD_ROW, after=f"<x>{JUNK}</x>"), "far more than an XLSForm"),
], ids=["workbook", "relationships", "strings-count", "strings-nodes", "sheet-nodes"])
def test_each_part_has_its_own_cap(part, xml, words):
    with pytest.raises(XlsxError, match=words):
        read_xlsform(_good_with(**{part: xml}))


def test_the_parts_together_have_a_cap():
    """Each sheet here is under the cap on one part; together they are past the cap on all."""
    names = ["survey", "choices", "settings"]
    sheets = "".join(f'<sheet name="{n}" sheetId="{i}" r:id="rId{i}"/>' for i, n in enumerate(names, 1))
    rels = "".join(f'<Relationship Id="rId{i}" Type="{SHEET_TYPE}" Target="worksheets/sheet{i}.xml"/>'
                   for i in range(1, 4))
    sheet = _sheet(HEAD_ROW, after=f'<x>{"<a/>" * 1_200_000}</x>')
    files = {"xl/workbook.xml": f'{DECL}<workbook xmlns="{NS}" xmlns:r="{RNS}"><sheets>{sheets}</sheets></workbook>',
             "xl/_rels/workbook.xml.rels": f'{DECL}<Relationships xmlns="{PNS}">{rels}</Relationships>'}
    three = _zip({**files, **{f"xl/worksheets/sheet{i}.xml": sheet for i in range(1, 4)}})
    assert len(three) < 100_000
    with pytest.raises(XlsxError, match="The settings sheet holds far more than an XLSForm"):
        read_xlsform(three)
    assert 1_200_000 < R.MAX_PART_NODES and 2 * 1_200_000 < R.MAX_TOTAL_NODES < 3 * 1_200_000


def test_what_is_not_kept_is_let_go_as_it_is_read():
    """Under the cap on a part, elements the reader has no use for are counted and never built."""
    row = f'<row r="2">{"<a/>" * 100_000}{_cell("A2", "text")}{"<b><a/></b>" * 50_000}{_cell("B2", "q")}</row>'
    data = _good_with(sheet=_sheet(HEAD_ROW + row, before=f'<x>{"<a/>" * 100_000}</x>',
                                   after=f'<y>{"<z><a/></z>" * 50_000}</y>'),
                      strings=f'{DECL}<sst xmlns="{NS}"><x>{"<a/>" * 100_000}</x><si><t>s</t></si></sst>')
    got, peak = _peak(lambda: read_xlsform(data))
    assert got["survey"] == [(1, ["type", "name"]), (2, ["text", "q"])]
    # 450,000 elements were read; kept as they were built they would be some 40 MB
    assert peak < 12 * MB, f"{peak / MB:.0f} MB held"


def test_one_element_with_a_great_many_attributes_is_refused_before_they_are_built():
    attrs = " ".join(f'a{i}=""' for i in range(900_000))
    wb = (f'{DECL}<workbook xmlns="{NS}" xmlns:r="{RNS}"><sheets><sheet name="survey" sheetId="1" r:id="rId1"/>'
          f"</sheets><x {attrs}/></workbook>")
    data = _good_with(workbook=wb)
    got, peak = _peak(lambda: read_xlsform(data))
    assert isinstance(got, XlsxError) and "larger than a spreadsheet writes" in str(got), got
    assert peak < 24 * MB, f"{peak / MB:.0f} MB held"        # built, the one element's attributes were some 320 MB


def test_attributes_count_toward_the_cap():
    many = "".join(f'<a b="{i}" c="{i}" d="{i}"/>' for i in range(6_000))      # 6,000 elements, 24,000 with attributes
    wb = (f'{DECL}<workbook xmlns="{NS}" xmlns:r="{RNS}"><sheets><sheet name="survey" sheetId="1" r:id="rId1"/>'
          f"</sheets><x>{many}</x></workbook>")
    with pytest.raises(XlsxError, match="far more than an XLSForm"):
        read_xlsform(_good_with(workbook=wb))


def test_a_part_nested_deeper_than_a_spreadsheet_is_refused():
    deep = "<a>" * 150 + "</a>" * 150
    with pytest.raises(XlsxError, match="nested deeper"):
        read_xlsform(_good_with(sheet=_sheet(HEAD_ROW, after=deep)))
    very = DECL + "<a>" * 1_400_000 + "</a>" * 1_400_000
    got, peak = _peak(lambda: read_xlsform(_good_with(workbook=very)))
    assert isinstance(got, XlsxError) and "nested deeper" in str(got), got
    assert peak < 28 * MB, f"{peak / MB:.0f} MB held"


def test_one_cell_in_a_great_many_pieces_is_refused():
    runs = "<r><t/></r>" * 15_000
    row = f'<row r="2"><c r="A2" t="inlineStr"><is>{runs}</is></c></row>'
    with pytest.raises(XlsxError, match="more pieces than Talus reads"):
        read_xlsform(_good_with(sheet=_sheet(HEAD_ROW + row)))
    with pytest.raises(XlsxError, match="more pieces than Talus reads"):
        read_xlsform(_good_with(strings=f'{DECL}<sst xmlns="{NS}"><si>{runs}</si></sst>'))


def _largest_form(shared: bool) -> tuple[bytes, list, list]:
    """A form at the reader's row limits: 2,000 survey rows of 13 columns and 20,000 choices of 4."""
    wrap = (lambda t: Shared(t) if t else "") if shared else (lambda t: t)
    survey = [SURVEY_HEAD] + [r("text", f"q{i}", f"Question {i}", relevant="${q0} = 'x'", hint="a hint")
                              for i in range(1999)]
    choices = [["list_name", "name", "label", "district"]] + [["l", f"c{i}", f"Choice {i}", f"d{i % 50}"]
                                                             for i in range(19999)]
    data = make_xlsx({"survey": [[wrap(c) for c in row] for row in survey],
                      "choices": [[wrap(c) for c in row] for row in choices],
                      "settings": [["form_title"], ["Big form"]]})
    return data, survey, choices


def _trimmed(row: list) -> list[str]:
    row = [str(c) for c in row]
    while row and row[-1] == "":
        row.pop()
    return row


@pytest.mark.parametrize("shared", [False, True])
def test_the_largest_form_the_row_limits_allow_reads_whole(shared):
    data, survey, choices = _largest_form(shared)
    got = read_xlsform(data)
    assert [row for _n, row in got["survey"]] == [_trimmed(row) for row in survey]
    assert [row for _n, row in got["choices"]] == [_trimmed(row) for row in choices]
    assert [n for n, _row in got["choices"]] == list(range(1, 20001))
    assert got["settings"] == [(1, ["form_title"]), (2, ["Big form"])]


def test_the_largest_form_is_read_without_holding_a_sheet_at_once():
    data, _survey, _choices = _largest_form(False)
    got, peak = _peak(lambda: read_xlsform(data))
    assert len(got["choices"]) == 20000
    # the rows themselves and one sheet's bytes; a whole sheet built as a tree was some 85 MB on top
    assert peak < 24 * MB, f"{peak / MB:.0f} MB held"


def test_a_sheet_as_a_spreadsheet_program_writes_it_reads():
    """Views, column widths, styled empty cells, validations, extensions, shared text in formatted runs with
    phonetic text beside it: everything a real workbook has around its cells."""
    strings = (f'{DECL}<sst xmlns="{NS}" count="6" uniqueCount="6">'
               "<si><t>type</t></si><si><t>name</t></si><si><t>label</t></si>"
               '<si><t xml:space="preserve">text </t></si>'
               '<si><r><rPr><b/><sz val="11"/><color rgb="FF0000FF"/><rFont val="Sans"/><family val="2"/></rPr>'
               '<t>site</t></r><r><t xml:space="preserve">_name</t></r><rPh sb="0" eb="1"><t>ignored</t></rPh>'
               '<phoneticPr fontId="1"/></si>'
               "<si><t>Site &amp; name</t></si></sst>")
    sheet = (f'{DECL}<worksheet xmlns="{NS}" xmlns:r="{RNS}" '
             'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" mc:Ignorable="x14ac" '
             'xmlns:x14ac="http://example.org/spreadsheet/extension">'
             '<dimension ref="A1:D3"/><sheetViews><sheetView tabSelected="1" workbookViewId="0">'
             '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
             '<selection pane="bottomLeft" activeCell="A2" sqref="A2"/></sheetView></sheetViews>'
             '<sheetFormatPr defaultRowHeight="15" x14ac:dyDescent="0.25"/>'
             '<cols><col min="1" max="1" width="18" customWidth="1"/><col min="2" max="3" width="30" style="2"/></cols>'
             "<sheetData>"
             '<row r="1" spans="1:4" s="1" customFormat="1" x14ac:dyDescent="0.25">'
             '<c r="A1" s="1" t="s"><v>0</v></c><c r="B1" s="1" t="s"><v>1</v></c><c r="C1" s="1" t="s"><v>2</v></c>'
             '<c r="D1" s="1"/></row>'
             '<row r="2" spans="1:4" x14ac:dyDescent="0.25">'
             '<c r="A2" t="s"><v>3</v></c><c r="B2" t="s"><v>4</v></c><c r="C2" t="s"><v>5</v></c><c r="D2" s="3"/>'
             "</row>"
             '<row r="3" spans="1:4" x14ac:dyDescent="0.25"><c r="A3" s="3"/><c r="B3" s="3"/></row>'
             '<row r="5" spans="1:4" x14ac:dyDescent="0.25"><c r="A5" t="str"><f>A2</f><v>text</v></c>'
             '<c r="B5"><v>42</v></c><c r="C5" t="b"><v>1</v></c><c r="D5" t="e"><v>#N/A</v></c></row>'
             "</sheetData>"
             '<dataValidations count="1"><dataValidation type="list" allowBlank="1" sqref="A2:A500">'
             "<formula1>types</formula1></dataValidation></dataValidations>"
             '<pageMargins left="0.7" right="0.7" top="0.75" bottom="0.75" header="0.3" footer="0.3"/>'
             '<extLst><ext uri="{x}"><x14ac:list><x14ac:item a="1"/></x14ac:list></ext></extLst>'
             "</worksheet>")
    got = read_xlsform(_good_with(strings=strings, sheet=sheet))["survey"]
    assert got == [(1, ["type", "name", "label"]), (2, ["text", "site_name", "Site & name"]),
                   (5, ["text", "42", "true"])]


def test_only_rows_and_cells_where_a_sheet_keeps_them_are_read():
    """A row counts only as a child of the sheet's first sheetData, a cell only as a child of a row."""
    sheet = (f'{DECL}<worksheet xmlns="{NS}">'
             f'<other><row r="9">{_cell("A9", "not a row of the sheet")}</row></other>'
             f"<sheetData>{HEAD_ROW}"
             f'<group><row r="2">{_cell("A2", "nested row")}</row></group>'
             f'<row r="3"><wrap>{_cell("A3", "nested cell")}</wrap>{_cell("B3", "kept")}</row>'
             f"<row>{_cell('A4', 'next number')}</row>"
             f'<row r="x">{_cell("", "no reference")}<c t="inlineStr"><is><t>beside it</t></is></c></row>'
             "</sheetData>"
             f'<sheetData><row r="7">{_cell("A7", "second sheetData")}</row></sheetData>'
             "</worksheet>")
    assert read_xlsform(_good_with(sheet=sheet))["survey"] == [
        (1, ["type", "name"]), (3, ["", "kept"]), (4, ["next number"]), (5, ["no reference", "beside it"])]


def test_row_column_and_cell_limits_still_have_their_own_sentences():
    wide = "".join(f"<c><v>{i}</v></c>" for i in range(201))
    with pytest.raises(XlsxError, match="more than 200 columns"):
        read_xlsform(_good_with(sheet=_sheet(HEAD_ROW + f'<row r="2">{wide}</row>')))
    with pytest.raises(XlsxError, match="row 2 of the survey sheet holds more than 10000 characters"):
        read_xlsform(_good_with(sheet=_sheet(HEAD_ROW + f'<row r="2">{_cell("A2", "x" * 10_001)}</row>')))
    rows = "".join(f'<row r="{i}"><c><v>1</v></c></row>' for i in range(2, 2003))
    with pytest.raises(XlsxError, match="more than 2000 rows"):
        read_xlsform(_good_with(sheet=_sheet(HEAD_ROW + rows)))
    with pytest.raises(XlsxError, match="not well-formed"):
        read_xlsform(_good_with(sheet=_sheet(HEAD_ROW) + "<trailing/>"))
    with pytest.raises(XlsxError, match="not well-formed"):
        read_xlsform(_good_with(sheet=""))


# --- names and namespaces: what the parser keeps, and what it writes in front of every name --------------------------

LONG = "A" * 50_000                # in one tag, under the cap on a tag's length


PREFIXED = '<a p:b="1"/>'          # an element with an attribute in a namespace
DECLARING = '<a xmlns:p="urn:p"/>'  # an element that declares a namespace and uses nothing of it
SHARED_CELL = '<c t="s"><v>0</v></c>'


def _names(n: int) -> list[str]:
    return [f"n{i:x}" for i in range(n)]


@pytest.mark.parametrize("part, xml", [
    ("sheet", f'{DECL}<worksheet xmlns="{LONG}">{"<abcd/>" * 20_000}<sheetData/></worksheet>'),
    ("sheet", f'{DECL}<worksheet xmlns="{LONG}">{"".join(f"<{n}/>" for n in _names(300))}<sheetData/></worksheet>'),
    ("sheet", f'{DECL}<worksheet xmlns="{NS}" xmlns:p="{LONG}"><x>{PREFIXED * 20_000}</x>'
              "<sheetData/></worksheet>"),
    ("sheet", _sheet(f'<row r="1" xmlns="{"B" * 300}">{_cell("A1", "type")}</row>')),
    ("sheet", _sheet(HEAD_ROW, after=f'<x xmlns:{"p" * 300}="urn:x"/>')),
    ("strings", f'{DECL}<sst xmlns="{LONG}">{"".join(f"<{n}/>" for n in _names(300))}</sst>'),
    ("workbook", f'{DECL}<workbook xmlns="{LONG}" xmlns:r="{RNS}"><sheets><sheet name="survey" sheetId="1" '
                 f'r:id="rId1"/></sheets>{"".join(f"<{n}/>" for n in _names(300))}</workbook>'),
    ("rels", f'{DECL}<Relationships xmlns="{LONG}"><Relationship Id="rId1" Type="{SHEET_TYPE}" '
             f'Target="worksheets/sheet1.xml"/>{"<a/>" * 300}</Relationships>'),
], ids=["sheet-same-name", "sheet-many-names", "sheet-prefixed-attributes", "sheet-declared-on-a-row",
        "sheet-long-prefix", "strings", "workbook", "relationships"])
def test_a_namespace_with_a_longer_name_than_a_spreadsheets_is_refused(part, xml):
    """The parser writes a namespace's whole name in front of every element and attribute name under it, so fifty
    kilobytes of namespace are fifty kilobytes for every element; with half a megabyte of it, a few kilobytes of file
    took a gigabyte, or a minute."""
    data = _good_with(**{part: xml})
    assert len(data) < 20_000
    got, peak = _peak(lambda: read_xlsform(data))
    assert isinstance(got, XlsxError) and "gives a namespace a longer name" in str(got), got
    assert peak < 16 * MB, f"{peak / MB:.0f} MB held"


def test_a_long_namespace_is_refused_before_the_parser_has_worked_through_what_follows_it():
    """The parser hashes a namespace's whole name for every attribute under it, and a refusal only takes effect
    after what the parser has in hand. Handed a little at a time, that is a couple of hundred elements, and the tag
    that declares the namespace cannot be longer than a tag may be: hundredths of a second of work, where a namespace
    of half a megabyte and what followed it took two seconds to refuse."""
    sheet = (f'{DECL}<worksheet xmlns="{NS}" xmlns:p="{LONG}"><x>{PREFIXED * 30_000}</x>'
             f"<sheetData>{HEAD_ROW}</sheetData></worksheet>")
    started = time.process_time()
    with pytest.raises(XlsxError, match="gives a namespace a longer name"):
        read_xlsform(_good_with(sheet=sheet))
    assert time.process_time() - started < 1.5     # hundredths of a second on a fast machine; room for a slow one
    longer = sheet.replace(LONG, "A" * 500_000)                 # the declaring tag is itself past the cap on a tag
    started = time.process_time()
    with pytest.raises(XlsxError, match="larger than a spreadsheet writes"):
        read_xlsform(_good_with(sheet=longer))
    assert time.process_time() - started < 1.5     # hundredths of a second on a fast machine; room for a slow one


def test_one_tag_longer_than_a_spreadsheet_writes_is_refused_and_text_of_any_length_is_not_held():
    """A tag is held, and read again from its start with every piece that arrives, until it ends; text is handed
    over as it comes, and outside a cell it is let go."""
    def tag(n: int) -> str:
        return f'<x a="{"y" * n}"/>'
    assert read_xlsform(_good_with(sheet=_sheet(HEAD_ROW, after=tag(60_000))))["survey"] == [(1, ["type", "name"])]
    for long in (tag(70_000), f'<!--{"c" * 70_000}-->', f'<x{" " * 70_000}/>'):
        with pytest.raises(XlsxError, match="larger than a spreadsheet writes"):
            read_xlsform(_good_with(sheet=_sheet(HEAD_ROW, after=long)))
    text = _good_with(sheet=_sheet(HEAD_ROW, after=f'<x>{"t" * 9_000_000}</x><y><![CDATA[{"d" * 500_000}]]></y>'))
    got, peak = _peak(lambda: read_xlsform(text))
    assert got["survey"] == [(1, ["type", "name"])]
    assert peak < 16 * MB, f"{peak / MB:.0f} MB held"
    # as many long tags as a part's bytes hold: each is read again with every piece of it, and no more often
    many = _good_with(sheet=_sheet(HEAD_ROW, after=tag(60_000) * 160))
    started = time.process_time()
    assert read_xlsform(many)["survey"] == [(1, ["type", "name"])]
    assert time.process_time() - started < 5.0     # some 0.3 s on a fast machine; room for a slow one


def test_a_namespace_as_long_as_the_cap_reads():
    uri = "urn:" + "u" * 252                                                    # 256 characters
    sheet = f'{DECL}<worksheet xmlns="{uri}" xmlns:p="{uri}p"><sheetData>{HEAD_ROW}</sheetData></worksheet>'
    assert read_xlsform(_good_with(sheet=sheet.replace(f'xmlns:p="{uri}p"', "")))["survey"] == [(1, ["type", "name"])]
    with pytest.raises(XlsxError, match="gives a namespace a longer name"):
        read_xlsform(_good_with(sheet=sheet))


def test_namespace_declarations_count_toward_the_cap_on_a_part():
    """A declaration is something the parser keeps, like an attribute; it is counted like one."""
    wb = (f'{DECL}<workbook xmlns="{NS}" xmlns:r="{RNS}"><sheets><sheet name="survey" sheetId="1" r:id="rId1"/>'
          f"</sheets>{DECLARING * 12_000}</workbook>")
    with pytest.raises(XlsxError, match="far more than an XLSForm"):
        read_xlsform(_good_with(workbook=wb))


def test_more_namespace_prefixes_than_a_spreadsheet_declares_are_refused():
    def sheet(n: int) -> str:
        decls = " ".join(f'xmlns:p{i}="urn:p{i}"' for i in range(n))
        return f'{DECL}<worksheet xmlns="{NS}" {decls}><sheetData>{HEAD_ROW}</sheetData></worksheet>'
    assert read_xlsform(_good_with(sheet=sheet(99)))["survey"] == [(1, ["type", "name"])]     # and the default: 100
    with pytest.raises(XlsxError, match="more different names"):
        read_xlsform(_good_with(sheet=sheet(100)))
    # spread over many tags, each short, and each declaration of use to nothing
    many = "".join(f'<a xmlns:q{i}="urn:q"/>' for i in range(50_000))
    got, peak = _peak(lambda: read_xlsform(_good_with(sheet=_sheet(HEAD_ROW, after=f"<x>{many}</x>"))))
    assert isinstance(got, XlsxError) and "more different names" in str(got), got
    assert peak < 12 * MB, f"{peak / MB:.0f} MB held"


@pytest.mark.parametrize("part, xml", [
    ("sheet", _sheet(HEAD_ROW, after="<x>" + "".join(f"<{n}/>" for n in _names(200_000)) + "</x>")),
    ("sheet", _sheet(HEAD_ROW, after="<x>" + "".join(f'<a {n}="1"/>' for n in _names(200_000)) + "</x>")),
    ("sheet", _sheet(HEAD_ROW, after="".join(
        "<a " + " ".join(f'{n}{k:x}=""' for n in _names(1_000)) + "/>" for k in range(40)))),
    ("sheet", _sheet(HEAD_ROW + '<row r="2"><c r="A2" t="inlineStr"><is>'
                     + "".join(f"<{n}/>" for n in _names(3_000)) + "</is></c></row>")),
    ("strings", f'{DECL}<sst xmlns="{NS}">' + "".join(f"<{n}/>" for n in _names(200_000)) + "</sst>"),
    ("workbook", f'{DECL}<workbook xmlns="{NS}" xmlns:r="{RNS}"><sheets><sheet name="survey" sheetId="1" '
                 f'r:id="rId1"/></sheets>' + "".join(f"<{n}/>" for n in _names(3_000)) + "</workbook>"),
], ids=["sheet-elements", "sheet-attributes", "sheet-a-thousand-attributes-a-tag", "sheet-inside-a-cell", "strings",
        "workbook"])
def test_more_different_names_than_a_spreadsheet_uses_are_refused(part, xml):
    """The parser keeps every different name it meets until the part is read: ten megabytes of names that never
    repeat took 440 MB."""
    data = _good_with(**{part: xml})
    got, peak = _peak(lambda: read_xlsform(data))
    assert isinstance(got, XlsxError) and "more different names" in str(got), got
    assert peak < 12 * MB, f"{peak / MB:.0f} MB held"


def test_as_many_names_as_a_real_part_could_use_read():
    extra = "".join(f'<{n} {n}a="1"/>' for n in _names(900))                # 1,800 names beside the sheet's own
    assert read_xlsform(_good_with(sheet=_sheet(HEAD_ROW, after=f"<x>{extra}</x>")))["survey"] == [
        (1, ["type", "name"])]


def test_a_name_longer_than_a_spreadsheets_is_refused():
    for xml in (f'<{"e" * 600}/>', f'<a {"b" * 600}="1"/>'):
        with pytest.raises(XlsxError, match="a longer name than any a spreadsheet uses"):
            read_xlsform(_good_with(sheet=_sheet(HEAD_ROW, after=xml)))
    assert read_xlsform(_good_with(sheet=_sheet(HEAD_ROW, after=f'<{"e" * 200} {"b" * 200}="1"/>')))["survey"]


# --- one long text that many cells point at ----------------------------------------------------------------------

def _pointing(rows: int, columns: int, text: str, sheet: str = "choices") -> bytes:
    """A form whose `sheet` has `rows` rows of `columns` cells, every one of them the same shared string."""
    strings = (f'{DECL}<sst xmlns="{NS}"><si><t xml:space="preserve">{text}</t></si><si><t>l</t></si>'
               "<si><t>list_name</t></si><si><t>name</t></si></sst>")
    head = ('<row r="1"><c r="A1" t="s"><v>2</v></c><c r="B1" t="s"><v>3</v></c>'
            + "".join(f'<c t="inlineStr"><is><t>x{i}</t></is></c>' for i in range(columns)) + "</row>")
    body = "".join(f'<row r="{r}"><c t="s"><v>1</v></c><c><v>{r}</v></c>{SHARED_CELL * columns}</row>'
                   for r in range(2, rows + 2))
    sheets = {"survey": [["type", "name", "label"], ["select_one l", "q", "Q"]],
              "choices": [["list_name", "name"]], "settings": [["form_title"], ["T"]]}
    which = {"survey": 1, "choices": 2, "settings": 3}[sheet]
    return make_xlsx(sheets, parts={"xl/sharedStrings.xml": strings,
                                    f"xl/worksheets/sheet{which}.xml": _sheet(head + body)})


def test_a_text_many_cells_point_at_is_held_once():
    """Everything that uses a cell trims it. Trimmed cell by cell, a text with a space before it was copied for every
    cell that pointed at it: 77 KB of file took 2.6 GB. Here 600 cells point at one text of ten thousand
    characters, four bytes each."""
    text = " " + "y" * 9_990 + "\U0001F600 "
    data = _pointing(30, 20, text)
    assert len(data) < 20_000

    def read_and_convert():
        sheets = read_xlsform(data)
        return sheets, convert(sheets)

    (sheets, plan), peak = _peak(read_and_convert)
    cells = [c for _n, row in sheets["choices"][1:] for c in row[2:]]
    assert len(cells) == 600 and cells[0] == text.strip() and all(c is cells[0] for c in cells)
    assert len(plan.lists["l"]) == 30
    assert peak < 6 * MB, f"{peak / MB:.0f} MB held"            # copied for each cell, 24 MB


@pytest.mark.parametrize("sheet, rows", [("choices", 2_000), ("survey", 1_000), ("settings", 49)])
def test_the_text_of_one_sheets_cells_has_a_cap_in_all(sheet, rows):
    columns = 22 if sheet != "settings" else 198
    data = _pointing(rows, columns, " " + "y" * 9_998, sheet)
    assert len(data) < 40_000
    got, peak = _peak(lambda: read_xlsform(data))
    assert isinstance(got, XlsxError) and f"The {sheet} sheet holds more text than an XLSForm does" in str(got), got
    assert peak < 12 * MB, f"{peak / MB:.0f} MB held"
    assert rows * columns * 9_999 > R.MAX_SHEET_CHARS[sheet]


def test_the_text_of_all_the_sheets_has_a_cap_in_bytes_as_held():
    """Text is held at one, two or four bytes a character, whatever it took in the file: plain letters with one
    emoji in each cell are held at four times their bytes. 32 KB of file took 160 MB."""
    def form(mark: str) -> bytes:
        rows = "".join(f'<row r="{r}">{_cell(f"A{r}", "z" * 9_900 + mark + str(r))}</row>' for r in range(2, 902))
        return _good_with(sheet=_sheet(HEAD_ROW + rows))

    plain = read_xlsform(form("-"))["survey"]                   # 9 million characters, 9 MB held: read
    assert len(plain) == 901
    data = form("\U0001F600")                                   # the same with an emoji in each: 36 MB held
    assert len(data) < 40_000
    got, peak = _peak(lambda: read_xlsform(data))
    assert isinstance(got, XlsxError) and "more text than Talus reads in one form" in str(got), got
    assert peak < (R.MAX_TEXT_BYTES + 16 * MB), f"{peak / MB:.0f} MB held"
    assert [R._held_bytes(c * 1000) for c in ("a", "\u00e9", "\u2019", "\U0001F600")] == [1000, 1000, 1998, 4000]


def test_a_survey_at_its_row_limit_with_long_text_in_five_languages_reads():
    """What the cap on a sheet's text must leave room for: 2,000 questions, each with a label and a hint in five
    languages and two expressions, some 3,000 characters a row and none of it repeated."""
    head = ["type", "name", *[f"label::L{i}" for i in range(5)], *[f"hint::L{i}" for i in range(5)], "relevant",
            "constraint"]
    rows = [head] + [[Shared("text"), Shared(f"question_{r}"),
                      *[Shared(f"Label {r} in language {i} " + "w" * 340) for i in range(5)],
                      *[Shared(f"Hint {r} in language {i} " + "h" * 130) for i in range(5)],
                      Shared(f"${{question_{r - 1}}} = 'answer {r}' or " * 9 + "1 = 1"),
                      Shared(f"string-length(.) <= {r} and regex(., '^[a-z]{{1,{r}}}$')" + " " * 40 + "x")]
                     for r in range(1, 2000)]
    got = read_xlsform(make_xlsx({"survey": rows}))
    chars = sum(len(c) for _n, row in got["survey"] for c in row)
    assert len(got["survey"]) == 2000 and 5_800_000 < chars < 10_000_000


def test_trimming_in_the_reader_changes_nothing_the_converter_makes():
    """A cell comes out of the reader trimmed, a cell of nothing but space as an empty text in a row that still
    counts, so every row and every column is where it was."""
    pad = lambda v: f"  {v}\t" if v else v                                     # noqa: E731
    survey = [SURVEY_HEAD, r("geopoint", "loc"), r("select_one l", "q", "Which?", default="b", relevant="${t} = 'x'"),
              r("text", "t", "Why", constraint="string-length(.) <= 9")]
    choices = [["list_name", "name", "label"], ["l", "a", "A"], ["l", "b", "B"]]
    settings = [["form_title", "instance_name"], ["Title", "${t}"]]

    def padded(rows, wrap):
        return [[wrap(pad(c)) if isinstance(c, str) else c for c in row] for row in rows]

    plain = convert(read_xlsform(make_xlsx({"survey": survey, "choices": choices, "settings": settings})))
    for wrap in (str, Shared):
        data = make_xlsx({"survey": padded(survey, wrap), "choices": padded(choices, wrap),
                          "settings": padded(settings, wrap)})
        sheets = read_xlsform(data)
        assert sheets["choices"][2] == (3, ["l", "b", "B"])
        got = convert(sheets)
        assert got.report() == plain.report() and got.lists == plain.lists
        assert [(f.key, f.label, f.default_value, f.rules, f.constraints) for f in got.layer.fields] == [
            (f.key, f.label, f.default_value, f.rules, f.constraints) for f in plain.layer.fields]
    # a first row of nothing but space is still the sheet's first row, so the sheet still has no header
    blank_first = _sheet(f'<row r="1">{_cell("A1", " ")}</row><row r="2">{_cell("A2", "type")}{_cell("B2", "name")}'
                         f'</row><row r="3"><c r="C3" t="inlineStr"><is><t>   </t></is></c></row>')
    sheets = read_xlsform(_good_with(sheet=blank_first))
    assert sheets["survey"] == [(1, [""]), (2, ["type", "name"]), (3, ["", "", ""])]
    with pytest.raises(ValueError, match="type column and a name column"):
        convert(sheets)
    # and the cap on one cell is still on the cell as it is written
    with pytest.raises(XlsxError, match="holds more than 10000 characters"):
        read_xlsform(_good_with(sheet=_sheet(HEAD_ROW + f'<row r="2">{_cell("A2", " " * 9_000 + "x" * 1_001)}</row>')))


def test_a_row_reported_by_its_type_keeps_no_more_of_it_than_the_report_shows():
    """A row with no name is named in the report by its type; the report shows 63 characters of a name."""
    types = ["z" * 9_900 + "\U0001F600" + f"{i:05d}" for i in range(300)]
    sheets = {"survey": [(1, ["type", "name"]), *[(i + 2, [t]) for i, t in enumerate(types)]]}
    plan, peak = _peak(lambda: convert(sheets))
    assert len(plan.entries) == 300 and max(len(e.name) for e in plan.entries) == 63
    assert peak < 4 * MB, f"{peak / MB:.0f} MB held"            # a copy of every type kept, 12 MB


def test_questions_that_use_one_list_hold_its_name_once():
    lname = "l" * 9_990 + "\U0001F600"
    kind = f"select_one {lname}"
    survey = [(1, ["type", "name"]), (2, ["geopoint", "loc"])]
    for rep in range(3):
        survey.append((len(survey) + 1, ["begin repeat", f"r{rep}"]))
        survey += [(len(survey) + 1 + i, [kind, f"q{rep}_{i}"]) for i in range(100)]
        survey.append((len(survey) + 1, ["end repeat", ""]))
    sheets = {"survey": survey, "choices": [(1, ["list_name", "name", "label"]), (2, [lname, "a", "A"])]}
    plan, peak = _peak(lambda: convert(sheets))
    fields = [f for t in plan.tables for f in t.fields if not f.system]
    assert len(fields) == 300 and all(f.data_type == "coded" and f.list_name is lname for f in fields)
    assert list(plan.lists) == [lname]
    assert max(len(e.became) for e in plan.entries) < 200 and len(json.dumps(plan.report())) < 200_000
    assert peak < 4 * MB, f"{peak / MB:.0f} MB held"            # the name twice for every question, 24 MB


EMOJI_RUN = "<r><t>" + "z" * 990 + "\U0001F600</t></r>"            # a run of text held at four bytes a character
EMOJI_ATTRIBUTE = "<a b='" + "z" * 990 + "\U0001F600'/>"
LONG_ATTRIBUTE = "<t a='" + "y" * 30_000 + "'>x</t>"                 # a tag of 30,000 characters: under a tag's cap


@pytest.mark.parametrize("part, xml, words", [
    ("strings", f'{DECL}<sst xmlns="{NS}"><si><t>{"y" * 150_000}</t></si></sst>',
     "more text than a spreadsheet's cell"),
    ("strings", f'{DECL}<sst xmlns="{NS}"><si>{("<r><t>" + "y" * 1_000 + "</t></r>") * 150}</si></sst>',
     "more text than a spreadsheet's cell"),
    ("strings", f'{DECL}<sst xmlns="{NS}"><si>{LONG_ATTRIBUTE * 5}</si></sst>', "more text than a spreadsheet's cell"),
    ("strings", f'{DECL}<sst xmlns="{NS}"><si>{EMOJI_RUN * 10_000}</si></sst>', "more text than a spreadsheet's cell"),
    ("sheet", _sheet(HEAD_ROW + f'<row r="2">{_cell("A2", "y" * 150_000)}</row>'),
     "more text than a spreadsheet's cell"),
    ("sheet", _sheet(HEAD_ROW + f'<row r="2"><c r="A2" t="inlineStr"><is>{LONG_ATTRIBUTE * 5}</is></c></row>'),
     "more text than a spreadsheet's cell"),
    ("workbook", f'{DECL}<workbook xmlns="{NS}" xmlns:r="{RNS}"><sheets><sheet name="survey" sheetId="1" r:id="rId1"/>'
                 f'</sheets>{("<a>" + "y" * 1_000 + "</a>") * 1_200}</workbook>', "far more than an XLSForm"),
    ("rels", f'{DECL}<Relationships xmlns="{PNS}"><Relationship Id="rId1" Type="{SHEET_TYPE}" '
             f'Target="worksheets/sheet1.xml"/>{EMOJI_ATTRIBUTE * 9_000}</Relationships>', "far more than an XLSForm"),
], ids=["string", "string-in-runs", "string-attribute", "string-10-MiB-in-runs", "cell", "cell-attribute", "workbook",
        "relationships"])
def test_what_is_kept_has_a_cap_on_its_characters_too(part, xml, words):
    """One shared string, one cell, or a part kept whole is capped in its elements; its text and attribute values
    are counted as well. A string of ten megabytes that no cell used took 48 MB, and one a cell used 86 MB before
    the cell was refused for its length."""
    data = _good_with(**{part: xml})
    got, peak = _peak(lambda: read_xlsform(data))
    assert isinstance(got, XlsxError) and words in str(got), got
    assert peak < 16 * MB, f"{peak / MB:.0f} MB held"


def test_a_cell_as_long_as_another_program_allows_reads_when_the_form_does_not_use_it():
    """A workbook may hold other sheets, whose longest cells are in the shared strings too."""
    strings = f'{DECL}<sst xmlns="{NS}"><si><t>{"y" * 50_000}</t></si><si><t>type</t></si></sst>'
    sheet = _sheet('<row r="1"><c r="A1" t="s"><v>1</v></c></row>')
    assert read_xlsform(_good_with(strings=strings, sheet=sheet))["survey"] == [(1, ["type"])]
    with pytest.raises(XlsxError, match="row 1 of the survey sheet holds more than 10000 characters"):
        read_xlsform(_good_with(strings=strings, sheet=_sheet('<row r="1"><c r="A1" t="s"><v>0</v></c></row>')))


# --- numbers read from the file -----------------------------------------------------------------------------------

@pytest.mark.parametrize("written, number", [
    ("7", 7), ("1048576", 1_048_576), ("0", 2), ("-5", 2), ("1.5", 2), ("1048577", 2), ("9" * 4300, 2),
    ("9" * 5000, 2), ("1" + "0" * 60_000, 2), ("seven", 2), ("", 2),
], ids=["in-range", "the-last-row", "zero", "negative", "a-fraction", "past-the-last-row", "4300-digits",
        "5000-digits", "60000-digits", "a-word", "empty"])
def test_a_row_number_is_taken_only_in_a_spreadsheets_range(written, number):
    row = f'<row r="{written}">{_cell("A", "text")}{_cell("B", "q")}</row>'
    after = f'<row>{_cell("A", "frobnicate")}{_cell("B", "odd")}</row>' if number < 1_048_576 else ""
    sheets = read_xlsform(_good_with(sheet=_sheet(HEAD_ROW + row + after)))
    assert [n for n, _row in sheets["survey"]] == [1, number] + ([number + 1] if after else [])
    report = convert(sheets).report()
    assert json.loads(json.dumps(report))["entries"][0]["row"] == number      # the report is written as JSON


def test_a_row_after_the_last_row_a_spreadsheet_has_is_refused():
    rows = f'<row r="1048576">{_cell("A", "text")}{_cell("B", "q")}</row><row>{_cell("A", "text")}</row>'
    with pytest.raises(XlsxError, match="a row after the last row a spreadsheet has"):
        read_xlsform(_good_with(sheet=_sheet(HEAD_ROW + rows)))


def test_other_numbers_in_the_file_are_used_only_in_range():
    strings = f'{DECL}<sst xmlns="{NS}"><si><t>zero</t></si><si><t>one</t></si></sst>'
    cells = "".join(f'<c t="s"><v>{v}</v></c>' for v in ("1", "2", "-1", "9" * 5000, "1" + "0" * 90_000, "1.0", "x"))
    odd_refs = (f'<c r="B{"9" * 5000}" t="s"><v>0</v></c>' f'<c r="ZZZZ1" t="s"><v>1</v></c>'
                f'<c r="GR3" t="s"><v>1</v></c>')
    sheet = _sheet(f'<row r="1">{cells}</row><row r="2">{odd_refs}</row>')
    got = read_xlsform(_good_with(strings=strings, sheet=sheet))["survey"]
    assert got[0] == (1, ["one"])                       # an index that is no string's is an empty cell
    assert got[1] == (2, ["", "zero", "one"] + [""] * 196 + ["one"])
    with pytest.raises(XlsxError, match="more than 200 columns"):
        read_xlsform(_good_with(sheet=_sheet(f'<row r="1"><c r="GS1"><v>1</v></c></row>')))


@pytest.mark.parametrize("written, length", [
    ("40", 40), ("0040", 40), ("\u0664\u0660", 40), ("100000", 100_000), ("100001", None), ("0", None), ("-4", None),
    ("4.0", None), ("\u00b2", None), ("9" * 5000, None), ("forty", None), ("", None),
], ids=["plain", "leading-zeros", "another-script's-digits", "the-most", "too-many", "zero", "negative", "a-fraction",
        "superscript-two", "5000-digits", "a-word", "empty"])
def test_a_field_length_is_taken_only_when_it_is_one(written, length):
    """The converter's one refusal is a survey sheet without its columns; a cell it cannot use is left out."""
    head = ["type", "name", "label", "bind::esri:fieldLength"]
    plan = convert({"survey": [(1, head), (2, ["text", "a", "A", written])]})
    assert plan.layer.by_key()["a"].constraints == ({"maxLength": length} if length else None)
    json.dumps(plan.report())


# --- every file that cannot be read ends in a sentence ------------------------------------------------------------

def _offset_of(data: bytes, name: str) -> int:
    """Where the packed bytes of one part start in the file."""
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        info = zf.getinfo(name)
    extra = int.from_bytes(data[info.header_offset + 28:info.header_offset + 30], "little")
    return info.header_offset + 30 + len(info.filename.encode()) + extra


@pytest.mark.parametrize("name", ["xl/workbook.xml", "xl/_rels/workbook.xml.rels", "xl/worksheets/sheet1.xml",
                                  "xl/sharedStrings.xml"])
def test_a_part_whose_packed_bytes_are_damaged_is_refused_with_a_sentence(name):
    good = make_xlsx({"survey": [["type", "name"], ["text", Shared("a")]]})
    off = _offset_of(good, name)
    bad = bytearray(good)
    for i in range(off + 2, off + 12):
        bad[i] ^= 0xFF
    with pytest.raises(XlsxError, match="damaged"):
        read_xlsform(bytes(bad))


def test_a_zip_of_a_later_kind_is_refused_with_a_sentence():
    at = GOOD.index(b"PK\x01\x02")                    # the first entry of the zip's listing
    bad = bytearray(GOOD)
    bad[at + 6:at + 8] = (990).to_bytes(2, "little")   # the zip version needed to unpack it
    with pytest.raises(XlsxError, match="packed in a way Talus does not read"):
        read_xlsform(bytes(bad))


def test_a_part_name_that_is_not_text_is_refused_with_a_sentence():
    with zipfile.ZipFile(io.BytesIO(GOOD)) as zf:
        header = zf.getinfo("xl/workbook.xml").header_offset       # the part's own header, before its bytes
    bad = bytearray(GOOD)
    flags = int.from_bytes(GOOD[header + 6:header + 8], "little") | 0x800     # "my name is written in UTF-8" ...
    bad[header + 6:header + 8] = flags.to_bytes(2, "little")
    bad[header + 30:header + 32] = b"\xff\xfe"                              # ... and it is not
    with pytest.raises(XlsxError, match="damaged"):
        read_xlsform(bytes(bad))


@pytest.mark.parametrize("method", [zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA])
def test_a_part_packed_another_way_than_a_spreadsheet_packs_is_refused(method):
    with pytest.raises(XlsxError, match="compression Talus does not read"):
        read_xlsform(_zip(_parts(GOOD), method))


def test_a_stored_part_reads():
    assert read_xlsform(_zip(_parts(GOOD), zipfile.ZIP_STORED))["survey"][2] == (3, ["text", "a", "a"])


def test_a_part_that_names_another_encoding_far_into_its_first_line_is_refused():
    """The line that names the encoding is read to its end, however much space is put before the name."""
    pad = " " * 300
    body = f'<worksheet xmlns="{NS}"><sheetData/></worksheet>'
    for encoding in ("utf-7", "iso-8859-1", "no-such-encoding"):
        part = f'<?xml version="1.0"{pad}encoding="{encoding}"?>{body}'.encode("ascii")
        with pytest.raises(XlsxError, match="not written in UTF-8"):
            read_xlsform(_good_with(sheet=part))
    padded_utf8 = f'<?xml version="1.0"{pad}encoding="utf-8"?>{_sheet(HEAD_ROW)[len(DECL):]}'
    assert read_xlsform(_good_with(sheet=padded_utf8))["survey"] == [(1, ["type", "name"])]


@pytest.mark.parametrize("seed, method", [(7, zipfile.ZIP_DEFLATED), (11, zipfile.ZIP_DEFLATED),
                                          (13, zipfile.ZIP_STORED), (17, zipfile.ZIP_BZIP2)],
                         ids=["deflated-7", "deflated-11", "stored-13", "bzip2-17"])
def test_a_file_with_bytes_changed_at_random_is_read_or_refused_with_a_sentence(seed, method):
    good = _zip(_parts(make_xlsx({"survey": [SURVEY_HEAD, r("geopoint", "loc"), r("text", Shared("a"))],
                                  "choices": [["list_name", "name", "label"], ["l", "x", "X"]]})), method)
    rng = random.Random(seed)
    other: dict[str, int] = {}
    for _ in range(3000):
        b = bytearray(good)
        for _ in range(rng.randint(1, 6)):
            b[rng.randrange(len(b))] = rng.randrange(256)
        try:
            convert(read_xlsform(bytes(b)), None)
        except XlsxError as exc:
            assert str(exc).endswith(".") and len(str(exc)) < 200
        except ValueError as exc:                      # the converter's one refusal: no type or name column
            assert "type column" in str(exc)
        except Exception as exc:                       # noqa: BLE001 — the point is that there is none
            other[type(exc).__name__] = other.get(type(exc).__name__, 0) + 1
    assert other == {}


def test_a_part_with_its_xml_changed_at_random_is_read_or_refused_with_a_sentence():
    """The same, with the damage inside the parts and the zip around them sound, so it is the XML reader that meets
    it."""
    good = _parts(make_xlsx({"survey": [SURVEY_HEAD, r("geopoint", "loc"), r("text", Shared("a"))],
                             "choices": [["list_name", "name", "label"], ["l", "x", Shared("X")]]}))
    xml_parts = [n for n in good if n.endswith((".xml", ".rels")) and not n.startswith("[")]
    scraps = [b"<", b">", b"/", b'"', b"&", b"<!--", b"-->", b"<![CDATA[", b"]]>", b"<?x?>", b"</row>", b"<row>",
              b"<c>", b"</c>", b"<v>", b"<sheetData>", b"</sheetData>", b"\xef\xbb\xbf", b"\x00", b"\xff",
              b"<!DOCTYPE", b"&#x41;", b"&#0;", b' r="A1"', b' t="s"', b"<si>", b'encoding="utf-16"']
    rng = random.Random(23)
    read = refused = 0
    for _ in range(3000):
        files = dict(good)
        name = rng.choice(xml_parts)
        b = bytearray(files[name])
        for _ in range(rng.randint(1, 4)):
            at, kind = rng.randrange(len(b) + 1), rng.randrange(4)
            if kind == 0:
                b[at:at] = rng.choice(scraps)
            elif kind == 1:
                del b[at:at + rng.randrange(1, 30)]
            elif kind == 2:
                start = rng.randrange(len(b) + 1)
                b[at:at] = b[start:start + rng.randrange(1, 80)]
            elif b:
                b[min(at, len(b) - 1)] = rng.randrange(256)
        files[name] = bytes(b)
        try:
            read_xlsform(_zip(files))
            read += 1
        except XlsxError as exc:
            assert str(exc).endswith(".") and len(str(exc)) < 200
            refused += 1
    assert read > 100 and refused > 1000          # both ways out were taken, and there was no third


# --- no expression under the length cap ends in anything but a report entry ---------------------------------------

OPERATORS = ["+", "-", "*", " div ", " mod ", "=", "!=", "<", "<=", ">", ">=", " and ", " or "]


def _chain(op: str, term: str = "1") -> str:
    """As many terms joined by one operator as fit under the cap on an expression's length."""
    n = (X.MAX_CHARS + len(op)) // (len(term) + len(op))
    text = op.join([term] * n)
    assert len(text) <= X.MAX_CHARS and n >= 250
    return text


def _shapes() -> list[str]:
    out = [_chain(op) for op in OPERATORS] + [_chain(op, "${a}") for op in ("+", "=", " or ")]
    out.append("(" * 50 + "1" + ")" * 50)                                   # as deep as brackets may go
    out.append("(" * 60 + "1" + ")" * 60)                                   # deeper
    out.append("f(" * 50 + "1" + ")" * 50)
    out.append("if(${a}=1,1," * 49 + "0" + ")" * 49)
    out.append("(" + "1+" * 300 + "(" + "1*" * 300 + "(" + "1=" * 300 + "1)))")   # long chains inside one another
    out.append("-(" * 45 + "1" + ")" * 45)
    out.append("concat(" + ",".join(["${a}"] * 390) + ")")
    out.append("1 or " * 100 + "(" + "1 and " * 100 + "(" + "1+" * 300 + "1))")
    return out


@pytest.mark.parametrize("column, code", [("calculation", None), ("relevant", None), ("required", "required_expr"),
                                          ("constraint", "constraint"), ("choice_filter", "choice_filter")])
def test_no_shape_of_expression_overruns_the_converter(column, code):
    for i, text in enumerate(_shapes()):
        assert len(text) <= X.MAX_CHARS
        plan = convert(read_xlsform(make_xlsx({
            "survey": [SURVEY_HEAD, r("integer", "a"), r("select_one l", "q", **{column: text})],
            "choices": [["list_name", "name", "label"], ["l", "x", "X"]]})))
        mine = [e for e in plan.entries if e.name == "q" and e.outcome == "not_converted"]
        assert len(mine) == 1, (i, text[:40], [e.as_dict() for e in plan.entries])
        if code:
            assert mine[0].code == code
        f = plan.layer.by_key()["q"]
        assert f.calc is None and not f.rules and f.constraints is None and not f.required and f.contingent is None


def test_a_long_chain_is_reported_as_longer_than_the_importer_reads():
    plan = convert(read_xlsform(make_xlsx({"survey": [
        SURVEY_HEAD, r("integer", "a"), r("calculate", "c", calculation=_chain("+")),
        r("text", "t", relevant=_chain("=", "${a}"))]})))
    assert {e.name: e.code for e in plan.entries if e.outcome == "not_converted"} == {"c": "too_long", "t": "too_long"}
    name = convert(read_xlsform(make_xlsx({"survey": [SURVEY_HEAD, r("text", "a")],
                                           "settings": [["instance_name"], [_chain("+", "${a}")]]})))
    assert [e.code for e in name.entries if e.sheet == "settings"] == ["instance_name"]


def test_parse_refuses_a_chain_taller_than_its_bound():
    for op in OPERATORS:
        with pytest.raises(X.ExprError, match="too long"):
            X.parse(_chain(op))
    assert X.parse(" or ".join(["${a} = 'x'"] * 140))[1] == "or"            # as many alternatives as fit are read
    tall = " + ".join(["1"] * X.MAX_HEIGHT)                                 # one term more than the bound is tall
    assert X.parse(" + ".join(["1"] * (X.MAX_HEIGHT - 1)))[0] == "bin"
    with pytest.raises(X.ExprError, match="too long"):
        X.parse(tall + " + 1")


def _left_nested(n: int, op: str = "+") -> X.Node:
    node: X.Node = ("ref", "a")
    for _ in range(n):
        node = ("bin", op, node, ("call", "f", [("ref", "b")]))
    return node


def test_the_tree_walkers_do_not_recurse():
    """Whatever bound the parser keeps, a walker handed a tall tree walks it flat."""
    tall = _left_nested(50_000)
    assert len(X.flatten(tall, "+")) == 50_001
    assert X.flatten(tall, "+")[:2] == [("ref", "a"), ("call", "f", [("ref", "b")])]
    assert X.flatten(("bin", "+", ("ref", "a"), ("bin", "+", ("ref", "b"), ("ref", "c"))), "+") == [
        ("ref", "a"), ("ref", "b"), ("ref", "c")]
    assert X.flatten(("bin", "*", ("ref", "a"), ("ref", "b")), "+") == [("bin", "*", ("ref", "a"), ("ref", "b"))]
    refs = C._refs(tall)
    assert refs[0] == "a" and len(refs) == 50_001 and set(refs) == {"a", "b"}
    assert C._refs(X.parse("concat(${a}, f(${b} + ${c}), -${d})")) == ["a", "b", "c", "d"]
    assert C._mentions(tall, "f") and not C._mentions(tall, "pulldata")
    assert C._mentions(_left_nested(50_000, "*"), "f")
    right: X.Node = ("call", "pulldata", [])
    for _ in range(50_000):
        right = ("neg", right)
    assert C._mentions(right, "pulldata") and C._refs(right) == []


# --- what the preview accepts, the database accepts ---------------------------------------------------------------

def _form(survey, choices=None, head=("list_name", "name", "label")):
    sheets = {"survey": [SURVEY_HEAD, *survey]}
    if choices is not None:
        sheets["choices"] = [list(head), *choices]
    return convert(read_xlsform(make_xlsx(sheets)))


def _code_is_storable(code: str) -> bool:
    """The database's rule for a choice's code: 1 to 100 characters, no control character (U+0000 to U+001F and
    U+007F to U+009F), no space at either end."""
    return (1 <= len(code) <= 100 and code == code.strip(" ")
            and not any(ord(c) < 0x20 or 0x7F <= ord(c) <= 0x9F for c in code))


def _storable(plan) -> None:
    """Everything the plan would write as JSON is JSON (a number that is not finite is not)."""
    for form in [plan.layer, *plan.tables]:
        json.dumps(form.form, allow_nan=False)
        for f in form.fields:
            for what in (f.default_value, f.constraints, f.calc, f.contingent, f.rules):
                json.dumps(what, allow_nan=False)
    json.dumps(plan.report(), allow_nan=False)
    for values in plan.lists.values():
        assert len({code for code, _label in values}) == len(values)
        for code, label in values:
            assert _code_is_storable(code), repr(code)
            assert 1 <= len(label) <= 200


@pytest.mark.parametrize("bad", ["c\u007f", "c\u0080d", "c\u0085d", "\u009fz", "a\tb"],
                         ids=["del", "u0080", "u0085", "u009f", "tab"])
def test_a_choice_name_holding_a_control_character_is_reported_and_left_out(bad):
    plan = _form([r("select_one l", "q", default=bad)], [["l", "ok", "Fine"], ["l", bad, "Not storable"]])
    _storable(plan)
    assert plan.lists["l"] == [("ok", "Fine")]
    assert [(e.sheet, e.row, e.code) for e in plan.entries if e.outcome == "not_converted"] == [
        ("choices", 3, "choice_bad"), ("survey", 2, "default_value")]
    assert "cannot be shown" in C.REASONS["choice_bad"][0]


def test_every_control_character_is_refused_in_a_choice_name():
    """The rule itself, on rows handed straight to the converter: both control blocks, and nothing beside them."""
    refused = [cp for cp in range(0x250) if cp not in (0x20,) and any(
        e.code == "choice_bad" for e in convert({
            "survey": [(1, ["type", "name"]), (2, ["select_one l", "q"])],
            "choices": [(1, ["list_name", "name", "label"]), (2, ["l", f"a{chr(cp)}b", "Label"])]}).entries)]
    assert refused == [*range(0x00, 0x20), *range(0x7F, 0xA0)]


def test_choice_names_the_database_takes_are_kept():
    names = ["café", "a b", "می‌خواهم", "x" * 100, "a b", "<b>"]
    plan = _form([r("select_one l", "q")], [["l", n, "Label"] for n in names] + [["l", "y" * 101, "Too long"]])
    _storable(plan)
    assert [code for code, _label in plan.lists["l"]] == names
    assert [e.code for e in plan.entries if e.sheet == "choices"] == ["choice_bad"]


@pytest.mark.parametrize("text", ["inf", "-inf", "Infinity", "nan", "NaN", "1e999", "-1e999", "9" * 400],
                         ids=["inf", "minus-inf", "Infinity", "nan", "NaN", "1e999", "minus-1e999", "400-digits"])
@pytest.mark.parametrize("kind", ["integer", "decimal", "range"])
def test_a_default_that_is_not_a_finite_number_is_reported_and_left_out(kind, text):
    plan = _form([r(kind, "n", default=text)])
    _storable(plan)
    assert plan.layer.by_key()["n"].default_value is None
    assert [e.code for e in plan.entries if e.outcome == "not_converted"] == ["default_value"]


def test_finite_defaults_are_kept():
    plan = _form([r("integer", "a", default="7"), r("decimal", "b", default="-2.5"),
                  r("decimal", "c", default="1e300")])
    _storable(plan)
    f = plan.layer.by_key()
    assert (f["a"].default_value, f["b"].default_value, f["c"].default_value) == (7, -2.5, 1e300)
    assert all(e.outcome == "converted" for e in plan.entries)


@pytest.mark.parametrize("kind", ["integer", "decimal"])
@pytest.mark.parametrize("constraint", [". <= " + "9" * 400, ". >= " + "9" * 400, ". >= 0 and . <= " + "9" * 400,
                                        "9" * 400 + " >= ."], ids=["at-most", "at-least", "range", "turned-round"])
def test_a_limit_too_large_to_be_a_number_is_reported_and_left_out(kind, constraint):
    plan = _form([r(kind, "n", constraint=constraint)])
    _storable(plan)
    assert plan.layer.by_key()["n"].constraints is None
    assert [e.code for e in plan.entries if e.outcome == "not_converted"] == ["constraint"]


def test_a_number_too_large_to_be_one_is_not_read_as_a_number():
    with pytest.raises(X.ExprError, match="number"):
        X.parse("9" * 400)
    with pytest.raises(X.ExprError, match="number"):
        X.parse("${a} * " + "9" * 400)
    assert X.parse("9" * 300) == ("num", float("9" * 300))
    plan = _form([
        r("integer", "a"),
        r("calculate", "times", calculation="${a} * " + "9" * 400),
        r("calculate", "bound", calculation="if(${a} <= " + "9" * 400 + ", 1, 2)"),
        r("calculate", "result", calculation="if(${a} <= 5, " + "9" * 400 + ", 2)"),
        r("calculate", "days", calculation="date(${a} + " + "9" * 400 + ")"),
        r("text", "t", constraint="string-length(.) < " + "9" * 400),
    ])
    _storable(plan)
    assert all(f.calc is None and f.constraints is None for f in plan.layer.fields)


BIG = [["l", f"c{i}", f"Choice {i}"] for i in range(2600)]


def test_a_list_cut_to_its_cap_is_the_list_everything_else_is_checked_against():
    plan = _form([
        r("text", "flag"),
        r("select_one l", "kept", default="c1999"),
        r("select_one l", "cut", default="c2000"),
        r("text", "shown", relevant="${kept} = 'c1500'"),
        r("text", "hidden", relevant="${kept} = 'c2500'"),
        r("text", "either", relevant="${kept} = 'c1' or ${kept} = 'c2599'"),
        r("select_one l", "mapped", calculation="if(${flag} = 'yes', 'c7', 'c8')"),
        r("select_one l", "unmapped", calculation="if(${flag} = 'yes', 'c2500', 'c8')"),
    ], BIG)
    _storable(plan)
    f = plan.layer.by_key()
    stored = {code for code, _label in plan.lists["l"]}
    assert len(plan.lists["l"]) == C.MAX_LIST_VALUES and "c1999" in stored and "c2000" not in stored
    assert f["kept"].default_value == "c1999" and f["cut"].default_value is None
    assert f["shown"].rules == {"visibleIf": {"field": "kept", "eq": "c1500"}}
    assert f["hidden"].rules == {} and f["either"].rules == {}
    assert f["mapped"].calc["map"] == {"yes": "c7"} and f["unmapped"].calc is None
    assert {(e.sheet, e.name, e.code) for e in plan.entries if e.outcome == "not_converted"} == {
        ("choices", "l", "list_too_long"), ("survey", "cut", "default_value"), ("survey", "hidden", "relevant"),
        ("survey", "either", "relevant"), ("survey", "unmapped", "calc_types")}
    assert [e.row for e in plan.entries if e.code == "list_too_long"] == [2002]     # the first choice left out


def test_dependent_choices_name_only_choices_that_are_stored():
    parents = [["p", f"p{i}", f"Parent {i}", ""] for i in range(2100)]
    head = ("list_name", "name", "label", "parent")
    survey = [r("select_one p", "parent"), r("select_one ch", "child", choice_filter="parent=${parent}")]
    within = _form(survey, parents + [["ch", "a", "A", "p5"], ["ch", "b", "B", "p1999"]], head)
    _storable(within)
    assert within.layer.by_key()["child"].contingent == {"p5": ["a"], "p1999": ["b"]}
    beyond = _form(survey, parents + [["ch", "a", "A", "p5"], ["ch", "b", "B", "p2050"]], head)
    _storable(beyond)
    child = beyond.layer.by_key()["child"]
    assert child.contingent is None and child.parent_key is None
    assert ("survey", "child", "choice_filter") in {(e.sheet, e.name, e.code) for e in beyond.entries}
    # the dependent list itself past its cap: the choices left out are in no parent's list
    many = [["ch", f"k{i}", f"K{i}", "p1" if i < 2000 else "p2"] for i in range(2300)]
    long_child = _form(survey, parents + many, head)
    _storable(long_child)
    got = long_child.layer.by_key()["child"].contingent
    assert got == {"p1": [f"k{i}" for i in range(2000)]}


def test_an_other_choice_added_to_a_cut_list_is_one_of_its_codes():
    plan = _form([r("select_one l or_other", "q", default="other"), r("text", "why", relevant="${q} = 'other'")], BIG)
    _storable(plan)
    assert plan.lists["l"][-1] == ("other", "Other") and len(plan.lists["l"]) == C.MAX_LIST_VALUES + 1
    f = plan.layer.by_key()
    assert f["q"].default_value == "other" and f["why"].rules == {"visibleIf": {"field": "q", "eq": "other"}}


def test_the_reader_keeps_the_caps_it_states():
    """The caps are derived from the reader's own limits; if a limit moves, the derivation is looked at again."""
    assert R.MAX_PART_NODES == R.MAX_ROWS["survey"] * R.MAX_COLUMNS * 5
    assert R.MAX_SMALL_PART_NODES == R.MAX_ENTRIES * 20
    assert R.MAX_PART_NODES < R.MAX_TOTAL_NODES < 2 * R.MAX_PART_NODES
    assert R.MAX_SHEET_CHARS["survey"] == R.MAX_SHEET_CHARS["choices"] >= R.MAX_PART_BYTES - 500_000
    assert set(R.MAX_SHEET_CHARS) == set(R.SHEETS) and R.LAST_ROW == 2 ** 20
    assert R.MAX_NAME_CHARS == 256 and R.MAX_PREFIXES == 100 and R.MAX_NAMES == 2_000
    assert R.MAX_TAG_BYTES == 64 * 1024 and R.MAX_ITEM_CHARS == 100_000 and R.MAX_SMALL_PART_CHARS == 1_000_000
