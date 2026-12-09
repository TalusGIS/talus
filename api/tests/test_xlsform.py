"""Making a layer from an XLSForm (forms-and-tasks ft6): the reader, the expression reader and the converter.

The file is untrusted: the reader tests build hostile files (a zip that unpacks past its cap, a DOCTYPE, a formula
with a different saved value, a sheet path outside the workbook) and check each is refused or read as values only.
The converter tests check what each row becomes and that every row it cannot convert is reported with a reason, what
to do instead and a guide section.
"""
from __future__ import annotations

import ast
import io
import pathlib
import zipfile

import pytest

from app.xlsform import expr as X
from app.xlsform.convert import REASONS, convert
from app.xlsform.reader import MAX_FILE_BYTES, MAX_PART_BYTES, XlsxError, read_xlsform
from tests.xlsx_fixture import SURVEY_HEAD, Formula, Shared, make_xlsx, survey_row as r

GUIDE = pathlib.Path(__file__).resolve().parents[2] / "docs" / "guide-layers.md"


def _form(survey, choices=None, settings=None):
    sheets = {"survey": [SURVEY_HEAD, *survey]}
    if choices is not None:
        sheets["choices"] = [["list_name", "name", "label"], *choices]
    if settings is not None:
        sheets["settings"] = settings
    return convert(read_xlsform(make_xlsx(sheets)))


def _entries(plan, name):
    """The row's entries other than plain "converted" ones."""
    return [e for e in plan.entries if e.name == name and e.outcome != "converted"]


# --- the reader --------------------------------------------------------------------------------------------------

def test_reads_values_never_formulas():
    data = make_xlsx({"survey": [["type", "name", "label"],
                                 ["text", Formula("from_cache", 'CONCATENATE("from_", "formula")'), Shared("Shared")],
                                 ["text", Formula(None, '"no_cache"'), True]]})
    rows = read_xlsform(data)["survey"]
    assert rows[1] == (2, ["text", "from_cache", "Shared"])
    assert rows[2] == (3, ["text", "", "true"])          # no saved value: empty, the formula is never worked out
    assert "formula" not in str(rows) and "no_cache" not in str(rows)


@pytest.mark.parametrize("data, words", [
    (b"", "empty"),
    (b"not a zip at all", "not an .xlsx"),
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 100, "older Excel file"),
    (b"x" * (MAX_FILE_BYTES + 1), "larger than"),
])
def test_refuses_what_is_not_an_xlsx(data, words):
    with pytest.raises(XlsxError, match=words):
        read_xlsform(data)


def test_refuses_a_workbook_without_a_survey_sheet():
    with pytest.raises(XlsxError, match="no sheet named survey"):
        read_xlsform(make_xlsx({"Sheet1": [["type", "name"]]}))


def test_refuses_a_doctype():
    bomb = ('<?xml version="1.0"?><!DOCTYPE lol [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData/></worksheet>')
    data = make_xlsx({"survey": [["type", "name"]]}, parts={"xl/worksheets/sheet1.xml": bomb})
    with pytest.raises(XlsxError, match="DOCTYPE"):
        read_xlsform(data)


_DTD_SHEET = ('<?xml version="1.0"?><!DOCTYPE lol [<!ENTITY a "aaaa">]>'
              '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData/></worksheet>')


@pytest.mark.parametrize("part", [
    _DTD_SHEET.replace('version="1.0"', 'version="1.0" encoding="UTF-16"').encode("utf-16"),   # with its BOM
    _DTD_SHEET.encode("utf-16-le"),                                                            # without one
    _DTD_SHEET.replace('version="1.0"', 'version="1.0" encoding="ISO-8859-1"').encode("latin-1"),
    b'<?xml version="1.0"?><worksheet>\xff\xfe</worksheet>',                                   # not UTF-8
])
def test_refuses_a_part_not_written_in_utf8(part):
    """In UTF-16 the bytes of "<!DOCTYPE" are interleaved with zeros, so a check on the raw bytes would miss it."""
    assert b"<!doctype" not in part.lower() or b"ISO" in part
    data = make_xlsx({"survey": [["type", "name"]]}, parts={"xl/worksheets/sheet1.xml": part})
    with pytest.raises(XlsxError, match="not written in UTF-8"):
        read_xlsform(data)


