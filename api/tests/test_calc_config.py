"""The calculation checks (app/calc_config.py): pure units. Remove a check and a named test goes red.

The trigger that applies calculations is proven against the shared cases in test_calc_trigger_live.py; this file
proves the door never stores a calculation the trigger could not answer.
"""
import json
from pathlib import Path

import pytest

from app.calc_config import CalcError, FieldFacts, inputs_of, ranks, validate_calc

F = FieldFacts
GRADES = {"good", "fair", "poor"}


def facts(**extra):
    base = {
        "a": F(data_type="number"), "b": F(data_type="number"), "c": F(data_type="number"),
        "t": F(data_type="text"), "u": F(data_type="text"),
        "d": F(data_type="date"), "e": F(data_type="date"),
        "dt": F(data_type="datetime"), "flag": F(data_type="boolean"),
        "cond": F(data_type="coded", domain_id="g", codes=GRADES),
        "grade": F(data_type="coded", domain_id="g", codes=GRADES),
        "other_code": F(data_type="coded", domain_id="h", codes={"x"}),
        "out_n": F(data_type="number"), "out_t": F(data_type="text"), "out_d": F(data_type="date"),
        "gone": F(data_type="number", active=False),
        "with_default": F(data_type="text", has_default=True),
    }
    base.update(extra)
    return base


def ok(calc, target, mode="always", geom="point", f=None):
    return validate_calc(calc, mode, target, f or facts(), geom_type=geom)


def bad(calc, target, mode="always", geom="point", f=None):
    with pytest.raises(CalcError) as e:
        validate_calc(calc, mode, target, f or facts(), geom_type=geom)
    return "\n".join(e.value.errors)


def test_the_shared_cases_configuration_is_accepted():
    """Every calculation in the shared cases file passes the door's checks (the cases test the trigger with
    calculations the door would store)."""
    path = Path(__file__).resolve().parents[2] / "web" / "src" / "features" / "map" / "calcCases.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    fx = {f["key"]: F(data_type=f["type"], domain_id=f.get("domain"),
                      codes=set(data["domains"][f["domain"]]) if f.get("domain") else None,
                      calculated="calc" in f, calc_inputs=inputs_of(f.get("calc", {})))
          for f in data["fields"]}
    for f in data["fields"]:
        if "calc" in f:
            validate_calc(f["calc"], f["mode"], f["key"], fx, geom_type="point")
    order = ranks(fx)
    for f in data["fields"]:
        if "calc" in f:
            assert order[f["key"]] == f["rank"], f["key"]


def test_unknown_operation_and_unknown_key_refused():
    assert "op" in bad({"op": "eval", "field": "a"}, "out_n")
    assert "Extra inputs" in bad({"op": "copy", "field": "a", "expr": "a+1"}, "out_n")


def test_mode_must_be_known():
    assert "mode must be one of" in bad({"op": "copy", "field": "a"}, "out_n", mode="sometimes")


def test_an_input_must_be_an_active_field_of_this_layer():
    assert "'gone' is not an active field" in bad({"op": "copy", "field": "gone"}, "out_n")
    assert "'tal_x.a' is not an active field" in bad({"op": "copy", "field": "tal_x.a"}, "out_n")


def test_a_field_cannot_read_itself():
    assert "cannot read itself" in bad({"op": "times", "field": "out_n", "by": 2}, "out_n")


def test_a_calculated_field_cannot_have_a_default():
    assert "has a default value" in bad({"op": "copy", "field": "t"}, "with_default")


def test_copy_types():
    ok({"op": "copy", "field": "a"}, "out_n")
    ok({"op": "copy", "field": "a"}, "out_t")           # anything into text
    ok({"op": "copy", "field": "cond"}, "grade")        # same pick-list
    assert "same kind, or into text" in bad({"op": "copy", "field": "cond"}, "other_code")
    assert "same kind, or into text" in bad({"op": "copy", "field": "t"}, "out_n")
    assert "only into another date-and-time" in bad({"op": "copy", "field": "dt"}, "out_t")


def test_join():
    ok({"op": "join", "fields": ["t", "u", "cond"], "sep": ", "}, "out_t")
    assert "gives text" in bad({"op": "join", "fields": ["t", "u"]}, "out_n")
    assert "reads text or coded" in bad({"op": "join", "fields": ["t", "flag"]}, "out_t")
    assert "listed twice" in bad({"op": "join", "fields": ["t", "t"]}, "out_t")
    assert "control characters" in bad({"op": "join", "fields": ["t", "u"], "sep": "\n"}, "out_t")
    assert "fields" in bad({"op": "join", "fields": ["t"]}, "out_t")


