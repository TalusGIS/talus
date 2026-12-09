"""What converting an XLSForm costs, against forms built to make the cost grow faster than the form.

A file of a few kilobytes can hold two thousand questions on a list of two thousand choices. The converter's work,
its memory, its report and what the import would store must each grow with the questions plus the choices, not with
one times the other:

* a list's codes are one set, made once; what the checks know of a form's fields is built once for the form; a rule
  is checked against the fields it names;
* the dependent choices of two lists are worked out once and shared by every field that has them;
* a label is cleaned in time that grows with its length;
* a choices row is kept as the row it is, with no dictionary of its columns;
* the report names 63 characters of a column;
* what is left that grows with the text itself has a cap: the expressions one import reads, and what its fields
  store.

The forms here are handed to the converter as rows, as the reader gives them, and stay inside the reader's own limits
on rows, columns and text. The time bounds are several times what a fast machine takes and far below what each form
took before; the comment on each says both.
"""
from __future__ import annotations

import gc
import json
import random
import re
import time
import tracemalloc

import pytest

from app.xlsform import convert as C
from app.xlsform import expr as X
from app.xlsform.convert import convert

MB = 1024 * 1024
HEAD = ["type", "name", "label", "relevant", "required", "constraint", "calculation", "choice_filter", "default"]


def _row(kind: str, name: str, **cols: str) -> list[str]:
    row = [kind, name, name.upper()] + [""] * (len(HEAD) - 3)
    for k, v in cols.items():
        row[HEAD.index(k)] = v
    return row


def _numbered(rows: list[list[str]]) -> list[tuple[int, list[str]]]:
    return [(i + 1, row) for i, row in enumerate(rows)]


def _survey(forms: int, per_form: int, question, first=()) -> list[tuple[int, list[str]]]:
    """A located layer and `forms - 1` repeats, each with the rows of `first(f)` and then `per_form` questions made
    by `question(f, i)`."""
    rows = [HEAD, _row("geopoint", "loc")]
    for f in range(forms):
        if f:
            rows.append(_row("begin repeat", f"r{f}"))
        rows += [*(first(f) if first else ())]
        rows += [question(f, i) for i in range(per_form)]
        if f:
            rows.append(_row("end repeat", ""))
    return _numbered(rows)


def _choices(*lists: tuple[str, int], head=("list_name", "name", "label"), under=None) -> list[tuple[int, list[str]]]:
    rows = [list(head)]
    for name, n in lists:
        for i in range(n):
            row = [name, f"{name}{i}", f"Choice {i}"]
            if under and name in under:
                row.append(under[name](i))
            rows.append(row)
    return _numbered(rows)


def _cost(fn):
    """What `fn` returns, the processor time it took and the most memory held while it ran (measured apart: tracing
    memory slows the work it traces)."""
    gc.collect()
    started = time.process_time()
    out = fn()
    seconds = time.process_time() - started
    return out, seconds


def _peak(fn) -> int:
    gc.collect()
    tracemalloc.start()
    try:
        fn()
        return tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


def _fields(plan) -> list:
    return [f for form in [plan.layer, *plan.tables] for f in form.fields if not f.system]


def _codes_of(plan, outcome="not_converted") -> dict[str, int]:
    out: dict[str, int] = {}
    for e in plan.entries:
        if e.outcome == outcome and e.code:
            out[e.code] = out.get(e.code, 0) + 1
    return out


# --- fields on a long list -----------------------------------------------------------------------------------------

def test_plain_picklist_questions_on_a_long_list_cost_the_questions_plus_the_choices():
    """588 select_one questions over three forms, on one list of 2,000 choices, and not an expression among them.
    Every field's code set was built again for every field: 22 s. (1,960 of them over ten forms: 78 s from a file of
    23 KB.)"""
    sheets = {"survey": _survey(3, 196, lambda f, i: _row("select_one l", f"k{f}_{i}")),
              "choices": _choices(("l", 2000))}
    plan, seconds = _cost(lambda: convert(sheets))
    fields = _fields(plan)
    assert len(fields) == 588 and all(f.data_type == "coded" and f.list_name == "l" for f in fields)
    assert len(plan.lists["l"]) == 2000 and _codes_of(plan) == {}
    assert seconds < 3.0        # some 0.03 s on a fast machine; room for a slow one