def test_reads_a_utf8_part_with_its_byte_order_mark():
    from tests.xlsx_fixture import sheet_xml
    part = b"\xef\xbb\xbf" + sheet_xml([["type", "name"], ["text", "caf\u00e9"]], []).encode("utf-8")
    data = make_xlsx({"survey": [["type", "name"]]}, parts={"xl/worksheets/sheet1.xml": part})
    assert read_xlsform(data)["survey"][1] == (2, ["text", "caf\u00e9"])


def test_a_part_that_unpacks_past_its_cap_stops_at_the_cap():
    big = "<worksheet><sheetData>" + " " * (MAX_PART_BYTES + 10) + "</sheetData></worksheet>"
    data = make_xlsx({"survey": [["type", "name"]]}, parts={"xl/worksheets/sheet1.xml": big})
    assert len(data) < 200_000          # a small file …
    with pytest.raises(XlsxError, match="unpacks to more"):
        read_xlsform(data)              # … refused as soon as the count passes the cap


def test_a_sheet_path_outside_the_workbook_is_not_followed():
    data = make_xlsx({"survey": [["type", "name"]]}, rel_targets={"survey": "../../../etc/passwd"})
    with pytest.raises(XlsxError, match="no sheet named survey"):
        read_xlsform(data)


def test_too_many_rows_refused():
    rows = [["type", "name"]] + [["text", f"q{i}"] for i in range(2001)]
    with pytest.raises(XlsxError, match="more than 2000 rows"):
        read_xlsform(make_xlsx({"survey": rows}))


def test_too_many_parts_refused():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for i in range(1001):
            zf.writestr(f"x/{i}", "")
    with pytest.raises(XlsxError, match="more parts"):
        read_xlsform(buf.getvalue())


def test_the_importer_has_no_network_client():
    """Media, CSVs for lookups, external links and submission addresses are reported, never fetched: nothing in the
    package can open a connection."""
    pkg = pathlib.Path(__file__).resolve().parents[1] / "app" / "xlsform"
    banned = {"httpx", "requests", "urllib", "socket", "http", "aiohttp", "ftplib", "smtplib"}
    for path in pkg.glob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            for n in names:
                assert n.split(".")[0] not in banned and "netfetch" not in n, f"{path.name} imports {n}"


# --- reading expressions -----------------------------------------------------------------------------------------

def test_parse_shapes():
    assert X.parse("${a}") == ("ref", "a")
    assert X.parse("${a} + ${b} + ${c}") == ("bin", "+", ("bin", "+", ("ref", "a"), ("ref", "b")), ("ref", "c"))
    assert X.parse("decimal-date-time(${d})") == ("call", "decimal-date-time", [("ref", "d")])
    assert X.parse("${a}-${b}") == ("bin", "-", ("ref", "a"), ("ref", "b"))
    assert X.parse(". >= -5") == ("bin", ">=", ("self",), ("neg", ("num", 5.0)))
    assert X.parse("selected(${x}, 'y') or ${z} = \"w\"")[1] == "or"


@pytest.mark.parametrize("text", ["${a", "'open", "concat(${a},", "${a} ${b}", "a ! b", ""])
def test_parse_refuses_what_is_not_well_formed(text):
    with pytest.raises(X.ExprError):
        X.parse(text)


def test_parse_is_bounded():
    with pytest.raises(X.ExprError, match="too long"):
        X.parse("${a} + " * 400 + "${a}")
    with pytest.raises(X.ExprError, match="too deep"):
        X.parse("(" * 60 + "${a}" + ")" * 60)


# --- converting --------------------------------------------------------------------------------------------------

HYDRANT_CHOICES = [["condition", "good", "Good"], ["condition", "fair", "Fair"], ["condition", "poor", "Poor"],
                   ["issues", "leak", "Leak"]]


