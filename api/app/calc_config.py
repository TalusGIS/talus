"""Calculated fields: the closed list of operations, their shapes, and the checks a calculation must pass before
it is stored (forms-and-tasks ft2 and ft4; the database applies them, V124 and V125).

A calculation is ONE named operation over fields of the same record, chosen when the field is set up. It is data:
every key below is enumerated, an unknown key is refused, and nothing is parsed or evaluated as an expression. The
trigger function `assets.fn_apply_calculations` has one fixed branch of SQL per operation; the stored document only
names the branch and the fields it reads.

The checks here are what keep the trigger from ever being asked something it cannot answer: every input is an active
field of this layer of a type the operation reads, every result a value the target field accepts, and no field reads
itself through a chain of calculations. `ranks` gives the order the trigger runs them in.

Five operations read what the record alone does not hold, so only the server makes them: a value from another layer
or table by key (`lookup`), from the polygon the record sits in (`in_polygon`), from the nearest feature within a
distance (`nearest`), a running number (`number`) and the time a field became a value (`stamp`). The other layer is
named by its id; who may name it (an administrator, or the owner of both layers) is the door's check, and what the
other layer offers is passed in as `SourceFacts`. See docs/design/decision-forms-ft4-cross-layer-calculations.md.
"""
from __future__ import annotations

import math
import re
from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, field_validator

MODES = ("always", "on_create")
MAX_JOIN = 5
MAX_SUM = 10
MAX_MAP = 200
MAX_RANGES = 20
MAX_REACH_M = 1609.344  # nearest: one mile
MAX_PREFIX = 20
_LAYER_RE = re.compile(r"^tal_[0-9a-f]{8}$")
_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Copy(_Strict):
    op: Literal["copy"]
    field: str


class Join(_Strict):
    op: Literal["join"]
    fields: list[str] = Field(min_length=2, max_length=MAX_JOIN)
    sep: str = Field(default=" ", max_length=10)

    @field_validator("sep")
    @classmethod
    def _printable(cls, v: str) -> str:
        if any(ord(c) < 0x20 or ord(c) == 0x7F for c in v):
            raise ValueError("the separator must not contain control characters")
        return v


class ValueMap(_Strict):
    op: Literal["value_map"]
    field: str
    map: dict[str, Any] = Field(min_length=1, max_length=MAX_MAP)
    otherwise: Any = None


class RangeStep(_Strict):
    upTo: float
    value: Any


class Range(_Strict):
    op: Literal["range"]
    field: str
    ranges: list[RangeStep] = Field(min_length=1, max_length=MAX_RANGES)
    otherwise: Any = None


class Sum(_Strict):
    op: Literal["sum"]
    fields: list[str] = Field(min_length=2, max_length=MAX_SUM)


class Difference(_Strict):
    op: Literal["difference"]
    fields: list[str] = Field(min_length=2, max_length=2)


class Product(_Strict):
    op: Literal["product"]
    fields: list[str] = Field(min_length=2, max_length=2)


class Times(_Strict):
    op: Literal["times"]
    field: str
    by: float


class Round(_Strict):
    op: Literal["round"]
    field: str
    places: int = Field(default=0, ge=0, le=6)


class PointX(_Strict):
    op: Literal["point_x"]
    crs: Literal["wgs84", "layer"] = "wgs84"


class PointY(_Strict):
    op: Literal["point_y"]
    crs: Literal["wgs84", "layer"] = "wgs84"


class DaysBetween(_Strict):
    op: Literal["days_between"]
    fields: list[str] = Field(min_length=2, max_length=2)


class AddDays(_Strict):
    op: Literal["add_days"]
    field: str
    days: int = Field(ge=-36500, le=36500)


def _printable(v: str, what: str) -> str:
    if any(ord(c) < 0x20 or ord(c) == 0x7F for c in v):
        raise ValueError(f"{what} must not contain control characters")
    return v


class Lookup(_Strict):
    op: Literal["lookup"]
    layer: str = Field(pattern=_LAYER_RE.pattern)
    layerKey: str   # the other layer's field the key is matched against
    key: str        # this record's field
    take: str       # the other layer's field whose value is copied


class InPolygon(_Strict):
    op: Literal["in_polygon"]
    layer: str = Field(pattern=_LAYER_RE.pattern)
    take: str


class Nearest(_Strict):
    op: Literal["nearest"]
    layer: str = Field(pattern=_LAYER_RE.pattern)
    take: str
    within: float = Field(gt=0, le=MAX_REACH_M)  # metres on the ground