def test_rules_on_every_field_cost_the_fields_plus_the_choices():
    """195 fields of one form, each shown and required by a condition of 120 alternatives on a list of 1,990 codes.
    Each rule was checked against every field of the form, built afresh with its codes: 30 s from a file of 19 KB."""
    alternatives = " or ".join(f"${{c}} = 'l{i}'" for i in range(120))
    assert len(alternatives) < X.MAX_CHARS
    sheets = {"survey": _survey(1, 195, lambda f, i: _row("select_one l", f"f{i}", relevant=alternatives,
                                                         required=alternatives, default="l1"),
                                first=lambda f: [_row("select_one l", "c")]),
              "choices": _choices(("l", 1990))}
    plan, seconds = _cost(lambda: convert(sheets))
    fields = _fields(plan)
    assert len(fields) == 196 and all(f.default_value == "l1" for f in fields[1:])
    # the rules are read and are right; together they are a larger form document than a layer holds, which is said
    assert _codes_of(plan) == {"relevant": 195}
    assert seconds < 5.0        # some 0.15 s on a fast machine; room for a slow one

    few = {"survey": _survey(1, 20, lambda f, i: _row("select_one l", f"f{i}", relevant=alternatives,
                                                     required=alternatives),
                             first=lambda f: [_row("select_one l", "c")]),
           "choices": _choices(("l", 1990))}
    kept = _fields(convert(few))
    want = {"field": "c", "in": [f"l{i}" for i in range(120)]}
    assert all(f.rules == {"visibleIf": want, "requiredIf": want} for f in kept[1:])


def test_a_rule_is_judged_by_the_fields_it_names_as_they_stand():
    """A rule sees the field it is on as not yet required, the field its condition names as it ended up, and fields
    further down as they are before anything is known of them: what it saw when every field was built again for
    every rule."""
    plan = convert({"survey": _numbered([
        HEAD,
        _row("select_one l", "kind", required="yes"),
        _row("acknowledge", "sure"),
        _row("integer", "count"),
        _row("text", "a", relevant="${kind} = 'l1'", required="yes"),          # shown and required together
        _row("text", "b", relevant="${kind} = 'nope'"),                        # not a code of the list
        _row("text", "c", relevant="${count} = 3"),                            # a number cannot be a condition
        _row("text", "d", relevant="${later} = 'x'", required="yes"),          # names a field further down
        _row("text", "e", relevant="${e} = 'x'"),                              # names itself
        _row("acknowledge", "f", required="${sure} = 'OK'"),                   # a yes/no cannot be required by a rule
        _row("text", "later"),
    ]), "choices": _choices(("l", 3))})
    f = plan.layer.by_key()
    assert f["a"].rules == {"visibleIf": {"field": "kind", "eq": "l1"}, "requiredIf": {"field": "kind", "eq": "l1"}}
    assert not f["a"].required and f["kind"].required
    assert f["d"].rules["visibleIf"] == {"field": "later", "eq": "x"}
    assert [f[k].rules for k in ("b", "c", "e", "f")] == [{}, {}, {}, {}]
    assert sorted((e.name, e.code) for e in plan.entries if e.outcome == "not_converted") == [
        ("b", "relevant"), ("c", "relevant"), ("e", "relevant"), ("f", "required_expr")]


def test_a_calculation_sees_the_fields_before_it_as_their_calculations_left_them():
    """What the calculation checks know of a form is built once and one field's entry made again when its own
    calculation has been read; a later calculation reads the type an earlier one was given."""
    plan = convert({"survey": _numbered([
        HEAD,
        _row("integer", "a"), _row("integer", "b"),
        _row("calculate", "total", calculation="${a} + ${b}"),                 # becomes a number
        _row("calculate", "double", calculation="${total} * 2"),               # reads it as one
        _row("calculate", "words", calculation="concat(${a}, '-', ${b})"),     # text
        _row("calculate", "wrong", calculation="${words} * 2"),                # text cannot be multiplied
        _row("calculate", "copy", calculation="${kind}"),                      # a picklist further down: copied whole
        _row("select_one l", "kind"),
        _row("select_one l", "graded", calculation="if(${a} <= 5, 'l0', 'l1')"),
        _row("select_one l", "misgraded", calculation="if(${a} <= 5, 'l0', 'zz')"),
    ]), "choices": _choices(("l", 3))})
    f = plan.layer.by_key()
    assert (f["total"].data_type, f["double"].data_type, f["words"].data_type) == ("number", "number", "text")
    assert f["double"].calc == {"op": "times", "field": "total", "by": 2.0} and f["wrong"].calc is None
    assert (f["copy"].data_type, f["copy"].list_name) == ("coded", "l") and f["copy"].calc["op"] == "copy"
    assert f["graded"].calc["op"] == "range" and f["misgraded"].calc is None
    assert int(f["double"].raw["_rank"]) > int(f["total"].raw["_rank"])
    assert sorted(e.name for e in plan.entries if e.code == "calc_types") == ["misgraded", "wrong"]


