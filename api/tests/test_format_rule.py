"""A field's format rule is matched by the database, never by the api.

Python's matcher can take hours over one short value, and the api is one process, so one save could stop it
for everybody. The database's matcher cannot be caught that way, and its trigger applies the rule on every
write. What these hold: no pattern runs in the api; a door that counts bad rows, or previews, still names
them, by asking the database; and one bad value costs its own row and nothing else.

The second half needs a database (TEST_DATABASE_URL), works inside one transaction that is rolled back, and
skips without one.
"""
from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from pathlib import Path

import psycopg
import pytest
from fastapi import HTTPException

from app.form_config import FormConfigError, LayerFieldFacts, refuse_misfit_templates, validate_form_config
from app.layer_props import FieldDef, format_rules, validate_props, wrong_format
from app.models.user import User
from app.routers import layer_features
from app.routers.layer_fields import _validate_pattern

_DSN = os.environ.get("TEST_DATABASE_URL", "postgresql://talus:changeme@localhost:5432/talusgis")

# patterns that keep Python busy for hours on these values, and one it is quick at
SLOW = [
    (r"^(?:([A-Z0-9]{1,}-?){1,})$", "A" * 60 + "!"),
    (r"^(?:(a|a)*b)$", "a" * 60),
    (r"^(?:x)|(?:[a-z]*[0-9])$", "a" * 100_000),
]
IP = r"^(?:(\d{1,3}\.){3}\d{1,3})$"


@pytest.mark.parametrize("pattern,value", SLOW)
def test_the_api_never_matches_a_pattern_itself(pattern, value):
    defs = {"code": FieldDef("text", {"pattern": pattern})}
    began = time.perf_counter()
    validate_props(defs, {"code": value})
    assert time.perf_counter() - began < 0.5
    assert format_rules(defs, {"code": value}) == [("code", value, pattern)]


def test_only_a_text_value_with_a_pattern_is_asked_about():
    defs = {"code": FieldDef("text", {"pattern": "^x$"}), "name": FieldDef("text", None), "n": FieldDef("number", {"min": 1})}
    assert format_rules(defs, {"code": None, "name": "a", "n": 3, "gone": "x"}) == []


@pytest.mark.parametrize("pattern", [r"(a)\1", r"(\w+) \1", r"\\\\(a)\1"])
def test_a_rule_that_refers_back_to_itself_is_refused_when_written(pattern):
    with pytest.raises(ValueError, match="refers back"):
        _validate_pattern(pattern)


@pytest.mark.parametrize("pattern", [r"(\d{1,3}\.){3}\d{1,3}", r"C:\\\\1", r"\d{2}", r"[A-Z]{2,}( [A-Z]{2,})*"])
def test_honest_rules_can_be_written(pattern):
    assert _validate_pattern(pattern) == f"^(?:{pattern})$"


# ---- with a database

class _Held:
    """Commits held back, so that everything the door writes goes with the rollback at the end."""

    def __init__(self, conn):
        self._conn = conn

    def __getattr__(self, name):
        return getattr(self._conn, name)

    async def commit(self):
        return None


def _with_a_layer(monkeypatch, work):
    async def allowed(*a, **k):
        return None
    for name in ("_require_edit", "_assert_can_manage"):
        if hasattr(layer_features, name):
            monkeypatch.setattr(layer_features, name, allowed)

    async def go():
        try:
            conn = await psycopg.AsyncConnection.connect(_DSN, connect_timeout=3)
        except psycopg.OperationalError:
            pytest.skip("no database")
        try:
            me, layer = uuid.uuid4(), f"tal_{uuid.uuid4().hex[:8]}"
            await conn.execute("INSERT INTO platform.users (id, username, email, display_name) VALUES (%s, %s, 'm@example.org', 'M')",
                               (me, f"zz-format-{me.hex[:8]}"))
            await conn.execute("SELECT set_config('app.current_user_id', %s, true)", (str(me),))
            await conn.execute("SELECT platform.provision_spatial_layer(%s, 'point', 4326)", (layer,))
            await conn.execute("INSERT INTO platform.layers (layer_id, editable, display_name, status, geom_type, working_srid, native_storage) "
                               "VALUES (%s, true, 'Hosts', 'ready', 'point', 4326, false)", (layer,))
            await conn.execute("INSERT INTO platform.layer_fields (layer_id, field_key, label, data_type, constraints, sort_order, created_by, updated_by) "
                               "VALUES (%s, 'ip', 'Address', 'text', %s, 0, %s, %s)", (layer, json.dumps({"pattern": IP}), me, me))
            user = User(id=me, username="zz", email="m@example.org", display_name="M", principal_type="human")
            await work(_Held(conn), layer, user)
        finally:
            await conn.rollback()
            await conn.close()
    asyncio.run(go())


def test_one_bad_value_in_a_file_costs_its_own_row(monkeypatch):
    point = {"type": "Point", "coordinates": [-80.1, 25.2]}
    ips = ["10.0.0.1", "10.0.0.300.1", "10.0.0.2", "10.0.0.3"]
    text = json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": point, "properties": {"ip": ip}} for ip in ips]})

    async def work(conn, layer, user):
        async def door(commit):
            return await layer_features.import_features(layer, layer_features.FeatureImport(geojson_text=text, commit=commit), conn, {}, user)
        dry = await door(False)
        assert (dry["valid"], dry["error_count"]) == (3, 1)
        assert dry["errors"] == [{"index": 1, "reason": "field 'ip' does not match the required format"}]
        done = await door(True)
        assert (done["committed"], done["error_count"]) == (3, 1)
        stored = await (await conn.execute(f"SELECT props->>'ip' FROM assets.{layer} ORDER BY 1")).fetchall()
        assert [r[0] for r in stored] == ["10.0.0.1", "10.0.0.2", "10.0.0.3"]
    _with_a_layer(monkeypatch, work)