def test_value_map():
    ok({"op": "value_map", "field": "t", "map": {"hyd": "Hydrant"}, "otherwise": "Other"}, "out_t")
    ok({"op": "value_map", "field": "cond", "map": {"good": 3, "poor": 1}}, "out_n")
    assert "'broken' is not a code of 'cond'" in bad({"op": "value_map", "field": "cond", "map": {"broken": 1}}, "out_n")
    assert "not a value 'out_n' accepts" in bad({"op": "value_map", "field": "t", "map": {"x": "three"}}, "out_n")
    assert "'otherwise' is not a value 'grade' accepts" in bad(
        {"op": "value_map", "field": "t", "map": {"x": "good"}, "otherwise": "excellent"}, "grade")
    assert "reads text or coded" in bad({"op": "value_map", "field": "a", "map": {"1": "x"}}, "out_t")


def test_range():
    ok({"op": "range", "field": "a", "ranges": [{"upTo": 3, "value": "poor"}, {"upTo": 7, "value": "fair"}],
        "otherwise": "good"}, "grade")
    assert "bounds must rise" in bad({"op": "range", "field": "a", "ranges": [
        {"upTo": 7, "value": "fair"}, {"upTo": 3, "value": "poor"}]}, "grade")
    assert "bounds must rise" in bad({"op": "range", "field": "a", "ranges": [
        {"upTo": 3, "value": "fair"}, {"upTo": 3, "value": "poor"}]}, "grade")
    assert "not a value 'grade' accepts" in bad({"op": "range", "field": "a", "ranges": [
        {"upTo": 3, "value": "terrible"}]}, "grade")
    assert "reads number" in bad({"op": "range", "field": "t", "ranges": [{"upTo": 3, "value": "poor"}]}, "grade")


def test_arithmetic():
    ok({"op": "sum", "fields": ["a", "b", "c"]}, "out_n")
    ok({"op": "difference", "fields": ["a", "b"]}, "out_n")
    ok({"op": "product", "fields": ["a", "b"]}, "out_n")
    ok({"op": "times", "field": "a", "by": 50}, "out_n")
    ok({"op": "round", "field": "a", "places": 2}, "out_n")
    assert "gives a number" in bad({"op": "sum", "fields": ["a", "b"]}, "out_t")
    assert "reads number" in bad({"op": "sum", "fields": ["a", "t"]}, "out_n")
    assert "fields" in bad({"op": "difference", "fields": ["a", "b", "c"]}, "out_n")
    assert "places" in bad({"op": "round", "field": "a", "places": 9}, "out_n")
    assert "by" in bad({"op": "times", "field": "a", "by": "fifty"}, "out_n")


def test_point_location():
    ok({"op": "point_x"}, "out_n")
    ok({"op": "point_y", "crs": "layer"}, "out_n")
    assert "this layer's features are line" in bad({"op": "point_x"}, "out_n", geom="line")
    assert "not located" in bad({"op": "point_x"}, "out_n", geom=None)
    assert "crs" in bad({"op": "point_x", "crs": "4326"}, "out_n")


def test_dates():
    ok({"op": "days_between", "fields": ["d", "e"]}, "out_n")
    ok({"op": "add_days", "field": "d", "days": 365}, "out_d")
    assert "gives a date" in bad({"op": "add_days", "field": "d", "days": 1}, "out_t")
    assert "reads date" in bad({"op": "days_between", "fields": ["d", "dt"]}, "out_n")
    assert "days" in bad({"op": "add_days", "field": "d", "days": 99999}, "out_d")


def test_ranks_put_a_reader_after_what_it_reads():
    f = facts(
        total=F(data_type="number", calculated=True, calc_inputs=["a", "b"]),
        twice=F(data_type="number", calculated=True, calc_inputs=["total"]),
        thrice=F(data_type="number", calculated=True, calc_inputs=["twice", "a"]),
        lon=F(data_type="number", calculated=True, calc_inputs=[]),
    )
    r = ranks(f)
    assert r == {"total": 1, "twice": 2, "thrice": 3, "lon": 1}


def test_a_loop_is_refused_and_named():
    f = facts(
        x=F(data_type="number", calculated=True, calc_inputs=["y"]),
        y=F(data_type="number", calculated=True, calc_inputs=["z"]),
        z=F(data_type="number", calculated=True, calc_inputs=["x"]),
    )
    with pytest.raises(CalcError) as e:
        ranks(f)
    assert "loop" in e.value.errors[0] and "x" in e.value.errors[0] and "→" in e.value.errors[0]


# --- ft4: what only the server can make ------------------------------------------------------------------------

from app.calc_config import SourceFacts, parse_layer_ref, source_of  # noqa: E402