def test_a_list_is_read_through_a_few_times_however_many_fields_use_it(monkeypatch):
    """One set of a list's codes is made and shared. The list was read through to make a new set for every field,
    every time anything was checked: hundreds of thousands of times for a form of a few hundred fields."""
    class Counted(list):
        read_through = 0

        def __iter__(self):
            Counted.read_through += 1
            return super().__iter__()

    real = C._Converter._choices
    monkeypatch.setattr(C._Converter, "_choices",
                        lambda self, rows: {name: Counted(values) for name, values in real(self, rows).items()})
    sheets = {"survey": _survey(3, 150, lambda f, i: _row("select_one l", f"k{f}_{i}", default="l3",
                                                         relevant="${c} = 'm1'"),
                                first=lambda f: [_row("select_one m", "c")]),
              "choices": _choices(("l", 2000), ("m", 5))}
    plan = convert(sheets)
    assert all(f.default_value == "l3" and f.rules for f in _fields(plan) if f.name != "c")
    assert Counted.read_through < 20                    # both lists, a few times each


# --- dependent choices ---------------------------------------------------------------------------------------------

def _dependent(forms: int, per_form: int, parents: int = 2000, children: int = 2000):
    under = {"l": lambda i: f"p{i % parents}", "p": lambda i: ""}
    return {"survey": _survey(forms, per_form, lambda f, i: _row("select_one l", f"k{f}_{i}",
                                                                choice_filter=f"x=${{par{f}}}"),
                              first=lambda f: [_row("select_one p", f"par{f}")]),
            "choices": _choices(("p", parents), ("l", children), head=("list_name", "name", "label", "x"),
                                under=under)}


def test_fields_with_the_same_dependent_choices_share_one_mapping():
    """Two lists of 2,000 and a choice filter on 196 fields. Each field walked both lists and built its own copy of
    the mapping, some 280 KB: 7 s and 55 MB here; on 1,764 fields, 66 s and 497 MB from a file of 39 KB."""
    sheets = _dependent(1, 196)
    plan, seconds = _cost(lambda: convert(sheets))
    fields = [f for f in _fields(plan) if f.name.startswith("k")]
    first = fields[0].contingent
    assert len(fields) == 196 and len(first) == 2000 and first["p7"] == ["l7"]
    assert all(f.contingent is first and f.parent_key == "par0" for f in fields)
    assert seconds < 3.0                                # some 0.02 s on a fast machine; room for a slow one
    assert _peak(lambda: convert(sheets)) < 16 * MB


def test_dependent_choices_are_worked_out_for_two_lists_and_a_column_not_for_a_field():
    """Fields that ask the same of the same lists share; a different column, parent list or child list is its own."""
    head = ("list_name", "name", "label", "x", "y")
    choices = _numbered([list(head), ["p", "p1", "P1", "", ""], ["p", "p2", "P2", "", ""], ["q", "p1", "Q1", "", ""],
                         ["l", "a", "A", "p1", "p2"], ["l", "b", "B", "p2", "p2"], ["m", "c", "C", "p1", "zz"]])
    plan = convert({"survey": _numbered([
        HEAD, _row("select_one p", "par"), _row("select_one q", "qar"),
        _row("select_one l", "k1", choice_filter="x=${par}"), _row("select_one l", "k2", choice_filter="${par} = x"),
        _row("select_one l", "k3", choice_filter="y=${par}"), _row("select_one m", "k4", choice_filter="x=${par}"),
        _row("select_one l", "k5", choice_filter="x=${qar}"),       # "p2" is not a choice of q
        _row("select_one m", "k6", choice_filter="y=${par}"),       # "zz" is not a choice of p
        _row("select_one l", "k7", choice_filter="label=${par}"),   # a column a filter may not name
        _row("select_one l", "k8", choice_filter="nocolumn=${par}"),
    ]), "choices": choices})
    f = plan.layer.by_key()
    assert f["k1"].contingent == {"p1": ["a"], "p2": ["b"]} and f["k2"].contingent is f["k1"].contingent
    assert f["k3"].contingent == {"p2": ["a", "b"]} and f["k4"].contingent == {"p1": ["c"]}
    assert [f[k].contingent for k in ("k5", "k6", "k7", "k8")] == [None] * 4
    assert sorted(e.name for e in plan.entries if e.code == "choice_filter") == ["k5", "k6", "k7", "k8"]