class Number(_Strict):
    op: Literal["number"]
    prefix: str = Field(default="", max_length=MAX_PREFIX)
    start: int = Field(default=1, ge=0, le=10**12)
    width: int = Field(default=0, ge=0, le=12)

    @field_validator("prefix")
    @classmethod
    def _clean(cls, v: str) -> str:
        return _printable(v, "the prefix")


class Stamp(_Strict):
    op: Literal["stamp"]
    field: str
    value: str = Field(min_length=1, max_length=200)


Calc = Annotated[
    Union[Copy, Join, ValueMap, Range, Sum, Difference, Product, Times, Round, PointX, PointY, DaysBetween, AddDays,
          Lookup, InPolygon, Nearest, Number, Stamp],
    Field(discriminator="op"),
]
_ADAPTER = TypeAdapter(Calc)

# What each operation reads, and what it gives.
_NUMERIC_OPS = {"sum", "difference", "product", "times", "round", "point_x", "point_y", "days_between"}
_READS: dict[str, tuple[str, ...]] = {
    "join": ("text", "coded", "number", "date"),
    "value_map": ("text", "coded"),
    "range": ("number",),
    "sum": ("number",), "difference": ("number",), "product": ("number",), "times": ("number",),
    "round": ("number",),
    "days_between": ("date",),
    "add_days": ("date",),
    "lookup": ("text", "coded", "number"),
    "stamp": ("text", "coded", "boolean"),
}
CROSS_LAYER_OPS = ("lookup", "in_polygon", "nearest")
SERVER_ONLY_OPS = CROSS_LAYER_OPS + ("number", "stamp")
ALWAYS_ONLY_OPS = ("number", "stamp")  # set by the server alone: read-only at every door, whatever the mode


class FieldFacts(BaseModel):
    """One field of the layer, as the checks need it."""
    data_type: str
    active: bool = True
    domain_id: str | None = None
    codes: set[str] | None = None      # a coded field's codes (active and retired)
    has_default: bool = False
    calculated: bool = False           # this field has a calculation
    calc_inputs: list[str] = []        # the fields its calculation reads (none for a point's location)


class CalcError(Exception):
    """Every problem found, in one go. The door turns it into a 422."""

    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


class SourceFacts(BaseModel):
    """The other layer a calculation reads, as the checks need it: what it is and its fields."""
    layer_id: str
    geom_type: str | None            # 'point' | 'line' | 'polygon' | 'none' (a table)
    fields: dict[str, FieldFacts]


def source_of(calc: dict[str, Any]) -> str | None:
    """The other layer a stored calculation reads, if any."""
    layer = calc.get("layer") if calc.get("op") in CROSS_LAYER_OPS else None
    return layer if isinstance(layer, str) else None


def inputs_of(calc: dict[str, Any]) -> list[str]:
    """The fields OF THIS LAYER a stored calculation reads (none for a point's location, a running number, or the
    other layer's own fields)."""
    if calc.get("op") == "lookup":
        return [calc["key"]] if isinstance(calc.get("key"), str) else []
    if calc.get("op") in ("in_polygon", "nearest", "number"):
        return []
    if isinstance(calc.get("fields"), list):
        return [str(f) for f in calc["fields"]]
    if isinstance(calc.get("field"), str):
        return [calc["field"]]
    return []


def form_cannot_know(calcs: dict[str, Any]) -> set[str]:
    """The fields whose value a form cannot know while a record is being filled in: every field only the server
    works out (SERVER_ONLY_OPS), and every field whose calculation reads one of those, directly or through other
    calculations of the same layer. A copy of a value fetched from another layer is as unknown to the form as the
    value itself.

    `calcs` is each field's stored calculation by field key (None for a field without one), as the layer is or as
    it would be after a change. It is asked of stored data, so it answers whatever it is given: a calculation that
    is not a document reads nothing, and a loop ends, because a field is followed only the first time it is found.

    The mode makes no difference. A calculation made only when the record is created is still made by the server,
    on the first save, from a value the form never held; the form's rules are judged on that same new record."""
    readers: dict[str, list[str]] = {}
    found: set[str] = set()
    for key, calc in calcs.items():
        if not isinstance(calc, dict):
            continue
        if calc.get("op") in SERVER_ONLY_OPS:
            found.add(key)
        for read in inputs_of(calc):
            readers.setdefault(read, []).append(key)
    todo = list(found)
    while todo:
        for reader in readers.get(todo.pop(), ()):
            if reader not in found:
                found.add(reader)
                todo.append(reader)
    return found


