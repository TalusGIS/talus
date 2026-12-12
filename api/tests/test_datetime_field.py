"""The date-and-time field type on the server (V123): the field check,
field authoring, the query door, the ArcGIS door and the full export. No database: the trigger's own
tests are in test_datetime_trigger_live.py.
"""
import pytest

from app import datetime_value
from app.exportall.gpkg_writer import FieldSpec, fit_value
from app.layer_props import FieldDef, PropsError, validate_props
from app.routers import geoservices, layer_fields, layer_query

DT = {"seen_at": FieldDef("datetime", None)}


# --- the field check converts, in the dict it is given ----------------------------------------


def test_check_converts_in_place():
    props = {"seen_at": "2026-12-05T09:30:00.5-05:00"}
    validate_props(DT, props)
    assert props == {"seen_at": "2026-12-05T14:30:00Z"}


def test_check_leaves_stored_spelling_and_null_alone():
    props = {"seen_at": "2026-12-05T14:30:00Z"}
    validate_props(DT, props)
    assert props["seen_at"] == "2026-12-05T14:30:00Z"
    nulls = {"seen_at": None}
    validate_props(DT, nulls)
    assert nulls == {"seen_at": None}


@pytest.mark.parametrize("bad", ["2026-12-05T14:30:00", "2026-12-05", 1733409000000, True, "junk", "x" * 5000])
def test_check_refuses_with_its_sentence(bad):
    props = {"seen_at": bad}
    with pytest.raises(PropsError) as e:
        validate_props(DT, props)
    # One sentence, with examples, for a missing zone and for any value that is not a time.
    assert e.value.errors == [
        "field 'seen_at' must be a date and time with a time zone, such as 2026-12-05T14:30:00Z "
        "or 2026-12-05T09:30:00-05:00"
    ]
    assert props["seen_at"] == bad  # a refused value is not rewritten


def test_check_min_max_compare_as_time():
    defs = {"seen_at": FieldDef("datetime", {"min": "2026-01-01T00:00:00Z", "max": "2026-12-31T23:59:59Z"})}
    validate_props(defs, {"seen_at": "2026-06-01T00:00:00+14:00"})  # 2026-05-31T10:00Z: inside
    with pytest.raises(PropsError) as e:
        validate_props(defs, {"seen_at": "2026-01-01T04:59:59+05:00"})  # 2025-12-31T23:59:59Z
    assert e.value.errors == ["field 'seen_at' must be at or after 2026-01-01T00:00:00Z"]
    with pytest.raises(PropsError) as e:
        validate_props(defs, {"seen_at": "2026-12-31T19:00:00-05:00"})  # 2027-01-01T00:00:00Z
    assert e.value.errors == ["field 'seen_at' must be at or before 2026-12-31T23:59:59Z"]


def test_check_older_types_unchanged():
    defs = {"d": FieldDef("date", None), "t": FieldDef("text", None)}
    with pytest.raises(PropsError):
        validate_props(defs, {"d": "2026-12-05T14:30:00Z"})  # a time for a day field: refused, never cut
    props = {"t": "2026-12-05T09:30:00-05:00"}
    validate_props(defs, props)
    assert props["t"] == "2026-12-05T09:30:00-05:00"  # a text field is not converted


# --- field authoring --------------------------------------------------------------------------


def test_type_is_known():
    assert "datetime" in layer_fields._DATA_TYPES
    assert layer_fields._normalize_type("datetime") == "datetime"
    assert layer_fields._normalize_type("DateTime") == "datetime"
    assert layer_fields._normalize_type("date") == "date"
    # `timestamp` in a field list makes a date-and-time field (and a GeoPackage TIMESTAMP column, read as UTC).
    assert layer_fields._normalize_type("timestamp") == "datetime"


def test_default_is_converted_or_refused():
    assert layer_fields._validate_default("datetime", "2026-12-05T09:30:00-05:00") == "2026-12-05T14:30:00Z"
    assert layer_fields._validate_default("datetime", None) is None
    with pytest.raises(ValueError):
        layer_fields._validate_default("datetime", "2026-12-05T09:30:00")
    # every other type's default is returned as given
    assert layer_fields._validate_default("date", "2026-12-05") == "2026-12-05"
    assert layer_fields._validate_default("number", 3) == 3


