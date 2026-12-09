"""Turn an XLSForm's rows into what a publisher would set up by hand, and a report of every row.

`convert(sheets, layer_name)` takes the sheets `reader.read_xlsform` returns and gives a `Plan`: one form for the layer
(its location from the form's first location question, or a table when there is none) and one for each repeat (a
table, related to the layer by the parent record's id), each with its fields, groups, "show when" / "required when"
rules, constraints, defaults and calculations; the pick lists; and the report. It writes nothing.

What it makes is the same closed data the portal's own screens make, and it is checked by the same validators
(`calc_config.validate_calc`, `form_config.validate_form_config`, the field door's default and constraint checks): a
row whose result those checks refuse is reported, not stored. Expressions are read once by `expr.parse` and compared
with fixed shapes; an expression that matches none is reported, never kept.

Each report entry names the sheet, the row number, the row's own name, what happened ("converted", "changed" when the
meaning changes on the way, "not_converted"), and for the last two a reason, what to do in Talus instead and the guide
section that explains it (`REASONS`). The guide's section is "Make a layer from an XLSForm" in the layers guide.

The work grows with the form, not with the form times itself. A list's codes are made into one set, once, and every
field on the list shares it; what the checks need to know of a form's fields is built once for the form and one
entry replaced when a field changes; a rule is checked against the two fields it names, not against all of them;
the dependent choices of two lists are worked out once and shared by every field that uses them. What an import
would then store over and over (a default, a calculation, the dependent choices, each on its own field) has a cap in
all, since a file of a few kilobytes can ask for the same two thousand choices on four thousand fields.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field as dc_field
from datetime import date
from typing import Any

from .. import calc_config
from ..form_config import FormConfigError, LayerFieldFacts, validate_form_config
from ..routers.layer_fields import (
    _RESERVED_KEYS,
    _sanitize_key,
    _slugify_key,
    _validate_constraints,
    _validate_contingent_shape,
    _validate_default,
)
from . import expr as X

MAX_FIELDS = 200          # per layer or table: the field import's own cap
MAX_REPEATS = 20
MAX_LISTS = 100
MAX_LIST_VALUES = 2000
MAX_REPORT = 1000
# What one import stores on its fields, as it is written: each default, each calculation, and the dependent choices
# of each field that has them (the whole list of them again for every such field, which is how a field keeps them).
# A real form's come to some kilobytes; a form with a dozen dependent picklists of two thousand choices, to half a
# megabyte. Without a cap, four thousand fields on one pair of long lists would be written as gigabytes.
MAX_STORED_BYTES = 8 * 1024 * 1024
# The characters of the expressions one import reads, each counted wherever it is written. Reading one is the
# converter's slowest work, some two thirds of a microsecond a character the first time and a tenth after (an
# expression written on many questions is read into a tree once, then matched for each). A form of 2,000 questions
# with a rule on every one and a calculation on many comes to some 150,000 characters; with a rule of 500 characters
# on every one, to a million.
MAX_EXPRESSION_CHARS = 2_000_000
_KEPT_TREE_CHARS = 200_000

# Guide anchors: the sub-headings of "Make a layer from an XLSForm" in docs/guide-layers.md.
G_KEEP = "questions-talus-does-not-keep"
G_LOCATION = "location-questions"
G_EXPR = "expressions-that-do-not-convert"
G_REPEAT = "repeats"
G_CHANGED = "changed-on-the-way"
G_CHOICES = "choices-and-cascading-lists"

# code -> (the reason in plain words, what to do in Talus instead, guide anchor)
REASONS: dict[str, tuple[str, str, str]] = {
    # questions Talus does not keep
    "note": ("A note is text shown on the form; Talus forms have no text-only items.",
             "Put the words in a group's title or a field's label.", G_KEEP),
    "metadata": ("This question records something about the device or the session, which Talus does not collect.",
                 "Talus records who made and changed each record, and when, on its own.", G_KEEP),
    "media": ("Talus keeps sound, video and other files as attachments to the record, not as a field.",
              "Turn on attachments for the layer; the crew attaches files to the record.", G_KEEP),
    "rank": ("Talus has no ranking question.", "Use one picklist field per place (First, Second, Third).", G_KEEP),
    "from_file": ("The choices come from a file the importer does not fetch.",
                  "Make a picklist on the Domains page and a picklist field that uses it.", G_KEEP),
    "unknown_type": ("Talus does not know this question type.",
                     "Add a field of the nearest kind in Manage ▸ Fields.", G_KEEP),
    "esri_null": ("The form marks this question to be left out of the data (bind::esri:fieldType is null).",
                  "Nothing to do; it held a working value only. A calculation that reads it did not convert either.",
                  G_KEEP),
    "no_name": ("The row has no name, so it cannot become a field.", "Give it a name in the form and import again.",
                G_KEEP),
    "too_many_fields": ("A layer or table takes at most 200 fields from one import.",
                        "Split the form, or add the remaining fields in Manage ▸ Fields.", G_KEEP),
    # locations
    "second_location": ("A record in Talus has one location; this is the form's second location question.",
                        "Keep the first; for a second place, use a related table or another layer.", G_LOCATION),
    "location_in_repeat": ("A repeat becomes a table, and a table's rows have no location.",
                           "Make a separate point layer for these places and relate it by hand if needed.",
                           G_LOCATION),
    # repeats
    "repeat_nested": ("This repeat is inside another repeat; Talus relates a layer to a table one level deep.",
                      "Make the inner records a table of their own with a field that holds the outer row's id.",
                      G_REPEAT),
    "repeat_no_location": ("The form has no location question, so it becomes a table, and a relate starts from a "
                           "layer with locations.",
                           "Add a location question, or keep the repeat's records in their own table.", G_REPEAT),
    "too_many_repeats": ("An import makes at most 20 tables.", "Make the remaining tables by hand.", G_REPEAT),
    "repeat_count": ("Talus does not fix how many related rows a record has.",
                     "The crew adds as many related rows as they need.", G_REPEAT),
    "repeat_relevant": ("A whole repeat cannot be hidden by a rule in Talus.",
                        "The related rows are always offered; the guide shows how crews skip them.", G_REPEAT),
    "outside_repeat": ("The expression reads a question outside this repeat, and a table's rules read only its own "
                       "fields.", "Copy the value in with a calculation after import, or drop the rule.", G_REPEAT),
    # expressions
    "calc": ("The calculation is not one of the operations Talus has.",
             "The field is made without it; set up a calculation in Manage ▸ Fields, or fill the field by hand.",
             G_EXPR),
    "calc_lookup": ("The calculation looks a value up in a file the importer does not fetch.",
                    "Load the file as a table, then set up a lookup calculation in Manage ▸ Fields.", G_EXPR),
    "calc_types": ("The calculation's shape converts, but its fields are not of the kinds it reads or gives.",
                   "Set up the calculation in Manage ▸ Fields, where the lists show what fits.", G_EXPR),
    "calc_loop": ("These calculations read each other in a loop.", "Set them up again in Manage ▸ Fields.", G_EXPR),
    "relevant": ("The show-when rule is not one condition on a picklist, yes/no or text field.",
                 "The field is always shown; set a rule in the map's Form tab if one condition will do.", G_EXPR),
    "relevant_multi": ("The rule reads a multiple-choice question, which Talus keeps as text.",
                       "The field is always shown; use a picklist field if one answer is enough.", G_EXPR),
    "relevant_both": ("The field and its group both have a show-when rule; Talus keeps one rule per field.",
                      "The field's own rule is kept; check it in the map's Form tab.", G_EXPR),
    "required_expr": ("The required-when rule is not one condition on a picklist, yes/no or text field.",
                      "The field is not required; set a rule in the map's Form tab if one condition will do.",
                      G_EXPR),
    "required_hidden": ("The field is required only while shown, and its show-when rule did not convert.",
                        "The field is shown and not required; set the rules again in the map's Form tab.", G_EXPR),
    "required_mismatch": ("Talus needs required-when to be the same condition as show-when.",
                          "The show-when rule is kept and the field is required whenever it shows.", G_EXPR),
    "constraint": ("The constraint is not a plain range, a length or a pattern.",
                   "Set limits in Manage ▸ Fields if a range, length or pattern will do.", G_EXPR),
    "pattern_many": ("The form has more different patterns than one import checks (200).",
                     "The field is made without its pattern; set it in Manage ▸ Fields.", G_EXPR),
    "default_expr": ("The default is worked out from other answers; a Talus default is a fixed value, today, now or "
                     "the person's name.", "Use a calculation in Manage ▸ Fields instead.", G_EXPR),
    "default_value": ("The default is not a value this field can hold.", "Set a default in Manage ▸ Fields.",
                      G_EXPR),
    "choice_filter": ("The choice filter is not the cascading-list shape (a choices column equal to an earlier "
                      "picklist answer).", "Set up dependent choices in Manage ▸ Fields if a parent picklist will "
                      "do.", G_CHOICES),
    "stored_full": ("The defaults, calculations and dependent choices of one import may come to 8 MB as stored, and "
                    "this one would pass that.", "The field is made without it; set it up in Manage ▸ Fields.",
                    G_EXPR),
    "choices_full": ("Dependent choices are stored again on every field that uses them, and with the defaults and "
                     "calculations of one import they may come to 8 MB; this field's would pass that.",
                     "The field is made with its whole list; set up its dependent choices in Manage ▸ Fields.",
                     G_CHOICES),
    "instance_name": ("The record name is built from several answers; Talus names a record by one field.",
                      "Pick the display field in the layer's settings, or add a joined-text calculation.", G_EXPR),
    "too_long": ("The expression is longer than the importer reads.", "Set the rule up by hand in Talus.", G_EXPR),
    "expr_many": ("The form's expressions come to more than one import reads (two million characters in all).",
                  "Set the rule up by hand in Talus.", G_EXPR),
    "unreadable": ("The expression could not be read.", "Check it in the form; set the rule up by hand in Talus.",
                   G_EXPR),
    # choices
    "choice_dup": ("This code is already in the list; a picklist holds each code once.",
                   "The first one is kept; rename the duplicate in the form if both are needed.", G_CHOICES),
    "choice_bad": ("The choice has no name, a name longer than 100 characters, or a name holding a character that "
                   "cannot be shown (a control character).",
                   "Fix the choice in the form, or add it on the Domains page.", G_CHOICES),
    "list_missing": ("The question's list is not on the choices sheet.",
                     "The field is made as text; add the list on the Domains page and change the field.", G_CHOICES),
    "too_many_lists": ("An import makes at most 100 picklists.", "Make the rest on the Domains page.", G_CHOICES),
    "list_too_long": ("A picklist made by an import holds at most 2,000 choices.",
                      "Add the rest on the Domains page.", G_CHOICES),
    # changed on the way
    "multi": ("Talus has no multiple-choice field, so the chosen codes are kept as text, separated by spaces.",
              "Use a picklist field if one answer is enough, or a related table for several.", G_CHANGED),
    "time": ("Talus has no time-of-day field, so the time is kept as text (HH:MM).",
             "Use a date-and-time field if the date matters too.", G_CHANGED),
    "start_end": ("Filled with the time the record is first saved, not when the form was opened or closed.",
                  "Nothing to do; Talus also records when each record was made and changed.", G_CHANGED),
    "username": ("Filled with the person's name as Talus shows it, not their username.",
                 "Nothing to do; Talus also records who made and changed each record.", G_CHANGED),
    "image": ("Photos are attachments to the record in Talus; the form asks for a photo once, not per question.",
              "Nothing to do; attachments are turned on for the layer.", G_CHANGED),
    "group_flat": ("Talus groups do not nest, so this group's questions join the group around it.",
                   "Rename or split groups in the map's Form tab.", G_CHANGED),
    "group_relevant": ("The group's show-when rule is copied onto each of its questions.",
                       "Nothing to do; check the rules in the map's Form tab.", G_CHANGED),
    "renamed": ("The name is one Talus keeps for its own columns, or is already taken, so the field has another key.",
                "Nothing to do; the label is unchanged.", G_CHANGED),
    "or_other": ("The Other choice is added to the list; the text box for what Other is, is not.",
                 "Add a text field for it in Manage ▸ Fields if you need it.", G_CHANGED),
    "range_type": ("The range question becomes a number field with its least and greatest values.",
                   "Nothing to do.", G_CHANGED),
}

_GEO = {"geopoint": "point", "geotrace": "line", "geoshape": "polygon"}
_METADATA = {"deviceid", "subscriberid", "simserial", "phonenumber", "email", "audit", "imei", "start-geopoint",
             "background-audio", "background-geopoint", "xml-external", "csv-external"}
_MEDIA = {"audio", "video", "file", "background-audio"}
_ESRI_TYPES = {
    "esrifieldtypestring": ("text", None), "esrifieldtypeinteger": ("number", "long_integer"),
    "esrifieldtypesmallinteger": ("number", "short_integer"), "esrifieldtypebiginteger": ("number", "double"),
    "esrifieldtypedouble": ("number", "double"), "esrifieldtypesingle": ("number", "float"),
    "esrifieldtypedate": ("datetime", None), "esrifieldtypedateonly": ("date", None),
    "esrifieldtypeguid": ("text", None), "esrifieldtypetimeonly": ("text", None),
}
# Columns Talus has no place for: said once in the summary, not on every row.
_NOT_CARRIED = ("hint", "guidance_hint", "appearance", "required_message", "constraint_message", "image", "audio",
                "video", "big-image", "body::accuracythreshold", "parameters")
_TAG_RE = re.compile(r"<[^>]{0,200}>")
_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@dataclass
class Entry:
    sheet: str
    row: int
    name: str
    outcome: str                 # converted | changed | not_converted
    became: str = ""
    code: str | None = None

    def as_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"sheet": self.sheet, "row": self.row, "name": self.name[:63], "outcome": self.outcome,
                             "became": self.became}
        if self.code:
            reason, instead, guide = REASONS[self.code]
            d.update(reason=reason, instead=instead, guide=guide)
        return d


@dataclass
class FieldPlan:
    key: str
    label: str
    data_type: str
    row: int
    name: str
    subtype: str | None = None
    list_name: str | None = None
    multi: bool = False
    required: bool = False
    default_value: Any = None
    default_kind: str = "constant"
    constraints: dict | None = None
    calc: dict | None = None
    calc_mode: str | None = None
    parent_key: str | None = None
    contingent: dict[str, list[str]] | None = None
    rules: dict[str, Any] = dc_field(default_factory=dict)
    group: str | None = None
    raw: dict[str, str] = dc_field(default_factory=dict)
    group_relevant: tuple[str, int, str] | None = None   # (expression, group row, group name)
    is_calculate: bool = False
    system: bool = False                                 # parent_id of a repeat's table


@dataclass
class FormPlan:
    title: str
    geom_type: str                                       # point | line | polygon | none
    fields: list[FieldPlan] = dc_field(default_factory=list)
    groups: list[str] = dc_field(default_factory=list)   # titles, in order
    photo: bool = False
    display_field: str | None = None
    location_name: str | None = None                     # the question that is the layer's location
    names: dict[str, str] = dc_field(default_factory=dict)   # the form's question name -> field key
    repeat_name: str | None = None
    repeat_label: str | None = None                      # the relate's name
    row: int = 0
    form: dict[str, Any] = dc_field(default_factory=dict)    # the checked form document
    index: dict[str, FieldPlan] = dc_field(default_factory=dict, repr=False)   # its fields by key, kept as added

    def add(self, fp: FieldPlan) -> None:
        self.fields.append(fp)
        self.index[fp.key] = fp

    def by_key(self) -> dict[str, FieldPlan]:
        return {f.key: f for f in self.fields}


@dataclass
class Plan:
    title: str
    layer: FormPlan
    tables: list[FormPlan]
    lists: dict[str, list[tuple[str, str]]]               # used lists only: list name -> [(code, label)]
    entries: list[Entry]
    not_carried: list[str]

    def summary(self) -> dict[str, Any]:
        forms = [self.layer, *self.tables]
        return {
            "title": self.title,
            "geomType": self.layer.geom_type,
            "fields": sum(1 for f in self.layer.fields if not f.system),
            "lists": len(self.lists),
            "calculations": sum(1 for fp in forms for f in fp.fields if f.calc),
            "rules": sum(1 for fp in forms for f in fp.fields if f.rules.get("visibleIf") or f.rules.get("requiredIf")),
            "tables": [{"name": t.title, "fields": sum(1 for f in t.fields if not f.system)} for t in self.tables],
            "photo": self.layer.photo,
            "notCarried": self.not_carried,                    # at most one name a column, 63 characters of each
            "counts": {k: sum(1 for e in self.entries if e.outcome == k) for k in ("converted", "changed",
                                                                                    "not_converted")},
        }

    def report(self) -> dict[str, Any]:
        rows = sorted(self.entries, key=lambda e: ({"settings": 0, "survey": 1, "choices": 2}.get(e.sheet, 3), e.row))
        return {"summary": self.summary(), "entries": [e.as_dict() for e in rows[:MAX_REPORT]],
                "more": max(0, len(rows) - MAX_REPORT)}


# --- reading the sheets --------------------------------------------------------------------------------------------

_LONG_RUN = re.compile(r"(?:(?<=>)|^)[^>]{202,}")
_CONTROLS = {**dict.fromkeys(range(0x20)), 0x7F: None}


def _strip_tags(text: str) -> str:
    """`_TAG_RE.sub("", text)`, character for character, in time that grows with the text and not with the text
    times two hundred.

    The pattern takes a "<", up to 200 characters that are not ">", and a ">". At a "<" with no ">" in the next 201
    characters it reads those 201 and gives up, and does so again at the next "<": a label of ten thousand "<" costs
    two million steps and keeps all of them. So the stretches where no "<" can start a tag are found first, in one
    pass, and copied as they are; the pattern is run only between them, where every "<" it meets does start one.
    Such a stretch is everything after the last ">", and in any run of 202 or more characters with no ">" in it, all
    but its last 201. No tag crosses into a stretch: a tag ends at the first ">" after its "<", and a run starts
    just after a ">" (or at the start of the text).
    """
    end = text.rfind(">") + 1
    if not end or "<" not in text:
        return text
    out: list[str] = []
    pos = 0
    for m in _LONG_RUN.finditer(text, 0, end):
        start, stop = m.span()                  # text[stop] is the ">" that ends the run
        out.append(_TAG_RE.sub("", text[pos:start]))
        out.append(text[start:stop - 201])
        pos = stop - 201
    out.append(_TAG_RE.sub("", text[pos:end]))
    out.append(text[end:])
    return "".join(out)


def _clean_label(text: str, fallback: str) -> str:
    t = _strip_tags(text or "")
    t = " ".join(t.replace("\xa0", " ").split())
    t = t.translate(_CONTROLS)
    return (t or fallback)[:200] or fallback[:200]


def _header(rows: list[tuple[int, list[str]]]) -> tuple[dict[str, int], list[tuple[int, list[str]]]]:
    if not rows:
        return {}, []
    cols: dict[str, int] = {}
    for i, h in enumerate(rows[0][1]):
        k = " ".join(h.strip().lower().split())
        if k and k not in cols:
            cols[k] = i
    return cols, rows[1:]


def _cell(row: list[str], cols: dict[str, int], name: str) -> str:
    i = cols.get(name)
    return row[i].strip() if i is not None and i < len(row) else ""


def _label_col(cols: dict[str, int], language: str) -> str | None:
    if language and f"label::{language.lower()}" in cols:
        return f"label::{language.lower()}"
    if "label" in cols:
        return "label"
    return next((c for c in cols if c.startswith("label::")), None)


def _has_control(text: str) -> bool:
    """Whether the text holds a control character: U+0000 to U+001F, or U+007F to U+009F (DEL and the second control
    block, which look like nothing on screen). A pick list's codes may hold none; the database refuses them all, so
    all are refused here, where the row can be reported."""
    return any(ord(c) < 0x20 or 0x7F <= ord(c) <= 0x9F for c in text)


def _is_yes(v: str) -> bool:
    return v.strip().lower() in ("yes", "true", "true()", "1", "y")


def _is_no(v: str) -> bool:
    return v.strip().lower() in ("", "no", "false", "false()", "0", "n")


# --- the converter -------------------------------------------------------------------------------------------------

class _Converter:
    def __init__(self, sheets: dict[str, list[tuple[int, list[str]]]], layer_name: str | None):
        self.entries: list[Entry] = []
        self.settings = self._settings(sheets.get("settings", []))
        self.language = self.settings.get("default_language", "")
        self.title = _clean_label(layer_name or self.settings.get("form_title", ""), "Imported form")[:120]
        self._choice_columns: frozenset[str] = frozenset()     # the choices columns a choice filter may name
        self.choices = self._choices(sheets.get("choices", []))
        self._list_names = {name: name for name in self.choices}
        self._code_sets: dict[str, frozenset[str]] = {}         # a list's codes, made once (see _codes)
        self._filters: dict[tuple[str, str, str], tuple[dict[str, list[str]], int] | None] = {}
        self._stored = 0                                        # bytes of what the fields will store, so far
        self._parsed: dict[str, X.Node | str] = {}              # an expression's tree, or why it has none
        self._parsed_chars = 0                                  # of the expressions whose trees are kept
        self._parse_room = MAX_EXPRESSION_CHARS
        self.survey_cols, self.survey = _header(sheets.get("survey", []))
        self.layer = FormPlan(title=self.title, geom_type="none")
        self.tables: list[FormPlan] = []
        self.used_lists: set[str] = set()
        self.not_carried: list[str] = []
        self._rows_of: dict[int, list[int]] = {}

    def _codes(self, list_name: str | None) -> frozenset[str] | None:
        """The codes of a list, as one set shared by every field on the list and every check that asks. It is made
        when first asked for, which is after the lists have been cut to their cap and given their Other choice
        (`settle_lists`, which also forgets any set made before)."""
        if not list_name:
            return None
        got = self._code_sets.get(list_name)
        if got is None:
            got = self._code_sets[list_name] = frozenset(c for c, *_ in self.choices.get(list_name, ()))
        return got

    def _parse(self, text: str) -> X.Node:
        """`X.parse`, once for each different expression: a rule written on every question of a block is read once
        and its tree shared (nothing changes a tree). Every use counts against the import's cap; an expression past
        the cap is not read, and raises as one that could not be read does, with "too many". A tree is some twenty
        times the size of its text, so trees are kept for the first _KEPT_TREE_CHARS of different expressions (more
        than a real form has) and after that an expression is read each time it is met."""
        size = min(len(text), X.MAX_CHARS)      # one longer than that is turned away without being read
        if size > self._parse_room:
            raise X.ExprError("too many")
        self._parse_room -= size
        got = self._parsed.get(text)
        if got is None:
            try:
                got = X.parse(text)
            except X.ExprError as exc:
                got = str(exc)
            if self._parsed_chars < _KEPT_TREE_CHARS:
                self._parsed_chars += size
                self._parsed[text] = got
        if isinstance(got, str):
            raise X.ExprError(got)
        return got

    def _room_for(self, size: int) -> bool:
        """Whether `size` more bytes of what fields store fit under the import's cap; if so they are counted."""
        if self._stored + size > MAX_STORED_BYTES:
            return False
        self._stored += size
        return True

    def add(self, row: int, name: str, outcome: str, became: str = "", code: str | None = None,
            sheet: str = "survey") -> None:
        # The report shows 63 characters of a name; no more is kept. A row with no name is named by its type or its
        # label, which may be ten thousand characters, and there is an entry for every row.
        self.entries.append(Entry(sheet, row, name[:63], outcome, became, code))

    # settings and choices
    def _settings(self, rows: list[tuple[int, list[str]]]) -> dict[str, str]:
        cols, body = _header(rows)
        if not body:
            return {}
        first = body[0][1]
        out = {k: (first[i].strip() if i < len(first) else "") for k, i in cols.items()}
        self.settings_row = body[0][0]
        return out

    def _choices(self, rows: list[tuple[int, list[str]]]) -> dict[str, list[tuple[str, str, list[str], int]]]:
        """The lists of the choices sheet: for each choice its code, its label, its row of the sheet and that row's
        number. The row is the sheet's own (nothing is copied from it): a choice filter reads one column of it,
        when a question has one."""
        cols, body = _header(rows)
        self.choice_cols = cols
        lists: dict[str, list[tuple[str, str, list[str], int]]] = {}
        if "list_name" not in cols and "list name" not in cols:
            return lists
        lcol = "list_name" if "list_name" in cols else "list name"
        label_col = _label_col(cols, self.language)
        self._choice_columns = frozenset(
            c for c in cols if c not in (lcol, "name", label_col) and not c.startswith(("label", "media", "image")))
        seen: dict[str, set[str]] = {}
        for rnum, row in body:
            lname = _cell(row, cols, lcol)
            if not lname:
                continue
            code = _cell(row, cols, "name")
            if not code or len(code) > 100 or _has_control(code):
                self.add(rnum, code or lname, "not_converted", code="choice_bad", sheet="choices")
                continue
            if code in seen.setdefault(lname, set()):
                self.add(rnum, code, "not_converted", code="choice_dup", sheet="choices")
                continue
            seen[lname].add(code)
            label = _clean_label(_cell(row, cols, label_col) if label_col else "", code)
            lists.setdefault(lname, []).append((code, label, row, rnum))
        return lists

    # keys
    def _key(self, form: FormPlan, name: str) -> tuple[str, bool]:
        name = name[:100]       # a key is 63 characters, made one for one from the name's first; the rest is not read
        key = _sanitize_key(name)
        renamed = key != _slugify_key(name)
        if key in _RESERVED_KEYS:
            key = (key + "_field")[:63]
            renamed = True
        taken = form.index          # the form's fields by key, as they stand
        base, n = key, 2
        while key in taken:
            suffix = f"_{n}"
            key = base[:63 - len(suffix)] + suffix
            n += 1
            renamed = True
        return key, renamed

    # the survey sheet, first pass: the shape of things
    def walk(self) -> None:
        cols = self.survey_cols
        if "type" not in cols or "name" not in cols:
            raise ValueError("The survey sheet needs a type column and a name column.")
        label_col = _label_col(cols, self.language)
        # A column's name is the form author's and may be ten thousand characters; the report lists 63 of them, as
        # it shows 63 of a row's name. There is at most one name a column, so at most MAX_COLUMNS of them.
        listed: set[str] = set()
        for c in _NOT_CARRIED:
            if c in cols and any(_cell(r, cols, c) for _, r in self.survey):
                listed.add(c)
                self.not_carried.append(c[:63])
        for c in cols:
            if (c.startswith(("hint::", "media::", "body::", "guidance_hint::")) or
                    (c.startswith("label::") and c != label_col)) and c not in listed:
                if any(_cell(r, cols, c) for _, r in self.survey):
                    listed.add(c)
                    self.not_carried.append(c[:63])

        # the stack: ("group" | "repeat", title, form, skip-code, relevant, row, name, flattened)
        stack: list[dict[str, Any]] = []

        def current_form() -> FormPlan:
            for ctx in reversed(stack):
                if ctx["kind"] == "repeat":
                    return ctx["form"]
            return self.layer

        def skip_code() -> str | None:
            for ctx in reversed(stack):
                if ctx.get("skip"):
                    return ctx["skip"]
            return None

        def group_title(form: FormPlan) -> str | None:
            for ctx in stack:
                if ctx["kind"] == "group" and ctx["form"] is form:
                    return ctx["title"]
            return None

        def group_relevant(form: FormPlan) -> tuple[str, int, str] | None:
            for ctx in reversed(stack):
                if ctx["kind"] == "repeat":
                    return None
                if ctx["kind"] == "group" and ctx["relevant"]:
                    return (ctx["relevant"], ctx["row"], ctx["name"])
            return None

        for rnum, row in self.survey:
            raw_type = " ".join(_cell(row, cols, "type").split())
            if not raw_type:
                continue
            t = raw_type.lower()
            name = _cell(row, cols, "name")
            label = _clean_label(_cell(row, cols, label_col) if label_col else "", name)
            norm = t.replace("_", " ") if t.startswith(("begin", "end")) else t

            if norm in ("end group", "end repeat"):
                want = norm.split()[1]
                while stack and stack[-1]["kind"] != want:
                    stack.pop()
                if stack:
                    stack.pop()
                continue

            skipping = skip_code()
            if norm == "begin group":
                form = current_form()
                if skipping:
                    self.add(rnum, name or label, "not_converted", code=skipping)
                    stack.append({"kind": "group", "skip": skipping, "form": form, "title": label, "relevant": "",
                                  "row": rnum, "name": name})
                    continue
                outer = group_title(form)
                rel = _cell(row, cols, "relevant")
                stack.append({"kind": "group", "form": form, "title": outer or label, "relevant": rel,
                              "row": rnum, "name": name or label})
                self._rows_of.setdefault(id(form), []).append(rnum)
                if outer:
                    self.add(rnum, name or label, "changed", f"Joins group '{outer}'", "group_flat")
                else:
                    if label not in form.groups:
                        form.groups.append(label)
                    self.add(rnum, name or label, "converted", f"Group '{label}'")
                continue

            if norm == "begin repeat":
                code = skipping
                if code is None and any(ctx["kind"] == "repeat" for ctx in stack):
                    code = "repeat_nested"
                if code is None and len(self.tables) >= MAX_REPEATS:
                    code = "too_many_repeats"
                if code is not None:
                    self.add(rnum, name or label, "not_converted", code=code)
                    stack.append({"kind": "repeat", "skip": code, "form": self.layer, "title": label,
                                  "relevant": "", "row": rnum, "name": name})
                    continue
                table = FormPlan(title=_clean_label(f"{self.title}: {label}", label)[:120], geom_type="none",
                                 repeat_name=name or label, repeat_label=label, row=rnum)
                pk = FieldPlan(key="parent_id", label="Parent record", data_type="text", row=rnum, name="parent_id",
                               system=True)
                table.add(pk)
                self.tables.append(table)
                self._rows_of[id(table)] = [rnum]
                stack.append({"kind": "repeat", "form": table, "title": label, "relevant": "", "row": rnum,
                              "name": name or label})
                self.add(rnum, name or label, "converted", f"Table '{table.title}', related to the layer")
                if _cell(row, cols, "repeat_count"):
                    self.add(rnum, name or label, "not_converted", "repeat_count", "repeat_count")
                if _cell(row, cols, "relevant"):
                    self.add(rnum, name or label, "not_converted", "relevant", "repeat_relevant")
                continue

            if skipping:
                self.add(rnum, name or label, "not_converted", code=skipping)
                continue
            self._rows_of.setdefault(id(current_form()), []).append(rnum)
            self._question(rnum, row, t, name, label, current_form(), group_title(current_form()),
                           group_relevant(current_form()))

        if self.layer.geom_type == "none" and self.tables:
            # a relate starts from a layer with locations: every row of every repeat is reported instead
            for tb in self.tables:
                rows = set(self._rows_of.get(id(tb), []))
                names = {e.row: e.name for e in self.entries if e.sheet == "survey" and e.row in rows}
                self.entries = [e for e in self.entries if not (e.sheet == "survey" and e.row in rows)]
                for r in sorted(names):
                    self.add(r, names[r], "not_converted", code="repeat_no_location")
            self.tables = []

    def _question(self, rnum: int, row: list[str], t: str, name: str, label: str, form: FormPlan,
                  gtitle: str | None, grel: tuple[str, int, str] | None) -> None:
        cols = self.survey_cols
        if not name:
            self.add(rnum, label or t, "not_converted", code="no_name")
            return
        esri = _cell(row, cols, "bind::esri:fieldtype").lower()
        if esri == "null":
            self.add(rnum, name, "not_converted", code="esri_null")
            return
        parts = t.split()
        base = parts[0]
        changed: str | None = None
        dtype: str | None = None
        subtype: str | None = None
        list_name: str | None = None
        multi = False
        default_kind = "constant"
        became = ""
        is_calc = False

        if base in _GEO:
            if form is not self.layer:
                self.add(rnum, name, "not_converted", code="location_in_repeat")
            elif self.layer.location_name is not None:
                self.add(rnum, name, "not_converted", code="second_location")
            else:
                self.layer.geom_type = _GEO[base]
                self.layer.location_name = name
                kind = {"point": "points", "line": "lines", "polygon": "polygons"}[_GEO[base]]
                self.add(rnum, name, "converted", f"The layer's location ({kind})")
            return
        if base == "note":
            self.add(rnum, name, "not_converted", code="note")
            return
        if base in ("image", "signature"):
            form.photo = True
            self.add(rnum, name, "changed", "The form's photo prompt; attachments turned on", "image")
            return
        if base in _MEDIA:
            self.add(rnum, name, "not_converted", code="media")
            return
        if base in _METADATA:
            self.add(rnum, name, "not_converted", code="metadata")
            return
        if base == "rank":
            self.add(rnum, name, "not_converted", code="rank")
            return
        if base in ("select_one_from_file", "select_multiple_from_file"):
            self.add(rnum, name, "not_converted", code="from_file")
            return

        if base in ("text", "barcode", "hidden", "string"):
            dtype, became = "text", "Text field"
        elif base in ("integer", "int"):
            dtype, subtype, became = "number", "long_integer", "Number field (whole numbers)"
        elif base == "decimal":
            dtype, subtype, became = "number", "double", "Number field"
        elif base == "date":
            dtype, became = "date", "Date field"
        elif base in ("datetime",):
            dtype, became = "datetime", "Date-and-time field"
        elif base == "time":
            dtype, became, changed = "text", "Text field (HH:MM)", "time"
        elif base == "acknowledge":
            dtype, became = "boolean", "Yes/no field"
        elif base == "range":
            dtype, subtype, became, changed = "number", "double", "Number field with least and greatest values", \
                "range_type"
        elif base in ("start", "end"):
            dtype, default_kind, became, changed = "datetime", "now", "Date-and-time field, filled with now", \
                "start_end"
        elif base == "today":
            dtype, default_kind, became = "date", "today", "Date field, filled with today"
        elif base == "username":
            dtype, default_kind, became, changed = "text", "current_user", "Text field, filled with the person's " \
                "name", "username"
        elif base == "calculate":
            dtype, became, is_calc = "text", "Field", True
        elif base in ("select_one", "select1", "select_multiple"):
            if len(parts) < 2:
                self.add(rnum, name, "not_converted", code="unknown_type")
                return
            # the list's name as the choices sheet holds it: one text for every question that uses the list, where
            # the piece cut from this row's type is a text of its own
            lname = self._list_names.get(parts[1], parts[1])
            or_other = len(parts) > 2 and parts[2] == "or_other"
            if base == "select_multiple":
                dtype, multi, became, changed = "text", True, "Text field holding the chosen codes", "multi"
            elif lname not in self.choices:
                dtype, became = "text", "Text field"
                self.add(rnum, name, "not_converted", "its list", "list_missing")
            else:
                dtype, list_name, became = "coded", lname, f"Picklist field (list {lname[:63]})"
                if or_other:
                    self.add(rnum, name, "changed", "An Other choice in the list", "or_other")
        else:
            self.add(rnum, name, "not_converted", code="unknown_type")
            return

        if esri in _ESRI_TYPES and dtype not in ("coded",) and not multi and base not in ("start", "end", "today",
                                                                                          "username"):
            et, es = _ESRI_TYPES[esri]
            if (et, es) != (dtype, subtype):
                dtype, subtype = et, es
                became = {"text": "Text field", "number": "Number field", "date": "Date field",
                          "datetime": "Date-and-time field"}[et] + " (its type from bind::esri:fieldType)"
        elif is_calc:
            bt = _cell(row, cols, "bind::type").lower()
            if bt in ("int", "integer"):
                dtype, subtype = "number", "long_integer"
            elif bt == "decimal":
                dtype, subtype = "number", "double"
            elif bt == "date":
                dtype = "date"

        live = [f for f in form.fields if not f.system]
        if len(live) >= MAX_FIELDS:
            self.add(rnum, name, "not_converted", code="too_many_fields")
            return
        key, renamed = self._key(form, name)
        fp = FieldPlan(key=key, label=label, data_type=dtype, row=rnum, name=name, subtype=subtype,
                       list_name=list_name, multi=multi, default_kind=default_kind, group=gtitle,
                       is_calculate=is_calc, group_relevant=grel,
                       raw={c: _cell(row, cols, c) for c in ("relevant", "required", "constraint", "calculation",
                                                             "default", "readonly", "choice_filter", "parameters",
                                                             "bind::esri:fieldlength")})
        if list_name:
            self.used_lists.add(list_name)
            if len(parts) > 2 and parts[2] == "or_other":
                fp.raw["or_other"] = "yes"
        form.add(fp)
        form.names[name] = key
        if renamed:
            self.add(rnum, name, "changed", f"{became}, key {key}", "renamed")
        elif changed:
            self.add(rnum, name, "changed", became, changed)
        elif not is_calc:
            self.add(rnum, name, "converted", became)
        fp.raw["_became"] = became

    # second pass: expressions and the rest of each row
    def finish(self) -> None:
        for form in [self.layer, *self.tables]:
            # What the calculation checks know of the form's fields: built once, and one entry made again after a
            # field's own calculation is read, which is the only thing that changes it (its type, its list, whether
            # it is calculated and from what).
            facts = self._calc_facts(form)
            for fp in form.fields:
                if fp.system:
                    continue
                self._calculation(form, fp, facts)
                facts[fp.key] = self._calc_fact(fp)
            # The same for what the form's rules are checked against: a field's entry is made again when its limits
            # are known and again when it is known whether it is required. A rule on a later field sees the earlier
            # fields as they ended up and the later ones as they stand, which is what it saw when all of this was
            # built afresh for every rule.
            form_facts = {f.key: self._form_fact(f) for f in form.fields}
            for fp in form.fields:
                if fp.system:
                    continue
                self._default(fp)
                self._constraint(fp)
                form_facts[fp.key] = self._form_fact(fp)
                self._rules(form, fp, form_facts)
                form_facts[fp.key] = self._form_fact(fp)
                self._choice_filter(form, fp)
            self._ranks(form)
            self._form_document(form, form_facts)
        name_expr = self.settings.get("instance_name", "")
        if name_expr:
            try:
                node = self._parse(name_expr)
            except X.ExprError:
                node = None
            key = self.layer.names.get(node[1]) if node is not None and node[0] == "ref" else None
            if key:
                self.layer.display_field = key
                self.add(getattr(self, "settings_row", 2), "instance_name", "converted", f"The display field ({key})",
                         sheet="settings")
            else:
                self.add(getattr(self, "settings_row", 2), "instance_name", "not_converted", code="instance_name",
                         sheet="settings")

    def settle_lists(self) -> dict[str, list[tuple[str, str]]]:
        """The pick lists the import will make, as they will be stored: only those a question uses, at most
        MAX_LISTS of them, each cut to MAX_LIST_VALUES and given an Other choice where a question asks for one. The
        converter's own copy of each list is made to match, so that everything read after this is checked against
        what will exist."""
        lists = {name: [(code, label) for code, label, *_ in self.choices[name]] for name in sorted(self.used_lists)}
        forms = [self.layer, *self.tables]
        if len(lists) > MAX_LISTS:
            keep = dict(list(lists.items())[:MAX_LISTS])
            for form in forms:
                for f in form.fields:
                    if f.list_name and f.list_name not in keep:
                        f.data_type, f.list_name = "text", None
                        self.add(f.row, f.name, "not_converted", "picklist", "too_many_lists")
            lists = keep
        for name, values in list(lists.items()):
            if len(values) > MAX_LIST_VALUES:
                lists[name] = values[:MAX_LIST_VALUES]
                self.add(self.choices[name][MAX_LIST_VALUES][3], name, "not_converted", code="list_too_long",
                         sheet="choices")
                # From here the list is what will be stored. Defaults, rules, calculated results and dependent
                # choices are checked against the converter's copy, so it is cut too: one that names a choice past
                # the cut is reported on its own row, not kept pointing at a choice that will not exist.
                self.choices[name] = self.choices[name][:MAX_LIST_VALUES]
        has_other: dict[str, bool] = {}         # asked once for a list, not once for each question on it
        for form in forms:
            for f in form.fields:
                name = f.list_name
                if not f.raw.get("or_other") or name not in lists:
                    continue
                if name not in has_other:
                    has_other[name] = any(code == "other" for code, _label in lists[name])
                if not has_other[name]:
                    has_other[name] = True
                    lists[name] = [*lists[name], ("other", "Other")]
                    self.choices[name].append(("other", "Other", [], 0))
        self._code_sets.clear()
        return lists

    def _ref(self, form: FormPlan, node: X.Node) -> FieldPlan | str:
        """The field a ${name} reads, or a reason code."""
        if node[0] != "ref":
            return "calc"
        key = form.names.get(node[1])
        if key is None:
            if form is not self.layer and node[1] in self.layer.names:
                return "outside_repeat"
            return "unknown"
        return form.index[key]

    def _calc_fact(self, f: FieldPlan) -> calc_config.FieldFacts:
        # Made without the model's own checking of each value: the values are the converter's, just built, and the
        # check would copy the list's codes for every field on the list.
        return calc_config.FieldFacts.model_construct(
            data_type=f.data_type, domain_id=f.list_name, codes=self._codes(f.list_name),
            has_default=False, calculated=f.calc is not None,
            calc_inputs=calc_config.inputs_of(f.calc) if f.calc else [])

    def _calc_facts(self, form: FormPlan) -> dict[str, calc_config.FieldFacts]:
        return {f.key: self._calc_fact(f) for f in form.fields}

    def _calculation(self, form: FormPlan, fp: FieldPlan, facts: dict[str, calc_config.FieldFacts]) -> None:
        text = fp.raw.get("calculation", "")
        if not text:
            if fp.is_calculate:
                self.add(fp.row, fp.name, "converted", f"{fp.raw.get('_became') or 'Field'} (no calculation)")
            return
        res = self._calc_shape(form, text)
        if isinstance(res, str):
            if fp.is_calculate:
                self.add(fp.row, fp.name, "not_converted",
                         f"{fp.raw.get('_became') or 'Text field'}, made without its calculation", res)
            else:
                self.add(fp.row, fp.name, "not_converted", "calculation", res)
            return
        calc, mode, result_type = res
        if calc.get("op") == "_default":
            token = calc["token"]
            if fp.is_calculate and fp.data_type == "text" and not fp.raw.get("bind::esri:fieldtype"):
                fp.data_type = "date" if token == "today" else "datetime"
            if (token == "today" and fp.data_type == "date") or (token == "now" and fp.data_type in ("datetime",
                                                                                                     "text")):
                fp.default_kind = token
                self.add(fp.row, fp.name, "converted",
                         f"{'Date' if token == 'today' else 'Date-and-time'} field, filled with {token}")
            else:
                self.add(fp.row, fp.name, "not_converted", "calculation", "calc_types")
            return
        if fp.is_calculate and fp.data_type == "text" and result_type and result_type != "text" \
                and not _cell_set(fp.raw, "bind::esri:fieldtype"):
            src = facts.get(calc.get("field", "")) if calc.get("op") == "copy" else None
            if result_type == "copy" and src is not None:
                fp.data_type = src.data_type
                fp.list_name = src.domain_id
                copied = form.index.get(calc["field"])
                fp.subtype = copied.subtype if copied is not None else None
            elif result_type != "copy":
                fp.data_type = result_type
                if result_type == "number":
                    fp.subtype = "double"
        if fp.data_type == "text" and calc.get("op") in ("value_map", "range"):
            calc = _results_as_text(calc)
        # The field as the check must see it: not yet calculated, of the type it has just been given. The caller
        # makes this entry again when the calculation has been read, whatever comes of it.
        facts[fp.key] = calc_config.FieldFacts.model_construct(
            data_type=fp.data_type, domain_id=fp.list_name, codes=self._codes(fp.list_name))
        try:
            stored = calc_config.validate_calc(calc, mode, fp.key, facts, geom_type=form.geom_type)
        except calc_config.CalcError:
            self.add(fp.row, fp.name, "not_converted", "calculation", "calc_types")
            return
        if not self._room_for(len(json.dumps(stored))):
            self.add(fp.row, fp.name, "not_converted", "calculation", "stored_full")
            return
        fp.calc, fp.calc_mode = stored, mode
        what = {"copy": "a copy of a field", "join": "joined text", "value_map": "a value map", "range": "ranges",
                "sum": "a sum", "difference": "a difference", "product": "a product", "times": "a field times a "
                "number", "round": "rounding", "point_x": "the location's X", "point_y": "the location's Y",
                "days_between": "days between two dates", "add_days": "a date plus days"}[stored["op"]]
        kind = {"text": "Text", "number": "Number", "date": "Date", "datetime": "Date-and-time", "coded": "Picklist",
                "boolean": "Yes/no"}[fp.data_type]
        mode_words = ", when the record is made" if mode == "on_create" else ""
        self.add(fp.row, fp.name, "converted", f"{kind} field, calculated: {what}{mode_words}")

    def _calc_shape(self, form: FormPlan, text: str) -> tuple[dict, str, str | None] | str:
        """(calculation, mode, the result's type or 'copy') or a reason code."""
        try:
            node = self._parse(text)
        except X.ExprError as exc:
            return _UNREAD.get(str(exc), "unreadable")
        mode = "always"
        if X.is_call(node, "once", 1):
            node, mode = node[2][0], "on_create"
        if X.is_call(node, "now", 0) or X.is_call(node, "today", 0):
            return {"op": "_default", "token": node[1]}, mode, None
        if _mentions(node, "pulldata") and not _is_geopoint_pull(node):
            return "calc_lookup"

        def field(n: X.Node) -> FieldPlan | None:
            r = self._ref(form, n)
            return r if isinstance(r, FieldPlan) else None

        def outside(n: X.Node) -> str | None:
            refs = _refs(n)
            for r in refs:
                got = self._ref(form, ("ref", r))
                if got == "outside_repeat":
                    return "outside_repeat"
            return None

        bad = outside(node)
        if bad:
            return bad
        if node[0] == "ref":
            f = field(node)
            return ({"op": "copy", "field": f.key}, mode, "copy") if f else "calc"
        # join
        if X.is_call(node, "concat") and 2 <= len(node[2]):
            args = node[2]
            refs = [a for a in args if a[0] == "ref"]
            seps = [a for a in args if a[0] != "ref"]
            alternating = all(args[i][0] == "ref" for i in range(0, len(args), 2))
            if seps and alternating and all(s[0] == "str" for s in seps) and len({s[1] for s in seps}) == 1 \
                    and len(refs) == len(seps) + 1:
                sep = seps[0][1]
            elif not seps:
                sep = ""
            else:
                return "calc"
            fs = [field(r) for r in refs]
            if any(f is None for f in fs) or not 2 <= len(fs) <= calc_config.MAX_JOIN:
                return "calc"
            return {"op": "join", "fields": [f.key for f in fs], "sep": sep}, mode, "text"
        if node[0] == "bin" and node[1] == "+":
            terms = X.flatten(node, "+")
            fs = [field(r) for r in terms]
            if all(fs) and 2 <= len(fs) <= calc_config.MAX_SUM:
                return {"op": "sum", "fields": [f.key for f in fs]}, mode, "number"
            # date plus days written without decimal-date-time
            return "calc"
        if node[0] == "bin" and node[1] == "-":
            a, b = node[2], node[3]
            if X.is_call(a, "decimal-date-time", 1) and X.is_call(b, "decimal-date-time", 1):
                fa, fb = field(a[2][0]), field(b[2][0])
                if fa and fb:
                    return {"op": "days_between", "fields": [fb.key, fa.key]}, mode, "number"
                return "calc"
            fa, fb = field(a), field(b)
            if fa and fb:
                return {"op": "difference", "fields": [fa.key, fb.key]}, mode, "number"
            return "calc"
        if node[0] == "bin" and node[1] == "*":
            a, b = node[2], node[3]
            fa, fb = field(a), field(b)
            if fa and fb:
                return {"op": "product", "fields": [fa.key, fb.key]}, mode, "number"
            num = X.number(b) if fa else X.number(a) if fb else None
            f = fa or fb
            if f is not None and num is not None and math.isfinite(num):
                return {"op": "times", "field": f.key, "by": num}, mode, "number"
            return "calc"
        if X.is_call(node, "round") and len(node[2]) in (1, 2):
            f = field(node[2][0])
            places = X.literal(node[2][1]) if len(node[2]) == 2 else 0
            if f and isinstance(places, int) and 0 <= places <= 6:
                return {"op": "round", "field": f.key, "places": places}, mode, "number"
            return "calc"
        if X.is_call(node, "date", 1):
            inner = node[2][0]
            if inner[0] == "bin" and inner[1] in ("+", "-"):
                a, b = inner[2], inner[3]
                if X.is_call(a, "decimal-date-time", 1):
                    a = a[2][0]
                f, days = field(a), X.literal(b)
                if f and isinstance(days, int) and not isinstance(days, bool):
                    return {"op": "add_days", "field": f.key, "days": days if inner[1] == "+" else -days}, mode, \
                        "date"
            return "calc"
        if _is_geopoint_pull(node) or X.is_call(node, "selected-at", 2):
            loc = node[2][1] if node[1] == "pulldata" else node[2][0]
            which = X.literal(node[2][2]) if node[1] == "pulldata" else X.literal(node[2][1])
            if form is not self.layer or self.layer.geom_type != "point" or loc[0] != "ref" \
                    or loc[1] != self.layer.location_name:
                return "calc"
            if which in ("x", "longitude", 1):
                return {"op": "point_x", "crs": "wgs84"}, mode, "number"
            if which in ("y", "latitude", 0):
                return {"op": "point_y", "crs": "wgs84"}, mode, "number"
            return "calc"
        if X.is_call(node, "if", 3):
            return self._if_shape(form, node, mode)
        return "calc"

    def _if_shape(self, form: FormPlan, node: X.Node, mode: str) -> tuple[dict, str, str] | str:
        """A chain of if(cond, literal, if(...)) on one field: a value map (equals) or ranges (at most)."""
        branches: list[tuple[X.Node, Any]] = []
        cur = node
        while X.is_call(cur, "if", 3):
            cond, then, other = cur[2]
            val = X.literal(then)
            if val is None and then != ("str", ""):
                return "calc"
            branches.append((cond, val))
            cur = other
        otherwise = X.literal(cur)
        if otherwise is None and cur != ("str", ""):
            return "calc"
        if len(branches) > calc_config.MAX_MAP:
            return "calc"
        key: str | None = None
        mapping: dict[str, Any] = {}
        ranges: list[dict[str, Any]] = []
        kind: str | None = None
        for cond, val in branches:
            if X.is_call(cond, "selected", 2):
                ref, lit = cond[2][0], cond[2][1]
                op = "="
            elif cond[0] == "bin" and cond[1] in ("=", "<=", "<"):
                ref, lit, op = cond[2], cond[3], cond[1]
            else:
                return "calc"
            f = self._ref(form, ref)
            if not isinstance(f, FieldPlan):
                return f if f == "outside_repeat" else "calc"
            if key is None:
                key = f.key
            elif key != f.key:
                return "calc"
            if op == "=":
                if kind == "range" or f.multi:
                    return "calc"
                kind = "map"
                v = X.literal(lit)
                if v is None:
                    return "calc"
                mapping.setdefault(str(v), "" if val == "" else val)
            else:
                if kind == "map" or f.data_type != "number":
                    return "calc"
                kind = "range"
                bound = X.number(lit)
                if bound is None:
                    return "calc"
                if op == "<":
                    if f.subtype not in ("long_integer", "short_integer") or not float(bound).is_integer():
                        return "calc"
                    bound -= 1
                ranges.append({"upTo": bound, "value": val})
        results = [v for v in (list(mapping.values()) + [r["value"] for r in ranges] + [otherwise])]
        clean = [None if v == "" else v for v in results]
        rtype = "number" if all(isinstance(v, (int, float)) or v is None for v in clean) and any(
            v is not None for v in clean) else "text"
        if rtype == "text":
            mapping = {k: (None if v == "" else str(v)) for k, v in mapping.items()}
            ranges = [{"upTo": r["upTo"], "value": None if r["value"] == "" else str(r["value"])} for r in ranges]
            otherwise = None if otherwise in ("", None) else str(otherwise)
        else:
            mapping = {k: (None if v == "" else v) for k, v in mapping.items()}
            ranges = [{"upTo": r["upTo"], "value": None if r["value"] == "" else r["value"]} for r in ranges]
            otherwise = None if otherwise == "" else otherwise
        if kind == "map":
            return {"op": "value_map", "field": key, "map": mapping, "otherwise": otherwise}, mode, rtype
        if kind == "range":
            return {"op": "range", "field": key, "ranges": ranges, "otherwise": otherwise}, mode, rtype
        return "calc"

    def _default(self, fp: FieldPlan) -> None:
        text = fp.raw.get("default", "")
        if not text or fp.calc is not None:
            return
        low = text.strip().lower()
        if low in ("today()", "now()"):
            token = low[:-2]
            if (token == "today" and fp.data_type == "date") or (token == "now" and fp.data_type in ("datetime",
                                                                                                     "text")):
                fp.default_kind, fp.default_value = token, None
                return
            self.add(fp.row, fp.name, "not_converted", "default", "default_value")
            return
        if "${" in text or "(" in text:
            self.add(fp.row, fp.name, "not_converted", "default", "default_expr")
            return
        if fp.default_kind != "constant":
            return
        value: Any = text
        if fp.data_type == "number":
            try:
                n = float(text)
                # "inf", "nan" and "1e999" read as numbers that are not finite: no field can hold one, nor can JSON
                value = None if not math.isfinite(n) else int(n) if n.is_integer() else n
            except ValueError:
                value = None
        elif fp.data_type == "boolean":
            value = True if _is_yes(text) or low == "ok" else False if _is_no(text) else None
        elif fp.data_type == "coded":
            value = text if text in (self._codes(fp.list_name) or ()) else None
        try:
            if value is None:
                raise ValueError
            value = _validate_default(fp.data_type, value)
        except ValueError:
            self.add(fp.row, fp.name, "not_converted", "default", "default_value")
            return
        if not self._room_for(len(json.dumps(value))):
            self.add(fp.row, fp.name, "not_converted", "default", "stored_full")
            return
        fp.default_value = value

    def _constraint(self, fp: FieldPlan) -> None:
        cons: dict[str, Any] = {}
        length = _whole_number(fp.raw.get("bind::esri:fieldlength", ""))
        if fp.data_type == "text" and length is not None and 0 < length <= 100_000:
            cons["maxLength"] = length
        params = fp.raw.get("parameters", "")
        if params and fp.data_type == "number":
            for part in params.split():
                k, _, v = part.partition("=")
                try:
                    if k == "start":
                        cons["min"] = _num(v)
                    elif k == "end":
                        cons["max"] = _num(v)
                except ValueError:
                    pass
            if "min" in cons and "max" in cons and cons["min"] > cons["max"]:
                cons["min"], cons["max"] = cons["max"], cons["min"]
        text = fp.raw.get("constraint", "")
        if text:
            got = self._constraint_shape(fp, text)
            if got is None or isinstance(got, str):
                self.add(fp.row, fp.name, "not_converted", "constraint", got or "constraint")
            else:
                for k, v in got.items():
                    if k == "maxLength" and "maxLength" in cons:
                        v = min(v, cons["maxLength"])
                    cons[k] = v
        if not cons:
            return
        try:
            fp.constraints = _validate_constraints(fp.data_type, cons)
        except ValueError:
            fp.constraints = None
            self.add(fp.row, fp.name, "not_converted", "constraint", "constraint")

    def _constraint_shape(self, fp: FieldPlan, text: str) -> dict[str, Any] | str | None:
        """The limits a constraint sets; or None when it is not one of the shapes Talus has; or a reason code when
        it was not read at all."""
        try:
            node = self._parse(text)
        except X.ExprError as exc:
            return "expr_many" if str(exc) == "too many" else None
        out: dict[str, Any] = {}
        integer = fp.subtype in ("long_integer", "short_integer")
        for part in X.flatten(node, "and"):
            if X.is_call(part, "regex", 2) and part[2][0] == ("self",) and part[2][1][0] == "str" \
                    and fp.data_type == "text" and "pattern" not in out:
                pat = part[2][1][1]
                # XLSForm's regex() finds the pattern anywhere unless it is anchored; Talus matches the whole value
                if not (pat.startswith("^") and pat.endswith("$")):
                    return None
                out["pattern"] = pat[1:-1]
                continue
            if part[0] != "bin" or part[1] not in ("<", "<=", ">", ">="):
                return None
            op, a, b = part[1], part[2], part[3]
            if a == ("self",):
                lhs, rhs = a, b
            elif b == ("self",):
                lhs, rhs = b, a
                op = {"<": ">", "<=": ">=", ">": "<", ">=": "<="}[op]
            elif X.is_call(a, "string-length", 1) and a[2][0] == ("self",) and fp.data_type == "text":
                n = X.literal(b)
                if not isinstance(n, int) or isinstance(n, bool):
                    return None
                if op in ("<", "<="):
                    out["maxLength"] = n - 1 if op == "<" else n
                else:
                    out["minLength"] = n + 1 if op == ">" else n
                continue
            else:
                return None
            if fp.data_type == "number":
                v = X.number(rhs)
                if v is None or not math.isfinite(v):
                    return None
                if op in ("<", ">"):
                    if not integer or not float(v).is_integer():
                        return None
                    v = v - 1 if op == "<" else v + 1
                val: Any = int(v) if float(v).is_integer() else v
            elif fp.data_type == "date":
                lit = rhs[2][0] if X.is_call(rhs, "date", 1) else rhs
                val = X.literal(lit)
                if not isinstance(val, str) or not _DAY_RE.fullmatch(val) or op in ("<", ">"):
                    return None
                try:
                    date.fromisoformat(val)
                except ValueError:
                    return None
            else:
                return None
            out["min" if op.startswith(">") else "max"] = val
        return out or None

    def _condition(self, form: FormPlan, text: str) -> dict[str, Any] | str:
        """One condition (f2's shape) from a show-when or required-when expression, or a reason code."""
        try:
            node = self._parse(text)
        except X.ExprError as exc:
            return _UNREAD.get(str(exc), "unreadable")
        if any(self._ref(form, ("ref", r)) == "outside_repeat" for r in _refs(node)):
            return "outside_repeat"
        parts = X.flatten(node, "or")
        key: str | None = None
        values: list[Any] = []
        empty: str | None = None
        for p in parts:
            if X.is_call(p, "selected", 2):
                ref, lit, op = p[2][0], p[2][1], "="
            elif p[0] == "bin" and p[1] in ("=", "!=") and p[2][0] == "ref":
                ref, lit, op = p[2], p[3], p[1]
            elif p[0] == "bin" and p[1] in ("=", "!=") and p[3][0] == "ref":
                ref, lit, op = p[3], p[2], p[1]
            elif p[0] == "bin" and p[1] in ("=", ">", "!=") and X.is_call(p[2], "string-length", 1) \
                    and X.literal(p[3]) == 0:
                ref, lit, op = p[2][2][0], ("str", ""), "=" if p[1] == "=" else "!="
            else:
                return "relevant"
            f = self._ref(form, ref)
            if not isinstance(f, FieldPlan):
                return "relevant"
            if f.multi:
                return "relevant_multi"
            if key is not None and key != f.key:
                return "relevant"
            key = f.key
            if X.is_call(lit, "true", 0) or X.is_call(lit, "false", 0):
                v: Any = lit[1] == "true"
            else:
                v = X.literal(lit)
            if v is None:
                return "relevant"
            if v == "":
                if len(parts) > 1:
                    return "relevant"
                empty = "isEmpty" if op == "=" else "notEmpty"
                continue
            if op != "=":
                return "relevant"
            if f.data_type == "boolean":
                if isinstance(v, str):
                    v = v.strip().lower() in ("ok", "yes", "true", "1")
            elif f.data_type in ("coded", "text"):
                v = str(v)
            else:
                return "relevant"
            values.append(v)
        if key is None:
            return "relevant"
        if empty:
            return {"field": key, empty: True}
        if len(values) == 1:
            return {"field": key, "eq": values[0]}
        if any(isinstance(v, bool) for v in values):
            return "relevant"
        return {"field": key, "in": list(dict.fromkeys(values))}

    def _rule_ok(self, fp: FieldPlan, rules: dict[str, Any], form_facts: dict[str, LayerFieldFacts]) -> bool:
        """Whether the form door's own check takes these rules for this field. The check is handed the two things a
        rule on one field can depend on: the field itself (as not required: whether it ends up required is what is
        being worked out) and the field its condition names. Handed every field of the form, it would read them all
        for every rule and answer the same."""
        facts = {fp.key: self._form_fact(fp, required=False)}
        for cond in (rules.get("visibleIf"), rules.get("requiredIf")):
            named = cond.get("field") if isinstance(cond, dict) else None
            if named in form_facts and named != fp.key:
                facts[named] = form_facts[named]
        try:
            validate_form_config({"version": 1, "fields": {fp.key: rules}}, facts)
            return True
        except FormConfigError:
            return False

    def _form_fact(self, f: FieldPlan, required: bool | None = None) -> LayerFieldFacts:
        # made without the model's own checking, as _calc_fact is and for the same reason
        return LayerFieldFacts.model_construct(
            data_type=f.data_type, constraints=f.constraints, required=f.required if required is None else required,
            domain_codes=self._codes(f.list_name))

    def _rules(self, form: FormPlan, fp: FieldPlan, form_facts: dict[str, LayerFieldFacts]) -> None:
        if _is_yes(fp.raw.get("readonly", "")) and fp.calc is None:
            fp.rules["readOnly"] = True
        visible: dict[str, Any] | None = None
        own = fp.raw.get("relevant", "")
        if own:
            got = self._condition(form, own)
            if isinstance(got, str):
                self.add(fp.row, fp.name, "not_converted", "show-when rule", got)
            elif self._rule_ok(fp, {"visibleIf": got}, form_facts):
                visible = got
            else:
                self.add(fp.row, fp.name, "not_converted", "show-when rule", "relevant")
            if fp.group_relevant:
                self.add(fp.row, fp.name, "changed", "Only the field's own show-when rule", "relevant_both")
        elif fp.group_relevant:
            gexpr, grow, gname = fp.group_relevant
            got = self._condition(form, gexpr)
            if isinstance(got, str) or not self._rule_ok(fp, {"visibleIf": got}, form_facts):
                self._group_note(grow, gname, False, got if isinstance(got, str) else "relevant")
            else:
                visible = got
                self._group_note(grow, gname, True, None)
        own_failed = bool(own) and visible is None
        req = fp.raw.get("required", "")
        required_when: dict[str, Any] | None = None
        static = False
        if _is_yes(req):
            static = True
        elif not _is_no(req):
            got = self._condition(form, req)
            if isinstance(got, str) or not self._rule_ok(fp, {"requiredIf": got}, form_facts):
                self.add(fp.row, fp.name, "not_converted", "required-when rule", "required_expr")
            else:
                required_when = got
        if visible is not None:
            fp.rules["visibleIf"] = visible
            if static:
                fp.rules["requiredIf"] = visible
            elif required_when is not None:
                if required_when != visible:
                    self.add(fp.row, fp.name, "changed", "Required whenever it shows", "required_mismatch")
                fp.rules["requiredIf"] = visible
        else:
            if static:
                hidden_by_group = fp.group_relevant is not None and not own
                if own_failed or hidden_by_group:
                    self.add(fp.row, fp.name, "changed", "Shown and not required", "required_hidden")
                else:
                    fp.required = True
            elif required_when is not None:
                fp.rules["requiredIf"] = required_when
        if fp.rules and not self._rule_ok(fp, fp.rules, form_facts):
            fp.rules = {k: v for k, v in fp.rules.items() if k == "readOnly"}

    def _group_note(self, grow: int, gname: str, ok: bool, code: str | None) -> None:
        mark = ("group", grow)
        done = getattr(self, "_noted", set())
        if mark in done:
            return
        done.add(mark)
        self._noted = done
        if ok:
            self.add(grow, gname, "changed", "Its show-when rule, on each of its fields", "group_relevant")
        else:
            self.add(grow, gname, "not_converted", "show-when rule", code or "relevant")

    def _choice_filter(self, form: FormPlan, fp: FieldPlan) -> None:
        text = fp.raw.get("choice_filter", "")
        if not text:
            return
        code = "choice_filter"
        try:
            node = self._parse(text)
        except X.ExprError as exc:
            node = None
            if str(exc) == "too many":
                code = "expr_many"
        ok = False
        if node is not None and node[0] == "bin" and node[1] == "=" and fp.list_name:
            a, b = node[2], node[3]
            col_node, ref = (a, b) if a[0] == "name" else (b, a)
            parent = self._ref(form, ref) if ref[0] == "ref" else None
            col = col_node[1].lower() if col_node[0] == "name" else None
            if isinstance(parent, FieldPlan) and parent.data_type == "coded" and parent.key != fp.key \
                    and col and parent.parent_key != fp.key:
                found = self._dependent_choices(parent.list_name or "", fp.list_name, col)
                if found is not None:
                    mapping, size = found
                    if not self._room_for(size):
                        self.add(fp.row, fp.name, "not_converted", "choice filter", "choices_full")
                        return
                    fp.parent_key, fp.contingent = parent.key, mapping
                    ok = True
        if not ok:
            self.add(fp.row, fp.name, "not_converted", "choice filter", code)

    def _dependent_choices(self, parent_list: str, child_list: str,
                           col: str) -> tuple[dict[str, list[str]], int] | None:
        """Which choices of the child list go with each choice of the parent list, by one column of the choices
        sheet, and the bytes that takes to store; or None when the column does not give that. It depends on the two
        lists and the column and on nothing of the field that asks, so it is worked out once: every field with the
        same filter on the same lists holds the same mapping (which nothing changes afterwards), where each used to
        walk both lists and build its own."""
        key = (parent_list, child_list, col)
        if key not in self._filters:
            found = None
            parents = self._codes(parent_list) or frozenset()
            mapping: dict[str, list[str]] = {}
            good = col in self._choice_columns      # a column a filter may not name holds nothing for it
            if good:
                for code, _label, row, _r in self.choices.get(child_list, []):
                    under = _cell(row, self.choice_cols, col)
                    if under not in parents:
                        good = False
                        break
                    mapping.setdefault(under, []).append(code)
            if good and mapping:
                try:
                    _validate_contingent_shape(child_list, mapping)     # the shape of the mapping; any name will do
                    found = (mapping, len(json.dumps(mapping)))
                except ValueError:
                    found = None
            self._filters[key] = found
        return self._filters[key]

    def _ranks(self, form: FormPlan) -> None:
        facts = self._calc_facts(form)
        try:
            ranks = calc_config.ranks(facts)
        except calc_config.CalcError:
            # every calculation of the form is taken back: its "calculated" entry goes and a loop entry is added.
            # The report is read through once for the form, not once for each of its calculations.
            rows = {f.row for f in form.fields if f.calc}
            self.entries = [e for e in self.entries if not (e.row in rows and "calculated" in e.became)]
            for f in form.fields:
                if f.calc:
                    self.add(f.row, f.name, "not_converted", "calculation", "calc_loop")
                    f.calc = f.calc_mode = None
            return
        for f in form.fields:
            if f.calc:
                f.raw["_rank"] = str(ranks.get(f.key, 1))

    def _form_document(self, form: FormPlan, facts: dict[str, LayerFieldFacts]) -> None:
        groups = [{"title": g, "fields": [f.key for f in form.fields if f.group == g and not f.system]}
                  for g in form.groups]
        groups = [g for g in groups if g["fields"]]
        rules = {f.key: f.rules for f in form.fields if f.rules}
        doc: dict[str, Any] = {"version": 1, "groups": groups, "fields": rules}
        if form.photo:
            doc["photo"] = {"prompt": True}
        for attempt in (doc, {**doc, "groups": []}, {"version": 1, "groups": [], "fields": {}}):
            try:
                cfg = validate_form_config(attempt, facts)
                form.form = cfg.model_dump(by_alias=True, exclude_none=True)
                if attempt is not doc:
                    for f in form.fields:
                        if attempt["fields"] == {} and (f.rules.get("visibleIf") or f.rules.get("requiredIf")):
                            self.add(f.row, f.name, "not_converted", "show-when rule", "relevant")
                            f.rules = {}
                return
            except FormConfigError:
                continue