def test_what_an_import_stores_on_its_fields_has_a_cap_in_all():
    """A field keeps its dependent choices as its own copy, so 390 fields on two lists of 2,000 would be written as
    390 copies of the mapping: 14 MB here, and gigabytes for the four thousand fields an import may make. Fields past
    the cap are made with their whole list and reported."""
    plan = convert(_dependent(2, 195))
    fields = [f for f in _fields(plan) if f.name.startswith("k")]
    with_them = [f for f in fields if f.contingent]
    one = len(json.dumps(with_them[0].contingent))
    assert len(fields) == 390 and one * 390 > 8 * MB
    assert len(with_them) == 8 * MB // one
    assert all(f.data_type == "coded" and f.parent_key is None for f in fields if not f.contingent)
    assert _codes_of(plan) == {"choices_full": 390 - len(with_them)}
    reason, instead, _guide = C.REASONS["choices_full"]
    assert "8 MB" in reason and "Manage" in instead and C.MAX_STORED_BYTES == 8 * MB


def test_defaults_and_calculations_count_toward_what_an_import_stores():
    text = "d" * 9_990
    sheets = {"survey": _survey(5, 190, lambda f, i: _row("text", f"t{f}_{i}", default=text)) + _numbered(
        [_row("integer", "n"), _row("calculate", "twice", calculation="${n} * 2")])[0:0],
              "choices": []}
    sheets["survey"] += [(len(sheets["survey"]) + 1, _row("begin repeat", "last")),
                         (len(sheets["survey"]) + 2, _row("integer", "n")),
                         (len(sheets["survey"]) + 3, _row("calculate", "twice", calculation="${n} * 2")),
                         (len(sheets["survey"]) + 4, _row("integer", "m", default="7"))]
    plan = convert(sheets)
    fields = _fields(plan)
    stored = sum(len(json.dumps(f.default_value)) for f in fields if f.default_value is not None)
    stored += sum(len(json.dumps(f.calc)) for f in fields if f.calc)
    assert 950 * len(json.dumps(text)) > 8 * MB >= stored > 8 * MB - 20_000
    f = plan.tables[-1].by_key()
    assert f["twice"].calc == {"op": "times", "field": "n", "by": 2.0} and f["m"].default_value == 7   # small: fit
    assert _codes_of(plan) == {"stored_full": 950 - sum(1 for x in fields if x.default_value == text)}


# --- labels --------------------------------------------------------------------------------------------------------

def _clean_as_before(text: str, fallback: str) -> str:
    """The label cleaning as it was written first: the tag pattern over the whole text, then space, then control
    characters, then the first 200."""
    t = re.sub(r"<[^>]{0,200}>", "", text or "")
    t = " ".join(t.replace("\xa0", " ").split())
    t = "".join(c for c in t if ord(c) >= 0x20 and ord(c) != 0x7F)
    return (t or fallback)[:200] or fallback[:200]


def test_a_label_is_cleaned_to_the_same_text_as_before():
    rng = random.Random(5)
    pieces = ["<", ">", "a", " ", "<", ">", "\n", "\x7f", "\xa0", "\t", "\x01", "b" * 150, "c" * 199, "d" * 200,
              "e" * 201, "f" * 202, "<" * 100, "<" * 201, "<" * 205, "g" * 400, "<b>", "</b>", "x < y", "café"]
    for _ in range(20_000):
        text = "".join(rng.choice(pieces) for _ in range(rng.randrange(rng.choice([2, 4, 8, 14, 22]))))
        assert C._clean_label(text, "fallback") == _clean_as_before(text, "fallback"), repr(text)
    for run in range(196, 207):                         # either side of the pattern's 200 characters
        for fill in ("x", "<"):
            for before in ("", ">", "<", "a<"):
                for tail in ("", ">", "<>", "<", "z"):
                    text = f"{before}<{fill * run}>{tail}<{fill * (run - 1)}>{tail}"
                    assert C._clean_label(text, "fallback") == _clean_as_before(text, "fallback"), repr(text)
    for text in ("Plain", " <b>Bold</b>  and\tspaced ", "<span style='color:red'>Red</span> end", "5 < 6 and 7 > 6",
                 "", " ", "L" * 300, "a" * 199 + "<b>", "<" * 10_000, "<>" * 5_000, ("<" * 500 + ">") * 20):
        assert C._clean_label(text, "fallback") == _clean_as_before(text, "fallback")