def test_a_municipal_form_converts():
    plan = _form([
        r("start", "start"),
        r("geopoint", "location", "Location"),
        r("begin group", "asset", "Hydrant"),
        r("text", "hydrant_id", "Hydrant ID", required="yes", constraint="string-length(.) <= 12"),
        r("select_one condition", "condition", "Condition"),
        r("text", "why", "Why poor?", relevant="${condition} = 'poor'", required="yes"),
        r("integer", "pressure", "Static pressure", constraint=". >= 0 and . <= 200"),
        r("integer", "residual", "Residual"),
        r("calculate", "drop", calculation="${pressure} - ${residual}"),
        r("calculate", "grade", calculation="if(${drop} <= 10, 'good', if(${drop} <= 30, 'fair', 'poor'))"),
        r("end group", ""),
        r("calculate", "label_text", calculation="concat(${hydrant_id}, ' - ', ${condition})"),
        r("calculate", "lon", calculation='pulldata("@geopoint", ${location}, "x")'),
        r("date", "inspected", default="today()"),
        r("calculate", "due", calculation="once(date(decimal-date-time(${inspected}) + 365))"),
        r("calculate", "days", calculation="decimal-date-time(${due}) - decimal-date-time(${inspected})"),
        r("calculate", "doubled", calculation="${pressure} * 2"),
        r("calculate", "rounded", calculation="round(${pressure}, 1)"),
        r("calculate", "level", calculation="if(selected(${condition}, 'poor'), 'act', 'ok')"),
    ], HYDRANT_CHOICES, [["form_title", "instance_name"], ["Hydrant inspection", "${hydrant_id}"]])
    f = plan.layer.by_key()
    assert plan.layer.geom_type == "point" and plan.title == "Hydrant inspection"
    assert plan.layer.display_field == "hydrant_id"
    assert f["start"].data_type == "datetime" and f["start"].default_kind == "now"
    assert f["hydrant_id"].required and f["hydrant_id"].constraints == {"maxLength": 12}
    assert f["condition"].data_type == "coded" and plan.lists["condition"][2] == ("poor", "Poor")
    assert f["why"].rules == {"visibleIf": {"field": "condition", "eq": "poor"},
                              "requiredIf": {"field": "condition", "eq": "poor"}} and not f["why"].required
    assert f["pressure"].constraints == {"min": 0, "max": 200}
    assert f["drop"].calc == {"op": "difference", "fields": ["pressure", "residual"]} and f["drop"].calc_mode == "always"
    assert f["grade"].calc["op"] == "range" and f["grade"].calc["otherwise"] == "poor"
    assert f["label_text"].calc == {"op": "join", "fields": ["hydrant_id", "condition"], "sep": " - "}
    assert f["lon"].calc == {"op": "point_x", "crs": "wgs84"}
    assert f["inspected"].default_kind == "today"
    assert f["due"].calc == {"op": "add_days", "field": "inspected", "days": 365} and f["due"].calc_mode == "on_create"
    assert f["days"].calc == {"op": "days_between", "fields": ["inspected", "due"]}
    assert f["doubled"].calc == {"op": "times", "field": "pressure", "by": 2.0}
    assert f["rounded"].calc == {"op": "round", "field": "pressure", "places": 1}
    assert f["level"].calc["op"] == "value_map" and f["level"].calc["map"] == {"poor": "act"}
    assert int(f["grade"].raw["_rank"]) > int(f["drop"].raw["_rank"])   # a calculation runs after what it reads
    assert plan.layer.form["groups"][0]["title"] == "Hydrant"
    assert all(e.outcome != "not_converted" for e in plan.entries), [e.as_dict() for e in plan.entries]