# why an expression has no tree -> the reason reported for it
_UNREAD = {"too long": "too_long", "too many": "expr_many"}


def _results_as_text(calc: dict[str, Any]) -> dict[str, Any]:
    """A value map's or ranges' results written as text, for a target that is a text field."""
    def t(v: Any) -> Any:
        return None if v is None else (str(int(v)) if isinstance(v, float) and v.is_integer() else str(v))
    out = dict(calc)
    if "map" in out:
        out["map"] = {k: t(v) for k, v in out["map"].items()}
    if "ranges" in out:
        out["ranges"] = [{"upTo": r["upTo"], "value": t(r["value"])} for r in out["ranges"]]
    out["otherwise"] = t(out.get("otherwise"))
    return out


def _cell_set(raw: dict[str, str], key: str) -> bool:
    return bool(raw.get(key))


def _whole_number(text: str) -> int | None:
    """The whole number a cell holds, or None when what it holds is not one. A cell may hold thousands of digits, or
    a character that counts as a digit and is not a number (a superscript two); neither is a number here."""
    if not text.isdecimal():
        return None
    try:
        return int(text)
    except ValueError:
        return None


def _num(v: str) -> int | float:
    n = float(v)
    if not math.isfinite(n):
        raise ValueError
    return int(n) if n.is_integer() else n


def _refs(node: X.Node) -> list[str]:
    """The names of the questions an expression reads, in the order it reads them."""
    return [n[1] for n in X.walk(node) if n[0] == "ref"]


def _mentions(node: X.Node, fn: str) -> bool:
    return any(n[0] == "call" and n[1] == fn for n in X.walk(node))


def _is_geopoint_pull(node: X.Node) -> bool:
    return X.is_call(node, "pulldata", 3) and node[2][0] == ("str", "@geopoint")


def convert(sheets: dict[str, list[tuple[int, list[str]]]], layer_name: str | None = None) -> Plan:
    """The plan and report for one XLSForm. Raises ValueError (one sentence) when the survey sheet lacks the columns
    every XLSForm has."""
    c = _Converter(sheets, layer_name)
    c.walk()
    lists = c.settle_lists()
    c.finish()
    return Plan(title=c.title, layer=c.layer, tables=c.tables, lists=lists, entries=c.entries,
                not_carried=c.not_carried)