def test_a_label_of_ten_thousand_angle_brackets_costs_its_length():
    """The tag pattern read 200 characters at every "<" and gave up: two million steps for a label of 10,000, of
    which 200 are kept. 998 such labels on each of two sheets took 4.4 s from a file of 13 KB."""
    label = "<" * 10_000
    sheets = {"survey": _numbered([HEAD] + [[*_row("text", f"q{i}")[:2], label, *[""] * 6] for i in range(998)]),
              "choices": _numbered([["list_name", "name", "label"]] + [["l", f"c{i}", label] for i in range(998)])}
    plan, seconds = _cost(lambda: convert(sheets))
    assert plan.layer.fields[0].label == "<" * 200 and len(plan.layer.fields) == 200
    assert seconds < 1.5        # some 0.03 s on a fast machine; room for a slow one
    many, seconds = _cost(lambda: [C._clean_label(("<" * 300 + ">") * 30 + "<" * 400, "f") for _ in range(2_000)])
    assert many[0] == _clean_as_before(("<" * 300 + ">") * 30 + "<" * 400, "f")
    assert seconds < 1.5        # some 0.05 s; the pattern alone, 2.3 s


def test_only_the_start_of_a_name_makes_its_key():
    long = "Name-" + "x" * 9_990
    plan = convert({"survey": _numbered([HEAD, _row("text", long), _row("text", long), _row("text", "objectid")])})
    keys = [f.key for f in plan.layer.fields]
    assert keys == ["name_" + "x" * 58, "name_" + "x" * 56 + "_2", "objectid_src"]
    assert plan.layer.names[long] == keys[1]


# --- the choices sheet ---------------------------------------------------------------------------------------------

def test_a_choices_row_is_kept_as_it_is_with_no_dictionary_of_its_columns():
    """A header of 198 columns nobody uses and 19,999 rows that fill two: a dictionary of all 198 was kept for every
    row, 150 MB from a file of 104 KB."""
    head = ["list_name", "name"] + [f"x{i}" for i in range(198)]
    sheets = {"survey": _numbered([HEAD, _row("select_one l", "q")]),
              "choices": _numbered([head] + [["l", f"c{i}"] for i in range(19_999)])}
    assert _peak(lambda: convert(sheets)) < 24 * MB
    plan = convert(sheets)
    assert len(plan.lists["l"]) == C.MAX_LIST_VALUES and plan.lists["l"][5] == ("c5", "c5")


def test_a_choice_filter_reads_its_column_from_the_row():
    head = ["list_name", "name", "label", "zone", "x1", "x2"]
    choices = _numbered([head, ["p", "n", "North"], ["p", "s", "South", "", "", ""],
                         ["l", "a", "A", " n "], ["l", "b", "B", "s", "", "kept"], ["l", "c", "C", "n"]])
    plan = convert({"survey": _numbered([HEAD, _row("select_one p", "area"),
                                         _row("select_one l or_other", "street", choice_filter="zone=${area}"),
                                         _row("select_one l", "lane", choice_filter="ZONE = ${area}")]),
                    "choices": choices})
    f = plan.layer.by_key()
    # the Other choice a question adds belongs to no parent, so a list that has one has no dependent choices
    assert f["street"].contingent is None and f["lane"].contingent is None
    plain = convert({"survey": _numbered([HEAD, _row("select_one p", "area"),
                                          _row("select_one l", "lane", choice_filter="ZONE = ${area}")]),
                     "choices": choices})
    assert plain.layer.by_key()["lane"].contingent == {"n": ["a", "c"], "s": ["b"]}


# --- the report ----------------------------------------------------------------------------------------------------