SRC = "tal_0123abcd"
WARDS = SourceFacts(layer_id=SRC, geom_type="polygon", fields={
    "ward": F(data_type="text"), "zone_no": F(data_type="number"), "grade": F(data_type="coded", domain_id="g"),
    "when": F(data_type="datetime"), "old": F(data_type="text", active=False),
})
TABLE = SourceFacts(layer_id=SRC, geom_type="none", fields=WARDS.fields)
POINTS = SourceFacts(layer_id=SRC, geom_type="point", fields=WARDS.fields)


def ok4(calc, target, source=WARDS, geom="point", mode="always", layer="tal_ffff0000"):
    return validate_calc(calc, mode, target, facts(), geom_type=geom, layer_id=layer, source=source)


def bad4(calc, target, source=WARDS, geom="point", mode="always", layer="tal_ffff0000"):
    with pytest.raises(CalcError) as e:
        validate_calc(calc, mode, target, facts(), geom_type=geom, layer_id=layer, source=source)
    return "\n".join(e.value.errors)


def test_lookup_reads_this_layers_key_and_the_other_layers_fields():
    calc = {"op": "lookup", "layer": SRC, "layerKey": "zone_no", "key": "a", "take": "ward"}
    assert ok4(calc, "out_t", source=TABLE)["take"] == "ward"
    assert inputs_of(calc) == ["a"]  # only this layer's key: the rank and the retire guard see it
    assert source_of(calc) == SRC and parse_layer_ref(calc) == SRC
    assert "not an active field of the other layer" in bad4({**calc, "take": "old"}, "out_t", source=TABLE)
    assert "not an active field of the other layer" in bad4({**calc, "layerKey": "nope"}, "out_t", source=TABLE)
    assert "a key is text" in bad4({**calc, "layerKey": "when"}, "out_t", source=TABLE)
    assert "reads text or coded or number" in bad4({**calc, "key": "d"}, "out_t", source=TABLE)


def test_the_other_layer_must_be_given_readable_and_not_this_one():
    calc = {"op": "in_polygon", "layer": SRC, "take": "ward"}
    assert "could not be read" in bad4(calc, "out_t", source=None)
    assert "could not be read" in bad4(calc, "out_t", source=SourceFacts(layer_id="tal_99999999", geom_type="polygon",
                                                                        fields={}))
    assert "different layer" in bad4(calc, "out_t", layer=SRC)
    assert "pattern" in bad4({**calc, "layer": "pg_catalog.pg_authid"}, "out_t")  # never a table name of another shape


def test_in_polygon_needs_a_polygon_layer_and_a_located_record():
    calc = {"op": "in_polygon", "layer": SRC, "take": "ward"}
    assert ok4(calc, "out_t")["layer"] == SRC
    assert "is not one" in bad4(calc, "out_t", source=POINTS)
    assert "records have none" in bad4(calc, "out_t", geom="none")


def test_nearest_has_a_reach_up_to_a_mile_and_needs_locations():
    calc = {"op": "nearest", "layer": SRC, "take": "ward", "within": 50}
    assert ok4(calc, "out_t", source=POINTS)["within"] == 50
    assert "less than or equal" in bad4({**calc, "within": 2000}, "out_t", source=POINTS)
    assert "greater than 0" in bad4({**calc, "within": 0}, "out_t", source=POINTS)
    assert "is a table" in bad4(calc, "out_t", source=TABLE)


def test_a_copied_value_follows_the_copy_rule():
    assert ok4({"op": "in_polygon", "layer": SRC, "take": "zone_no"}, "out_n")
    assert ok4({"op": "in_polygon", "layer": SRC, "take": "zone_no"}, "out_t")  # anything into text
    assert "same kind, or to text" in bad4({"op": "in_polygon", "layer": SRC, "take": "ward"}, "out_n")
    assert ok4({"op": "in_polygon", "layer": SRC, "take": "grade"}, "grade")  # the same pick list
    assert "same kind" in bad4({"op": "in_polygon", "layer": SRC, "take": "grade"}, "other_code")
    assert "same kind" in bad4({"op": "in_polygon", "layer": SRC, "take": "when"}, "out_t")  # a time only to a time


def test_running_number_is_text_always_and_bounded():
    assert ok({"op": "number", "prefix": "HYD-", "start": 1, "width": 5}, "out_t")["prefix"] == "HYD-"
    assert inputs_of({"op": "number"}) == []
    assert "gives text" in bad({"op": "number"}, "out_n")
    assert "mode is 'always'" in bad({"op": "number"}, "out_t", mode="on_create")
    assert "control characters" in bad({"op": "number", "prefix": "A\nB"}, "out_t")
    assert "at most 20" in bad({"op": "number", "prefix": "X" * 21}, "out_t")
    assert "less than or equal to 12" in bad({"op": "number", "width": 13}, "out_t")