def test_a_single_save_is_refused_in_words(monkeypatch):
    async def work(conn, layer, user):
        with pytest.raises(psycopg.errors.CheckViolation) as e:
            await conn.execute(f"INSERT INTO assets.{layer} (geom, props, created_by, updated_by) "
                               "VALUES (ST_SetSRID(ST_MakePoint(-80, 25), 4326), '{\"ip\": \"nowhere\"}', %s, %s)", (user.id, user.id))
        assert layer_features.map_props_check_violation(e.value).detail == 'field "ip" does not match the required format'
    _with_a_layer(monkeypatch, work)


def test_a_forms_default_must_fit_the_rule(monkeypatch):
    facts = {"ip": LayerFieldFacts(data_type="text", constraints={"pattern": IP})}

    def form(ip):
        return validate_form_config({"version": 1, "templates": [{"id": "t1", "name": "Host", "defaults": {"ip": ip}}]}, facts)

    async def work(conn, layer, user):
        await refuse_misfit_templates(conn, form("10.0.0.1"), facts)
        with pytest.raises(FormConfigError) as e:
            await refuse_misfit_templates(conn, form("nowhere"), facts)
        assert e.value.errors == ["templates[0] 'Host': field 'ip' does not match the required format"]
    _with_a_layer(monkeypatch, work)


def test_many_values_are_one_quick_question(monkeypatch):
    async def work(conn, layer, user):
        rules = [("ip", f"10.0.{i % 250}.{i % 250}" if i % 1000 else "bad", IP) for i in range(50_000)] + [("ip", "a\x00b", IP)]
        rules += [("code", v, p) for p, v in SLOW]
        began = time.perf_counter()
        misfit = await wrong_format(conn, rules)
        assert time.perf_counter() - began < 5
        assert sorted(misfit) == [*range(0, 50_000, 1000), 50_000, 50_001, 50_002, 50_003]
    _with_a_layer(monkeypatch, work)


def test_half_a_character_is_a_misfit_and_not_a_fault(monkeypatch):
    async def work(conn, layer, user):
        assert await wrong_format(conn, [("ip", "\ud83d", IP), ("ip", "10.0.0.1", IP)]) == {0: "field 'ip' does not match the required format"}
    _with_a_layer(monkeypatch, work)


def test_what_the_form_answers_itself_is_the_databases_answer(monkeypatch):
    """The form matches a rule itself only where this holds; the same cases run against it in the portal's tests."""
    path = Path(__file__).resolve().parents[2] / "web" / "src" / "features" / "map" / "formatCases.json"
    cases = json.loads(path.read_text(encoding="utf-8"))
    assert sum(c["here"] for c in cases) > 5 and sum(not c["here"] for c in cases) > 5

    async def work(conn, layer, user):
        misfit = await wrong_format(conn, [("code", c["value"], c["rule"]) for c in cases])
        for i, c in enumerate(cases):
            assert (i not in misfit) == c["fits"], (c["rule"], c["value"])
    _with_a_layer(monkeypatch, work)


def test_a_record_stored_before_its_rule_can_still_be_edited(monkeypatch):
    """The form leaves an untouched value that its rule would refuse out of what it sends: this is why it may, and must."""
    async def work(conn, layer, user):
        for key, kind, at in (("name", "text", 1), ("lanes", "number", 2)):
            await conn.execute("INSERT INTO platform.layer_fields (layer_id, field_key, label, data_type, sort_order, created_by, updated_by) "
                               "VALUES (%s, %s, %s, %s, %s, %s, %s)", (layer, key, key, kind, at, user.id, user.id))
        row = await (await conn.execute(
            f"INSERT INTO assets.{layer} (geom, props, created_by, updated_by) VALUES (ST_SetSRID(ST_MakePoint(-80, 25), 4326), %s, %s, %s) "
            "RETURNING id, row_version::text", (json.dumps({"name": "José Peña", "lanes": 9}), user.id, user.id))).fetchone()
        await conn.execute("UPDATE platform.layer_fields SET constraints = %s WHERE layer_id = %s AND field_key = 'lanes'", (json.dumps({"max": 4}), layer))
        await conn.execute("UPDATE platform.layer_fields SET constraints = %s WHERE layer_id = %s AND field_key = 'name'",
                           (json.dumps({"pattern": _validate_pattern("[a-z ]+")}), layer))

        async def save(version, **sent):
            return await layer_features.update_feature(layer, row[0], layer_features.SlotFeatureUpdate(**sent), conn, user, {}, version)
        saved = await save(row[1], notes="a", props={"name": "José Peña"})  # a format is asked of a new value only
        saved = await save(saved["version"], notes="b", props={})
        kept = await (await conn.execute(f"SELECT notes, props FROM assets.{layer}")).fetchone()
        assert kept == ("b", {"name": "José Peña", "lanes": 9})
        with pytest.raises(HTTPException) as e:  # a range, of every value that is sent
            await save(saved["version"], notes="c", props={"lanes": 9})
        assert (e.value.status_code, e.value.detail) == (422, ["field 'lanes' must be at most 4"])
    _with_a_layer(monkeypatch, work)