def test_now_token():
    layer_fields._validate_default_kind("datetime", "now", None)
    layer_fields._validate_default_kind("text", "now", None)
    with pytest.raises(ValueError):
        layer_fields._validate_default_kind("date", "now", None)
    with pytest.raises(ValueError):
        layer_fields._validate_default_kind("datetime", "current_user", None)
    with pytest.raises(ValueError):
        layer_fields._validate_default_kind("datetime", "today", None)
    with pytest.raises(ValueError):
        layer_fields._validate_default_kind("datetime", "now", "2026-12-05T14:30:00Z")


def test_constraints_converted_and_ordered():
    assert layer_fields._validate_constraints(
        "datetime", {"min": "2026-01-01T00:00:00-05:00", "max": "2026-12-31T23:59:59Z"}
    ) == {"min": "2026-01-01T05:00:00Z", "max": "2026-12-31T23:59:59Z"}
    with pytest.raises(ValueError):
        layer_fields._validate_constraints("datetime", {"min": "2026-01-01"})
    with pytest.raises(ValueError):
        layer_fields._validate_constraints("datetime", {"min": "2026-12-31T00:00:00Z", "max": "2026-01-01T00:00:00Z"})
    with pytest.raises(ValueError):
        layer_fields._validate_constraints("datetime", {"pattern": "x"})


def test_field_create_model():
    f = layer_fields.FieldCreate(fieldKey="seen_at", label="Seen at", dataType="datetime",
                                 defaultValue="2026-12-05T09:30:00-05:00")
    assert f.defaultValue == "2026-12-05T14:30:00Z"
    f = layer_fields.FieldCreate(fieldKey="seen_at", label="Seen at", dataType="datetime", defaultKind="now")
    assert f.defaultKind == "now"


def test_schema_geopackage_export_column():
    assert layer_fields._GPKG_COL_TYPE["datetime"] == "DATETIME"


# --- the query door ---------------------------------------------------------------------------


def test_query_door_names_and_casts_as_time():
    assert layer_query._PROPS_TYPE_NAME["datetime"] == "timestamp with time zone"
    assert layer_query._props_cast("datetime").as_string(None) == "::timestamptz"
    assert layer_query._props_cast("date").as_string(None) == "::date"


_QUERYABLE = {"seen_at": ("datetime", None), "built_on": ("date", None), "note": ("text", None)}


def _compiled(spec: str) -> tuple[str, dict]:
    clauses, params = layer_query._parse_filters([spec], {"created_at"}, _QUERYABLE)
    (clause,) = clauses
    return clause.as_string(None), params


def test_same_as_on_a_datetime_field_compares_times():
    # One instant has many spellings (another offset, a space for the T, no zone) and one stored text,
    # so "equals" on the text matched none of the others. Both sides are compared as times, the way a
    # range filter compares them, and the value stays a bound parameter.
    value = "2026-12-05T09:30:00-05:00"
    lhs = "((t.props ->> %(pk0)s)::timestamptz)"
    assert _compiled(f"seen_at:eq:{value}") == (f"{lhs} = %(f0)s", {"pk0": "seen_at", "f0": value})
    assert _compiled(f"seen_at:ne:{value}") == (f"{lhs} <> %(f0)s", {"pk0": "seen_at", "f0": value})
    # the same left side a range filter has
    assert _compiled(f"seen_at:gte:{value}")[0] == f"{lhs} >= %(f0)s"