def test_what_does_not_convert_is_reported_with_reason_instead_and_guide():
    plan = _form([
        r("geopoint", "location"),
        r("geopoint", "second"),
        r("note", "n1", "Read this"),
        r("integer", "age", relevant="${other} > 18"),
        r("integer", "other"),
        r("text", "t1", constraint=". != 'x'"),
        r("calculate", "zone", calculation="pulldata('zones', 'zone', 'id', ${other})"),
        r("calculate", "weird", calculation="${age} + 1 * ${other} div 2"),
        r("text", "d1", default="${other}"),
        r("email", "em"),
        r("audio", "voice"),
        r("text", "", "Nameless"),
        r("select_one_from_file streets.csv", "street"),
        r("text", "gone", esri_fieldType="null"),
        r("frobnicate", "odd"),
    ])
    report = {(e["name"], e.get("reason")) for e in plan.report()["entries"] if e["outcome"] == "not_converted"}
    codes = {e.code for e in plan.entries if e.outcome == "not_converted"}
    assert {"second_location", "note", "relevant", "constraint", "calc_lookup", "calc", "default_expr", "metadata",
            "media", "no_name", "from_file", "esri_null", "unknown_type"} <= codes, codes
    for e in plan.report()["entries"]:
        if e["outcome"] != "converted":
            assert e["reason"] and e["instead"] and e["guide"], e
            assert e["row"] >= 2 and e["sheet"] == "survey"
    assert ("zone", REASONS["calc_lookup"][0]) in report
    # the field is still made, without its calculation
    assert plan.layer.by_key()["zone"].calc is None


def test_every_guide_anchor_is_a_heading_of_the_guide():
    import re
    text = GUIDE.read_text()
    anchors = {re.sub(r"[^a-z0-9 -]", "", h.strip().lower()).replace(" ", "-")
               for h in re.findall(r"^#{2,4} (.+)$", text, re.M)}
    for code, (_r, _i, guide) in REASONS.items():
        assert guide in anchors, f"{code}: #{guide} is not a heading in guide-layers.md"


def test_meaning_changes_are_marked():
    plan = _form([
        r("geopoint", "location"),
        r("select_multiple issues", "issues"),
        r("time", "at"),
        r("username", "who"),
        r("image", "photo"),
        r("text", "notes"),
        r("begin group", "outer", "Outer"),
        r("begin group", "inner", "Inner"),
        r("text", "deep"),
        r("end group", ""),
        r("end group", ""),
    ], HYDRANT_CHOICES)
    changed = {e.name: e.code for e in plan.entries if e.outcome == "changed"}
    assert changed == {"issues": "multi", "at": "time", "who": "username", "photo": "image", "notes": "renamed",
                       "inner": "group_flat"}
    f = plan.layer.by_key()
    assert f["issues"].data_type == "text" and f["issues"].multi
    assert "notes_field" in f and f["deep"].group == "Outer"
    assert plan.layer.photo and plan.layer.form["photo"] == {"prompt": True}
    assert "issues" not in plan.lists           # no pick list for a multiple choice kept as text


def test_group_rule_copied_and_required_dropped_when_rule_does_not_convert():
    plan = _form([
        r("geopoint", "location"),
        r("select_one condition", "condition"),
        r("begin group", "g", "Repairs", relevant="${condition} = 'poor'"),
        r("text", "repair", required="yes"),
        r("end group", ""),
        r("integer", "score"),
        r("text", "why", relevant="${score} > 3", required="yes"),
    ], HYDRANT_CHOICES)
    f = plan.layer.by_key()
    assert f["repair"].rules["visibleIf"] == {"field": "condition", "eq": "poor"}
    assert f["repair"].rules["requiredIf"] == f["repair"].rules["visibleIf"]
    assert not f["why"].required and "visibleIf" not in f["why"].rules
    assert {e.code for e in _entries(plan, "why")} == {"relevant", "required_hidden"}
    assert {e.code for e in _entries(plan, "g")} == {"group_relevant"}