def _value_fits(value: Any, target: FieldFacts) -> bool:
    """Would the target field accept this value as a result? None (empty) always fits."""
    if value is None:
        return True
    t = target.data_type
    if t == "text":
        return isinstance(value, str)
    if t == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))
    if t == "boolean":
        return isinstance(value, bool)
    if t == "date":
        return isinstance(value, str) and bool(_DAY_RE.fullmatch(value))
    if t == "coded":
        return isinstance(value, str) and value in (target.codes or set())
    return False  # datetime: no operation in this batch gives one except copy, checked separately


def _copyable(src: FieldFacts, target: FieldFacts) -> bool:
    """Can a value of `src`'s kind be written to `target` as it is (or as text)? The copy rule."""
    if src.data_type == "datetime":
        return target.data_type == "datetime"
    same = src.data_type == target.data_type and (src.data_type != "coded" or src.domain_id == target.domain_id)
    return same or target.data_type == "text"


def parse_layer_ref(raw: dict[str, Any]) -> str | None:
    """The other layer a submitted calculation names, before it is fully checked (the door gates on it first)."""
    if isinstance(raw, dict) and raw.get("op") in CROSS_LAYER_OPS and isinstance(raw.get("layer"), str):
        return raw["layer"]
    return None


def validate_calc(
    raw: dict[str, Any], mode: str, target_key: str, facts: dict[str, FieldFacts], *, geom_type: str | None,
    layer_id: str | None = None, source: SourceFacts | None = None,
) -> dict[str, Any]:
    """Check one calculation for `target_key` against the layer's fields (and, for one that reads another layer,
    that layer's, given as `source` once the door has allowed it). Returns the stored document. Raises CalcError
    listing every problem."""
    errors: list[str] = []
    if mode not in MODES:
        errors.append(f"mode must be one of {', '.join(MODES)}")
    try:
        calc = _ADAPTER.validate_python(raw)
    except ValidationError as exc:
        for e in exc.errors():
            loc = ".".join(str(p) for p in e.get("loc", ()))
            errors.append(f"{loc or 'calculation'}: {e.get('msg', 'invalid')}")
        raise CalcError(errors)
    target = facts.get(target_key)
    if target is None or not target.active:
        raise CalcError([f"'{target_key}' is not an active field of this layer"])
    if target.has_default:
        errors.append(f"'{target_key}' has a default value; a calculated field cannot also have one")

    op = calc.op
    sources = inputs_of(calc.model_dump())
    for key in sources:
        f = facts.get(key)
        if f is None or not f.active:
            errors.append(f"'{key}' is not an active field of this layer")
            continue
        if key == target_key:
            errors.append(f"'{target_key}' cannot read itself")
        if op == "copy":
            same = f.data_type == target.data_type and (f.data_type != "coded" or f.domain_id == target.domain_id)
            if not same and target.data_type != "text":
                errors.append(f"copy: '{key}' ({f.data_type}) can be copied into a {f.data_type} field of the same "
                              f"kind, or into text")
            if f.data_type == "datetime" and target.data_type == "text":
                errors.append("copy: a date-and-time field can be copied only into another date-and-time field")
        elif f.data_type not in _READS[op]:
            errors.append(f"{op}: '{key}' is {f.data_type}; it reads {' or '.join(_READS[op])} fields")
    if op in ("join", "sum") and len(set(sources)) != len(sources):
        errors.append(f"{op}: a field is listed twice")

    # what the result is, and whether the target takes it
    if op in _NUMERIC_OPS and target.data_type != "number":
        errors.append(f"{op} gives a number; '{target_key}' is {target.data_type}")
    if op == "join" and target.data_type != "text":
        errors.append(f"join gives text; '{target_key}' is {target.data_type}")
    if op == "add_days" and target.data_type != "date":
        errors.append(f"add_days gives a date; '{target_key}' is {target.data_type}")
    if op in ("point_x", "point_y") and geom_type != "point":
        errors.append(f"{op} reads a point's location; this layer's features are {geom_type or 'not located'}")
    if op == "value_map":
        src = facts.get(calc.field)
        if src is not None and src.data_type == "coded":
            for k in calc.map:
                if k not in (src.codes or set()):
                    errors.append(f"value_map: '{k}' is not a code of '{calc.field}'")
        for k, v in calc.map.items():
            if not _value_fits(v, target):
                errors.append(f"value_map: the result for '{k}' is not a value '{target_key}' accepts")
        if not _value_fits(calc.otherwise, target):
            errors.append(f"value_map: 'otherwise' is not a value '{target_key}' accepts")
    if op == "range":
        bounds = [s.upTo for s in calc.ranges]
        if any(not math.isfinite(b) for b in bounds) or bounds != sorted(bounds) or len(set(bounds)) != len(bounds):
            errors.append("range: the bounds must rise, each larger than the one before")
        for s in calc.ranges:
            if not _value_fits(s.value, target):
                errors.append(f"range: the result up to {s.upTo:g} is not a value '{target_key}' accepts")
        if not _value_fits(calc.otherwise, target):
            errors.append(f"range: 'otherwise' is not a value '{target_key}' accepts")
    if op == "times" and not math.isfinite(calc.by):
        errors.append("times: the number must be finite")

    # ft4: what only the server can make
    if op in ALWAYS_ONLY_OPS and mode != "always":
        errors.append(f"{op} is set by the server on every save; its mode is 'always'")
    if op == "number" and target.data_type != "text":
        errors.append(f"number gives text (a prefix and a number); '{target_key}' is {target.data_type}")
    if op == "stamp":
        if target.data_type != "datetime":
            errors.append(f"stamp gives a date and time; '{target_key}' is {target.data_type}")
        src = facts.get(calc.field)
        if src is not None and src.data_type == "coded" and calc.value not in (src.codes or set()):
            errors.append(f"stamp: '{calc.value}' is not a code of '{calc.field}'")
        if src is not None and src.data_type == "boolean" and calc.value not in ("true", "false"):
            errors.append(f"stamp: a yes/no field becomes 'true' or 'false'")
    if op in CROSS_LAYER_OPS:
        errors += _check_source(calc, target_key, target, geom_type, layer_id, source)

    if errors:
        raise CalcError(errors)
    return calc.model_dump(exclude_none=False)