def test_stamp_writes_a_date_and_time_when_a_field_becomes_a_value():
    assert ok({"op": "stamp", "field": "cond", "value": "poor"}, "dt")["value"] == "poor"
    assert inputs_of({"op": "stamp", "field": "cond", "value": "poor"}) == ["cond"]
    assert "gives a date and time" in bad({"op": "stamp", "field": "t", "value": "Done"}, "out_t")
    assert "not a code" in bad({"op": "stamp", "field": "cond", "value": "nope"}, "dt")
    assert "'true' or 'false'" in bad({"op": "stamp", "field": "flag", "value": "yes"}, "dt")
    assert "mode is 'always'" in bad({"op": "stamp", "field": "t", "value": "Done"}, "dt", mode="on_create")
    assert "reads text or coded or boolean" in bad({"op": "stamp", "field": "a", "value": "1"}, "dt")


def test_a_stamp_reading_its_own_chain_is_a_loop():
    fx = facts(dt=F(data_type="datetime", calculated=True, calc_inputs=["t"]),
               t=F(data_type="text", calculated=True, calc_inputs=["dt"]))
    with pytest.raises(CalcError):
        ranks(fx)


# --- what a form cannot know while a record is filled in -----------------------------------------------------------

OTHER = "tal_0c0c0c0c"
# one stored calculation for every operation only the server works out
SERVER_MADE = {
    "lookup": {"op": "lookup", "layer": OTHER, "layerKey": "code", "key": "zone_code", "take": "name"},
    "in_polygon": {"op": "in_polygon", "layer": OTHER, "take": "name"},
    "nearest": {"op": "nearest", "layer": OTHER, "take": "name", "within": 50},
    "number": {"op": "number", "prefix": "N-", "start": 1, "width": 4},
    "stamp": {"op": "stamp", "field": "status", "value": "done"},
}


def cannot_know(calcs):
    from app import calc_config
    return calc_config.form_cannot_know(calcs)


def test_there_is_a_sample_for_every_operation_the_server_alone_works_out():
    from app import calc_config
    assert set(SERVER_MADE) == set(calc_config.SERVER_ONLY_OPS)


@pytest.mark.parametrize("op", sorted(SERVER_MADE))
def test_a_field_the_server_alone_works_out_is_one_a_form_cannot_know(op):
    calcs = {"zone": SERVER_MADE[op], "zone_code": None, "status": None, "note": None}
    assert cannot_know(calcs) == {"zone"}  # and not the fields it reads: the form holds those


@pytest.mark.parametrize("op", sorted(SERVER_MADE))
def test_a_field_calculated_from_one_is_one_too(op):
    calcs = {"zone": SERVER_MADE[op], "zone_label": {"op": "copy", "field": "zone"}, "zone_code": None,
             "status": None}
    assert cannot_know(calcs) == {"zone", "zone_label"}


def test_it_follows_a_chain_of_calculations_to_its_end():
    calcs = {
        "zone": SERVER_MADE["in_polygon"],
        "zone_label": {"op": "copy", "field": "zone"},
        "title": {"op": "join", "fields": ["street", "zone_label"], "sep": ", "},
        "band": {"op": "value_map", "field": "title", "map": {"a": "b"}, "otherwise": None},
        "street": None,
    }
    assert cannot_know(calcs) == {"zone", "zone_label", "title", "band"}


def test_a_calculation_over_fields_the_form_holds_is_known():
    calcs = {
        "full": {"op": "join", "fields": ["first", "last"], "sep": " "},
        "full_copy": {"op": "copy", "field": "full"},
        "total": {"op": "sum", "fields": ["a", "b"]},
        "east": {"op": "point_x", "crs": "wgs84"},
        "first": None, "last": None, "a": None, "b": None,
    }
    assert cannot_know(calcs) == set()


def test_only_the_fields_downstream_are_caught():
    calcs = {
        "seq": SERVER_MADE["number"],
        "seq_copy": {"op": "copy", "field": "seq"},
        "full": {"op": "join", "fields": ["first", "last"], "sep": " "},
        "first": None, "last": None,
    }
    assert cannot_know(calcs) == {"seq", "seq_copy"}


def test_a_loop_in_the_data_ends():
    """The doors refuse a loop, but this is asked of what is stored; it must answer whatever it finds."""
    plain_loop = {"a": {"op": "copy", "field": "b"}, "b": {"op": "copy", "field": "a"}}
    assert cannot_know(plain_loop) == set()
    fed_loop = {"a": {"op": "join", "fields": ["b", "seq"]}, "b": {"op": "copy", "field": "a"},
                "seq": SERVER_MADE["number"], "c": {"op": "copy", "field": "c"}}
    assert cannot_know(fed_loop) == {"seq", "a", "b"}


def test_it_answers_for_no_fields_and_for_a_calculation_that_is_not_a_document():
    assert cannot_know({}) == set()
    assert cannot_know({"a": None, "b": "copy", "c": {"op": "copy", "field": "a"}}) == set()