def test_conditions():
    plan = _form([
        r("geopoint", "location"),
        r("select_one condition", "condition"),
        r("text", "note1"),
        r("acknowledge", "ok"),
        r("text", "a", relevant="${condition} = 'fair' or ${condition} = 'poor'"),
        r("text", "b", relevant="${note1} != ''"),
        r("text", "c", relevant="string-length(${note1}) = 0"),
        r("text", "d", relevant="${ok} = 'OK'"),
        r("text", "e", relevant="${condition} = 'nope'"),
    ], HYDRANT_CHOICES)
    f = plan.layer.by_key()
    assert f["a"].rules["visibleIf"] == {"field": "condition", "in": ["fair", "poor"]}
    assert f["b"].rules["visibleIf"] == {"field": "note1", "notEmpty": True}
    assert f["c"].rules["visibleIf"] == {"field": "note1", "isEmpty": True}
    assert f["d"].rules["visibleIf"] == {"field": "ok", "eq": True}
    assert "visibleIf" not in f["e"].rules       # not a code of the list: the form door's own check refuses it
    assert {x.code for x in _entries(plan, "e")} == {"relevant"}


def test_repeats_become_related_tables():
    plan = _form([
        r("geopoint", "location"),
        r("select_one condition", "condition"),
        r("begin repeat", "flushes", "Flushes"),
        r("integer", "minutes", "Minutes", required="yes"),
        r("text", "parent_id", "Clashes with the key field"),
        r("text", "note", relevant="${condition} = 'poor'"),
        r("geopoint", "where"),
        r("begin repeat", "inner", "Inner"),
        r("text", "deeper"),
        r("end repeat", ""),
        r("end repeat", ""),
    ], HYDRANT_CHOICES, [["form_title"], ["Hydrants"]])
    assert len(plan.tables) == 1
    t = plan.tables[0]
    assert t.geom_type == "none" and t.title == "Hydrants: Flushes" and t.repeat_label == "Flushes"
    assert [f.key for f in t.fields] == ["parent_id", "minutes", "parent_id_2", "note"]
    assert t.by_key()["minutes"].required
    codes = {e.name: e.code for e in plan.entries if e.outcome == "not_converted"}
    assert codes == {"note": "outside_repeat", "where": "location_in_repeat", "inner": "repeat_nested",
                     "deeper": "repeat_nested"}


def test_repeats_in_a_form_without_location_are_reported():
    plan = _form([r("text", "a"), r("begin repeat", "rr", "Rows"), r("text", "b"), r("end repeat", "")])
    assert plan.layer.geom_type == "none" and plan.tables == []
    assert {e.name: e.code for e in plan.entries if e.outcome == "not_converted"} == {
        "rr": "repeat_no_location", "b": "repeat_no_location"}


def test_cascading_choices_become_dependent_values():
    sheets = {"survey": [SURVEY_HEAD, r("geopoint", "loc"), r("select_one district", "district"),
                         r("select_one street", "street", choice_filter="district=${district}")],
              "choices": [["list_name", "name", "label", "district"], ["district", "n", "North", ""],
                          ["district", "s", "South", ""], ["street", "main", "Main", "n"],
                          ["street", "oak", "Oak", "s"], ["street", "elm", "Elm", "s"],
                          ["street", "oak", "Duplicate", "n"]]}
    plan = convert(read_xlsform(make_xlsx(sheets)))
    street = plan.layer.by_key()["street"]
    assert street.parent_key == "district" and street.contingent == {"n": ["main"], "s": ["oak", "elm"]}
    assert [(e.sheet, e.row, e.code) for e in plan.entries if e.outcome == "not_converted"] == [("choices", 7, "choice_dup")]


def test_a_form_without_type_and_name_columns_is_refused():
    with pytest.raises(ValueError, match="type column and a name column"):
        convert(read_xlsform(make_xlsx({"survey": [["kind", "label"], ["text", "x"]]})))


def test_regex_must_be_anchored_and_fields_capped():
    plan = _form([r("text", "a", constraint="regex(., '^[0-9]{5}$')"), r("text", "b", constraint="regex(., '[0-9]')")])
    assert plan.layer.by_key()["a"].constraints == {"pattern": "^(?:[0-9]{5})$"}
    assert plan.layer.by_key()["b"].constraints is None
    many = _form([r("text", f"q{i}") for i in range(205)])
    assert len(many.layer.fields) == 200
    assert sum(1 for e in many.entries if e.code == "too_many_fields") == 5