def test_the_report_names_63_characters_of_a_column_it_does_not_carry():
    """198 hint columns each named with 10,000 emoji: the report listed every name whole, 23 MB from a file of
    16 KB."""
    head = ["type", "name"] + [f"hint::{i:03d}" + "\U0001F600" * 9_990 for i in range(198)]
    plan = convert({"survey": _numbered([head, ["text", "q"] + ["v"] * 198])})
    report = plan.report()
    names = report["summary"]["notCarried"]
    assert len(names) == 198 and max(map(len, names)) == 63 and names[7] == head[9].lower()[:63]
    assert len(json.dumps(report)) < 200_000

    usual = ["type", "name", "label", "label::fr", "hint", "hint::fr", "appearance", "body::accuracyThreshold",
             "media::image", "empty::column", "hint::empty"]
    plan = convert({"survey": _numbered([usual, ["text", "q", "Q", "Q", "h", "h", "minimal", "5", "a.png", "", ""]])})
    assert plan.report()["summary"]["notCarried"] == ["hint", "appearance", "body::accuracythreshold", "label::fr",
                                                     "hint::fr", "media::image"]


def test_a_loop_of_calculations_is_taken_out_of_the_report_in_one_pass():
    """Every calculation of a form whose calculations read each other in a loop is taken back. The report was read
    through once for each of them: twenty thousand entries, 195 times, for every form."""
    reads = [0]

    class Counted(C.Entry):
        def __getattribute__(self, name):
            if name == "row":
                reads[0] += 1
            return object.__getattribute__(self, name)

    survey = [HEAD, _row("geopoint", "loc")]
    survey += [_row("calculate", f"k{i}", calculation=f"${{k{(i + 1) % 150}}}") for i in range(150)]
    c = C._Converter({"survey": _numbered(survey)}, None)
    c.walk()
    for f in c.layer.fields:                            # as the calculations stand once each has been read
        f.calc, f.calc_mode = {"op": "copy", "field": f"k{(int(f.key[1:]) + 1) % 150}"}, "always"
    c.entries = [Counted("choices", row, "x", "not_converted", "", "choice_dup") for row in range(2, 5_002)]
    c.entries += [Counted("survey", f.row, f.name, "converted", "Text field, calculated: a copy of a field")
                  for f in c.layer.fields]
    c._ranks(c.layer)
    assert all(f.calc is None for f in c.layer.fields)
    assert sum(1 for e in c.entries if e.code == "calc_loop") == 150
    assert not any("calculated" in e.became for e in c.entries if e.sheet == "survey")
    assert reads[0] < 2 * 5_150                         # one pass over the report; a pass for each: 150 of them


# --- expressions ---------------------------------------------------------------------------------------------------

def test_an_expression_written_on_many_questions_is_read_once(monkeypatch):
    read: list[str] = []
    real = X.parse

    def counting(text):
        read.append(text)
        return real(text)

    monkeypatch.setattr(X, "parse", counting)
    rule = "${c} = 'l1' or ${c} = 'l2'"
    sheets = {"survey": _survey(2, 150, lambda f, i: _row("text", f"t{f}_{i}", relevant=rule, required=rule,
                                                         constraint="string-length(.) <= 9"),
                                first=lambda f: [_row("select_one l", "c")]),
              "choices": _choices(("l", 3))}
    plan = convert(sheets)
    assert sorted(set(read)) == sorted({rule, "string-length(.) <= 9"}) and len(read) == 2
    want = {"field": "c", "in": ["l1", "l2"]}
    fields = [f for f in _fields(plan) if f.name != "c"]
    assert len(fields) == 300
    assert all(f.rules == {"visibleIf": want, "requiredIf": want} and f.constraints == {"maxLength": 9} for f in fields)


def test_the_expressions_one_import_reads_have_a_cap_in_all():
    """Reading an expression is the converter's slowest work, two thirds of a microsecond a character, and the
    sheet's own cap on text leaves room for ten million characters of them: five seconds and more. Two million are
    read; the rest are reported."""
    def nested(k: int) -> str:
        return "".join(f"if(${{n}}<={i + k:05d},{i:02d}," for i in range(49)) + "0" + ")" * 49     # all one length

    sheets = {"survey": _survey(10, 190, lambda f, i: _row("calculate", f"k{f}_{i}", calculation=nested(f * 190 + i),
                                                          relevant=nested(f * 190 + i)),
                                first=lambda f: [_row("integer", "n")]),
              "choices": []}
    length = len(nested(0))
    assert 3_800 * length > 1.4 * 2_000_000
    plan, seconds = _cost(lambda: convert(sheets))
    codes = _codes_of(plan)
    # every one of the 3,800 is reported: 49 ranges are more than a calculation has and an if() is no condition, so
    # those that were read did not convert; those past the cap were not read
    assert set(codes) == {"calc_types", "relevant", "expr_many"} and sum(codes.values()) == 3_800
    assert 3_800 - codes["expr_many"] == 2_000_000 // length
    assert seconds < 8.0        # some 1.4 s on a fast machine; room for a slow one. Unbounded, 2.6 s here and 5 s
    #                             for a sheet at its cap on text
    reason, _instead, _guide = C.REASONS["expr_many"]
    assert "two million" in reason