def _check_source(calc: Any, target_key: str, target: FieldFacts, geom_type: str | None, layer_id: str | None,
                  source: SourceFacts | None) -> list[str]:
    errors: list[str] = []
    op = calc.op
    if source is None or source.layer_id != calc.layer:
        return [f"{op}: the other layer could not be read"]
    if layer_id is not None and calc.layer == layer_id:
        return [f"{op}: the other layer must be a different layer from this one"]
    if op in ("in_polygon", "nearest") and geom_type in (None, "none"):
        errors.append(f"{op} reads the record's location; this layer's records have none")
    if op == "in_polygon" and source.geom_type != "polygon":
        errors.append("in_polygon reads a polygon layer; the other layer is not one")
    if op == "nearest" and source.geom_type in (None, "none"):
        errors.append("nearest reads a layer with locations; the other layer is a table")
    take = source.fields.get(calc.take)
    if take is None or not take.active:
        errors.append(f"{op}: '{calc.take}' is not an active field of the other layer")
    elif not _copyable(take, target):
        errors.append(f"{op}: '{calc.take}' ({take.data_type}) can be written only to a {take.data_type} field of "
                      f"the same kind, or to text; '{target_key}' is {target.data_type}")
    if op == "lookup":
        k = source.fields.get(calc.layerKey)
        if k is None or not k.active:
            errors.append(f"lookup: '{calc.layerKey}' is not an active field of the other layer")
        elif k.data_type not in _READS["lookup"]:
            errors.append(f"lookup: '{calc.layerKey}' is {k.data_type}; a key is text, a pick list or a number")
    return errors


def ranks(facts: dict[str, FieldFacts]) -> dict[str, int]:
    """The order calculations run in: a calculation runs after every calculation whose field it reads. Raises
    CalcError naming the loop when a field ends up reading itself."""
    calculated = {k: [s for s in f.calc_inputs if s in facts] for k, f in facts.items() if f.calculated}
    rank: dict[str, int] = {}
    visiting: list[str] = []

    def visit(k: str) -> int:
        if k in rank:
            return rank[k]
        if k in visiting:
            loop = visiting[visiting.index(k):] + [k]
            raise CalcError([f"these calculations read each other in a loop: {' → '.join(loop)}"])
        visiting.append(k)
        deps = [d for d in calculated.get(k, []) if d in calculated]
        r = 1 + max((visit(d) for d in deps), default=0)
        visiting.pop()
        rank[k] = r
        return r

    for k in calculated:
        visit(k)
    return rank