def test_same_as_on_a_views_time_column_compares_times():
    # A view gives the field a real column of the database's time type, whose text is neither the stored
    # spelling nor the caller's. Told the columns' types, the door compares it as it does on the layer.
    types = {"id": "uuid", "seen_at": "timestamp with time zone", "created_at": "timestamp with time zone", "note": "text"}
    value = "2026-12-05T14:30:00Z"
    for op, want in (("eq", '"t"."seen_at" = %(f0)s'), ("ne", '"t"."seen_at" <> %(f0)s'),
                     ("in", '"t"."seen_at" = ANY(%(f0)s::timestamptz[])'),
                     ("notin", 'NOT ("t"."seen_at" = ANY(%(f0)s::timestamptz[]))')):
        (clause,), _params = layer_query._parse_filters([f"seen_at:{op}:{value}"], types, {})
        assert clause.as_string(None) == want
    # the server's own time columns, and every other column, are compared as they were
    for field in ("created_at", "note"):
        (clause,), _params = layer_query._parse_filters([f"{field}:eq:{value}"], types, {})
        assert clause.as_string(None) == f'"t"."{field}"::text = %(f0)s'


def test_one_of_on_a_datetime_field_compares_times():
    # The list is one array parameter, cast as a whole: no value is ever part of the query text.
    values = "2026-12-05 14:30:00,2026-12-06T00:00:00Z"
    lhs = "((t.props ->> %(pk0)s)::timestamptz)"
    want = {"pk0": "seen_at", "f0": values.split(",")}
    assert _compiled(f"seen_at:in:{values}") == (f"{lhs} = ANY(%(f0)s::timestamptz[])", want)
    # NOT (= ANY): a record with no time is left out, as it is for every other type
    assert _compiled(f"seen_at:notin:{values}") == (f"NOT ({lhs} = ANY(%(f0)s::timestamptz[]))", want)


def test_same_as_on_every_other_field_still_compares_text():
    for key in ("note", "built_on"):
        text = "(t.props ->> %(pk0)s)"
        assert _compiled(f"{key}:eq:x")[0] == f"{text} = %(f0)s"
        assert _compiled(f"{key}:ne:x")[0] == f"{text} <> %(f0)s"
        assert _compiled(f"{key}:in:x,y")[0] == f"{text} = ANY(%(f0)s)"
        assert _compiled(f"{key}:notin:x,y")[0] == f"NOT ({text} = ANY(%(f0)s))"
    # a real column, the server's own timestamps included, is compared as its text as before
    assert _compiled("created_at:eq:x")[0] == '"t"."created_at"::text = %(f0)s'
    assert _compiled("created_at:in:x,y")[0] == '"t"."created_at"::text = ANY(%(f0)s)'


# --- the ArcGIS door --------------------------------------------------------------------------


def test_arcgis_field_type():
    assert geoservices._PROPS_TO_ESRI[("datetime", None)] == "esriFieldTypeDate"


@pytest.mark.parametrize("stored", [
    "1899-01-08T14:05:09Z", "1969-12-31T23:59:59Z", "1970-01-01T00:00:00Z", "2026-12-05T14:30:00Z",
])
def test_arcgis_datetime_both_ways(stored):
    # out: the stored text as milliseconds; in: those milliseconds back to the same text, time kept.
    ms = geoservices._epoch_ms(stored)
    assert isinstance(ms, int)
    assert geoservices._coerce_props_value(ms, "datetime") == stored


@pytest.mark.parametrize("day", ["1899-01-08", "1969-12-31", "1970-01-01", "2026-12-05"])
def test_arcgis_date_before_1970_both_ways(day):
    # A date before 1970 is a negative number of milliseconds: it goes out as midnight UTC and comes back the same day.
    ms = geoservices._epoch_ms(day)
    assert ms % 86_400_000 == 0
    assert geoservices._coerce_props_value(ms, "date") == day


def test_arcgis_datetime_edit_values():
    c = geoservices._coerce_props_value
    assert c(1733409000999, "datetime") == "2024-12-05T14:30:00Z"   # no cut to the day
    assert c(1733409000999, "date") == "2024-12-05"                 # a date is still cut
    assert c("2026-12-05T09:30:00-05:00", "datetime") == "2026-12-05T09:30:00-05:00"  # text: the check converts
    assert c(True, "datetime") is True                               # left for the check to refuse
    assert c(10**20, "datetime") == 10**20                           # out of range: left, then refused
    assert c(None, "datetime") is None