def test_the_trees_kept_for_expressions_met_again_are_bounded():
    """A tree is some twenty times its text. Trees are kept so that an expression met again is not read again, for
    the first 200,000 characters of different expressions; 250 different rules of 1,900 characters held 20 MB of
    them."""
    def rule(k: int) -> str:
        return " or ".join(f"${{c}} = 'l{1000 + (i + k) % 900}'" for i in range(110))

    sheets = {"survey": _survey(10, 25, lambda f, i: _row("text", f"t{f}_{i}", relevant=rule(f * 25 + i)),
                                first=lambda f: [_row("select_one l", "c")]),
              "choices": _choices(("l", 1990))}
    assert 250 * len(rule(0)) > 2 * 200_000
    assert _peak(lambda: convert(sheets)) < 12 * MB
    plan = convert(sheets)
    assert sum(1 for f in _fields(plan) if f.rules.get("visibleIf")) == 250 and _codes_of(plan) == {}


def test_an_expression_too_long_to_read_takes_no_more_of_the_cap_than_one_that_is_read():
    long = "1 + " * 2_400 + "1"                         # 9,601 characters: turned away without being read
    assert len(long) > X.MAX_CHARS
    sheets = {"survey": _survey(10, 190, lambda f, i: _row("integer", f"k{f}_{i}", relevant=long)), "choices": []}
    assert _codes_of(convert(sheets)) == {"too_long": 1_000, "expr_many": 900}


def test_the_caps_the_converter_states():
    assert C.MAX_STORED_BYTES == 8 * MB and C.MAX_EXPRESSION_CHARS == 2_000_000
    for code in ("stored_full", "choices_full", "expr_many", "pattern_many"):
        reason, instead, guide = C.REASONS[code]
        assert reason.endswith(".") and instead.endswith(".") and guide


# --- a whole import ------------------------------------------------------------------------------------------------

def test_the_worst_form_found_converts_in_seconds():
    """Three forms of picklist fields on a list of 2,000, each with a choice filter on a parent list of 2,000, a
    show-when rule, a required-when rule and a constraint, and a choices sheet of 200 columns: 85 s and 230 MB here.
    (Ten forms: 294 s and 679 MB from a file of 127 KB.)"""
    head = ["list_name", "name", "label", "x"] + [f"u{i}" for i in range(196)]
    choices = [head] + [["p", f"p{i}", "P", ""] for i in range(1999)] + [["l", f"c{i}", "C", f"p{i}"]
                                                                       for i in range(1999)]
    choices += [["z", f"z{i}", "Z", ""] for i in range(15_990)]
    sheets = {"survey": _survey(3, 195, lambda f, i: _row("select_one l", f"k{f}_{i}", choice_filter=f"x=${{par{f}}}",
                                                         relevant=f"${{par{f}}} = 'p1'", required=f"${{par{f}}} = 'p2'",
                                                         constraint=". != 'c5'"),
                                first=lambda f: [_row("select_one p", f"par{f}")]),
              "choices": _numbered(choices)}
    plan, seconds = _cost(lambda: convert(sheets))
    assert seconds < 5.0        # some 0.2 s on a fast machine; room for a slow one
    fields = [f for f in _fields(plan) if f.name.startswith("k")]
    assert len(fields) == 585 and all(f.rules["visibleIf"] == {"field": f.parent_key or f.rules["visibleIf"]["field"],
                                                               "eq": "p1"} for f in fields)
    assert sum(1 for f in fields if f.contingent) == 8 * MB // len(json.dumps(fields[0].contingent))
    assert len(json.dumps(plan.report())) < 400_000
    assert _peak(lambda: convert(sheets)) < 40 * MB