def test_arcgis_like_any_value_on_a_datetime_field():
    # The photo-ingest tool asks the door for "every feature with a fix time" as `LIKE '%'`, the one
    # has-a-value test the where grammar offers. On a date-and-time field it must stay a text match on
    # the stored value (never a cast to a time, which a pattern is not), so it works for both kinds.
    lookup = {"gnss_fix_time": {"source": "gnss_fix_time", "kind": "props", "dtype": "datetime"}}
    specs = geoservices._compile_where("gnss_fix_time LIKE '%'", lookup)
    assert specs == ["gnss_fix_time:like:%"]
    clauses, params = layer_query._parse_filters(specs, set(), {"gnss_fix_time": ("datetime", None)})
    (clause,) = clauses
    text = clause.as_string(None)
    assert "LIKE" in text and "timestamptz" not in text
    assert params["f0"] == "%" and params["pk0"] == "gnss_fix_time"


@pytest.mark.parametrize(("where", "sql_text", "value"), [
    ("seen_at = TIMESTAMP '2026-12-05 14:30:00'",
     "((t.props ->> %(pk0)s)::timestamptz) = %(f0)s", "2026-12-05 14:30:00"),
    ("seen_at <> TIMESTAMP '2026-12-05 14:30:00'",
     "((t.props ->> %(pk0)s)::timestamptz) <> %(f0)s", "2026-12-05 14:30:00"),
    ("seen_at IN (TIMESTAMP '2026-12-05 14:30:00', TIMESTAMP '2026-12-06 00:00:00')",
     "((t.props ->> %(pk0)s)::timestamptz) = ANY(%(f0)s::timestamptz[])",
     ["2026-12-05 14:30:00", "2026-12-06 00:00:00"]),
    ("seen_at NOT IN (TIMESTAMP '2026-12-05 14:30:00')",
     "NOT (((t.props ->> %(pk0)s)::timestamptz) = ANY(%(f0)s::timestamptz[]))", ["2026-12-05 14:30:00"]),
])
def test_arcgis_timestamp_literal_is_compared_as_a_time(where, sql_text, value):
    # A desktop client writes a time as TIMESTAMP 'YYYY-MM-DD HH:MM:SS', which is never the stored text.
    lookup = {"seen_at": {"source": "seen_at", "kind": "props", "dtype": "datetime"}}
    specs = geoservices._compile_where(where, lookup)
    clauses, params = layer_query._parse_filters(specs, set(), {"seen_at": ("datetime", None)})
    (clause,) = clauses
    assert clause.as_string(None) == sql_text
    assert params == {"pk0": "seen_at", "f0": value}


def test_arcgis_edit_through_the_check():
    # An applyEdits attribute goes _coerce_props_value -> validate_props, as _do_add/_do_update do.
    props = {"seen_at": geoservices._coerce_props_value(-2240524800000, "datetime")}
    validate_props(DT, props)
    assert props == {"seen_at": "1899-01-01T00:00:00Z"}
    props = {"seen_at": geoservices._coerce_props_value(10**20, "datetime")}
    with pytest.raises(PropsError):
        validate_props(DT, props)


# --- the full export --------------------------------------------------------------------------


def _spec():
    return FieldSpec(key="seen_at", label="Seen at", data_type="datetime")


def test_export_writes_datetime_with_milliseconds():
    assert fit_value(_spec(), "2026-12-05T14:30:00Z") == ("2026-12-05T14:30:00.000Z", True)
    assert fit_value(_spec(), "1899-01-08T00:00:00Z") == ("1899-01-08T00:00:00.000Z", True)
    assert fit_value(_spec(), None) == (None, True)


@pytest.mark.parametrize("bad", ["2026-12-05T09:30:00-05:00", "2026-12-05", "junk", 5, True])
def test_export_never_bends_a_stray_value(bad):
    # Only the stored spelling fits the column; anything else is kept as text beside it by the caller.
    assert fit_value(_spec(), bad) == (None, False)


def test_export_column_type():
    from app.exportall.gpkg_writer import _COLUMN_TYPE

    assert _COLUMN_TYPE["datetime"] == "DATETIME"


def test_human_sentence():
    assert datetime_value.HUMAN == (
        "a date and time with a time zone, such as 2026-12-05T14:30:00Z or 2026-12-05T09:30:00-05:00"
    )
