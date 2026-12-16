"""Colouring a layer by number range: the stored shape, and the edges the server works out.

The query cases run against a temporary table in a transaction that is rolled back; they skip when
no database is reachable. They read the field through the route's own expression (`_number_expr`),
so what is tested is what the route runs.
"""
import asyncio
import math
import os
import uuid

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg import sql
from pydantic import ValidationError

from app.auth import _validated_claims, get_current_user
from app.db import get_db
from app.models.user import User
from app.routers import symbology
from app.routers.field_projects import _resolve_renderer
from app.routers.symbology import Renderer, _cut_numbers, _equal_steps, _number_expr, _usable_edges

_DSN = os.environ.get("TEST_DATABASE_URL", "postgresql://talus:changeme@localhost:5432/talusgis")


def _style(*edges, **extra):
    colors = ["#111111", "#222222", "#333333", "#444444", "#555555", "#666666",
              "#777777", "#888888", "#999999", "#aaaaaa", "#bbbbbb"]
    return {
        "type": "classBreaks",
        "field": "year_built",
        "breaks": [{"min": e, "color": colors[i]} for i, e in enumerate(edges)],
        "default": {"color": "#cccccc", "label": "No value"},
        **extra,
    }


# --- the stored shape -----------------------------------------------------------------------


@pytest.mark.parametrize("edges", [(None, 1950, 1980), (1800, 1950, 1980), (-5.5, 0)])
def test_a_range_style_is_stored_as_sent(edges):
    stored = Renderer(**_style(*edges, lineWidth=3, visibleMinZoom=12)).to_storage()
    assert [b["min"] for b in stored["breaks"]] == list(edges)
    assert stored["type"] == "classBreaks" and stored["field"] == "year_built"
    assert (stored["lineWidth"], stored["visibleMinZoom"]) == (3, 12)
    assert "stops" not in stored and "symbol" not in stored
    assert Renderer(**stored).to_storage() == stored


@pytest.mark.parametrize(
    "edges",
    [
        (None,),  # one range colours nothing by number
        tuple(range(11)),  # more than ten
        (None, 1980, 1950),  # falling
        (None, 1950, 1950),  # the same edge twice
        (None, 1950, None),  # only the first may be open
        (1990, 1950, 1980),  # the start above the next edge
        (None, float("nan")),
        (None, float("inf")),
    ],
)
def test_ranges_that_cannot_be_drawn_are_refused(edges):
    with pytest.raises(ValidationError):
        Renderer(**_style(*edges))


def test_a_range_style_needs_its_field_hex_colours_and_short_labels():
    with pytest.raises(ValidationError):
        Renderer(**{**_style(None, 1), "field": None})
    with pytest.raises(ValidationError):
        Renderer(**{**_style(None, 1), "breaks": [{"color": "red"}, {"min": 1, "color": "#222222"}]})
    with pytest.raises(ValidationError):
        Renderer(**{**_style(None, 1), "breaks": [{"color": "#111111", "label": "x" * 101}, {"min": 1, "color": "#222222"}]})


def test_a_field_project_takes_the_middle_range_and_warns():
    color, _, flattened, _ = _resolve_renderer("#123456", _style(None, 10, 20))
    assert (color, flattened) == ("#222222", True)  # never the gray "no value" default


# --- the edges ------------------------------------------------------------------------------


def test_equal_steps_read_as_round_numbers():
    assert _equal_steps(0, 100, 3) == [33.0, 67.0]
    assert _equal_steps(0, 1, 4) == [0.25, 0.5, 0.75]
    assert _equal_steps(5, 5, 4) == []


def test_an_edge_at_the_lowest_number_or_repeated_is_left_out():
    assert _usable_edges([0.0, 0.0, 5.0, 5.0, 9.0], 0.0) == [5.0, 9.0]


class _Fields:
    """Answers the field lookups `_number_expr` makes, so it hands back the expression the route would
    run: `n` an owner-defined number field (kept in `props`), `amount` a `numeric` column."""

    class _Cur:
        def __init__(self, field: str):
            self._field = field
            self._row = None

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def execute(self, statement, params=None):
            props = self._field == "n"
            if "SELECT 1 FROM platform.layer_fields" in statement:
                self._row = (1,) if props else None
            elif "SELECT data_type FROM platform.layer_fields" in statement:
                self._row = ("number",) if props else None
            elif "SELECT 1 FROM information_schema.columns" in statement:
                self._row = None if props else (1,)
            elif "SELECT data_type FROM information_schema.columns" in statement:
                self._row = None if props else ("numeric",)
            else:  # pragma: no cover - the route makes no other lookup
                raise AssertionError(f"unexpected statement: {statement}")

        async def fetchone(self):
            return self._row

    def __init__(self, field: str):
        self._field = field

    def cursor(self, *a, **kw):
        return self._Cur(self._field)


async def _cut_rows(rows: list[tuple[str | None, str | None]], field: str, *, classes, method, start):
    """Cut a temporary table's rows (a JSON `props` value and a `numeric` value, each as written) with the
    route's own expression for `field` and its own query."""
    try:
        conn = await psycopg.AsyncConnection.connect(_DSN, connect_timeout=3)
    except Exception as exc:  # noqa: BLE001 — any connect failure -> skip
        pytest.skip(f"no database: {exc.__class__.__name__}")
    try:
        async with conn.cursor() as cur:
            await cur.execute("CREATE TEMP TABLE nr (props jsonb, amount numeric) ON COMMIT DROP")
            for props, amount in rows:
                await cur.execute("INSERT INTO nr VALUES (%s::jsonb, %s::numeric)", (props, amount))
            expr, params = await _number_expr(_Fields(field), "tal_0000abcd", field)
            return await _cut_numbers(cur, sql.SQL("pg_temp.nr"), expr, params, classes, method, start)
    finally:
        await conn.rollback()
        await conn.close()


async def _cut(values: list[str], *, classes=5, method="groups", start=None):
    """Cut the JSON values given (as written) with the door's own query."""
    rows = [('{"n": ' + v + "}", None) for v in values]
    return await _cut_rows(rows, "n", classes=classes, method=method, start=start)


async def _cut_column(values: list[str], *, classes=5, method="groups", start=None):
    """Cut the numbers given (as written) from a `numeric` column with the door's own query."""
    return await _cut_rows([(None, v) for v in values], "amount", classes=classes, method=method, start=start)


def test_groups_hold_the_same_number_of_records():
    got = asyncio.run(_cut([str(i) for i in range(1, 11)]))
    assert got["edges"] == [3, 5, 7, 9]  # 1-2, 3-4, 5-6, 7-8, 9-10: an edge belongs to the range above it
    assert (got["min"], got["max"], got["count"], got["blank"], got["below"]) == (1, 10, 10, 0, 0)


def test_blanks_and_text_are_counted_apart_never_as_zero():
    got = asyncio.run(_cut(["null", '""', '"n/a"', '"7"', "4", "8"], classes=2))
    assert (got["min"], got["count"], got["blank"]) == (4, 2, 4)
    assert got["edges"] == [8]


def test_a_start_leaves_the_placeholder_zeros_out_of_the_groups():
    values = ["0"] * 6 + ["1950", "1960", "1970", "1980"]
    assert asyncio.run(_cut(values, classes=2))["edges"] == [1950]  # zeros take the first group
    got = asyncio.run(_cut(values, classes=2, start=1))
    assert (got["edges"], got["below"], got["min"]) == ([1970], 6, 0)


def test_many_records_with_one_number_make_fewer_ranges():
    assert asyncio.run(_cut(["3"] * 10))["edges"] == []
    assert asyncio.run(_cut(["3"] * 9 + ["5"]))["edges"] == [5]
    assert asyncio.run(_cut(["3"] * 5 + ["5"] * 5))["edges"] == [5]


def test_nothing_to_cut():
    for method in ("groups", "steps"):
        assert asyncio.run(_cut(["null"], method=method))["edges"] == []
        assert asyncio.run(_cut(["1", "2"], method=method, start=50))["edges"] == []
        assert asyncio.run(_cut([], method=method))["count"] == 0


def test_steps_from_a_start_that_is_itself_a_number_in_the_layer():
    # The start is the first number at or above it, so the steps run from there either way.
    got = asyncio.run(_cut(["0", "20", "100"], classes=4, method="steps", start=20))
    assert (got["edges"], got["first"], got["below"]) == ([40, 60, 80], 20, 1)


def test_steps_count_from_the_first_number_at_or_above_the_start():
    # Parcels by year built: many a 0 for "not known", real years from 1874. A start of 1 keeps the 0s
    # out, and the steps divide the years, not 1 to 2025 (which put every real year in the top range).
    years = ["1874", "1880", "1902", "1931", "1950", "1968", "1990", "2011", "2025"]
    got = asyncio.run(_cut(["0"] * 30 + years, classes=5, method="steps", start=1))
    assert got["edges"] == [1904, 1934, 1965, 1995]
    assert (got["first"], got["min"], got["max"], got["below"]) == (1874, 0, 2025, 30)
    # with no start, the steps count from the lowest number, as before
    got = asyncio.run(_cut(["0"] * 30 + years, classes=5, method="steps"))
    assert (got["edges"], got["first"]) == ([400, 810, 1220, 1620], 0)


def test_the_answer_names_the_first_number_at_or_above_the_start():
    for method in ("groups", "steps"):
        assert asyncio.run(_cut(["0", "0", "7", "9"], method=method, start=3))["first"] == 7
        assert asyncio.run(_cut(["4", "9"], method=method))["first"] == 4
        assert asyncio.run(_cut(["1", "2"], method=method, start=50))["first"] is None
        assert asyncio.run(_cut(["null"], method=method))["first"] is None


# --- a number past what a double holds ------------------------------------------------------

_PAST_A_DOUBLE = [
    "1" + "0" * 309,  # a whole number of 310 digits
    "1" + "0" * 400,  # what a calculation gives for 1e200 x 1e200
    "-1" + "0" * 400,
    "1e-400",  # so small it rounds to nothing
]


@pytest.mark.parametrize("method", ["groups", "steps"])
def test_a_number_past_a_double_reads_as_no_number(method):
    got = asyncio.run(_cut(_PAST_A_DOUBLE + ["5", "7", "null"], classes=2, method=method))
    assert (got["min"], got["max"], got["count"], got["blank"]) == (5, 7, 2, 5)
    assert got["edges"] == ([7] if method == "groups" else [6])


@pytest.mark.parametrize("method", ["groups", "steps"])
def test_a_numeric_column_past_a_double_reads_as_no_number(method):
    got = asyncio.run(_cut_column(["1e400", "-1e400", "1e-400", "3", "9", None], classes=2, method=method))
    assert (got["min"], got["max"], got["count"], got["blank"]) == (3, 9, 2, 4)
    assert got["edges"] == ([9] if method == "groups" else [6])


def test_ordinary_numbers_in_a_numeric_column_are_read():
    got = asyncio.run(_cut_column(["0.5", "-2", "1e299", "1e-300"], classes=2))
    assert (got["min"], got["max"], got["count"], got["blank"]) == (-2, 1e299, 4, 0)


# --- where a range may start ----------------------------------------------------------------


@pytest.mark.parametrize(
    "edges",
    [(-1e307, 0), (-1e300, 0), (None, 0, 1e300), (None, 5, 1.5e308), (None, -1e300)],
)
def test_a_range_cannot_start_out_where_open_ends_are_written(edges):
    with pytest.raises(ValidationError, match="above -1e300 and below 1e300"):
        Renderer(**_style(*edges))


def test_a_range_may_start_just_inside_the_open_ends():
    stored = Renderer(**_style(-9.99e299, 0, 9.99e299)).to_storage()
    assert [b["min"] for b in stored["breaks"]] == [-9.99e299, 0, 9.99e299]


@pytest.fixture
def route_client():
    """The symbology routes, signed in, with a database that fails the test if it is used: the checks
    asked about here are made before the route reads anything."""

    class _Untouchable:
        def __getattr__(self, name):
            raise AssertionError(f"the database was used ({name})")

    async def db():
        yield _Untouchable()

    app = FastAPI()
    app.include_router(symbology.router)
    app.dependency_overrides[get_db] = db
    app.dependency_overrides[_validated_claims] = lambda: None
    app.dependency_overrides[get_current_user] = lambda: User(
        id=uuid.uuid4(), username="u", email="u@example.org", display_name="U"
    )
    return TestClient(app)


@pytest.mark.parametrize("start", ["1e300", "-1e300", "-1e307", "1.7e308"])
def test_the_route_refuses_a_start_out_where_open_ends_are_written(route_client, start):
    r = route_client.get(f"/layers/tal_0000abcd/number-ranges/n?start={start}")
    assert r.status_code == 422, r.text
    assert "above -1e300 and below 1e300" in r.text


@pytest.mark.parametrize("start", ["-9.99e299", "0", "1950"])
def test_the_route_takes_a_start_inside_the_open_ends(route_client, start):
    # Past the parameter checks, a layer id of the wrong shape is refused before the database is asked.
    assert route_client.get(f"/layers/nope/number-ranges/n?start={start}").status_code == 404


def test_no_edge_is_offered_out_where_open_ends_are_written():
    assert _usable_edges([5.0, 2e300], 0.0) == [5.0]
    assert _usable_edges([-3e300, 5.0], -5e300) == [5.0]
    got = asyncio.run(_cut(["1", "2", "3", "5" + "0" * 300], classes=4))
    assert (got["edges"], got["count"]) == ([2, 3], 4)


# --- minus zero -----------------------------------------------------------------------------


@pytest.mark.parametrize("low, high, classes", [(-1.0001, 1, 2), (-25, 24, 2)])
def test_equal_steps_never_give_minus_zero(low, high, classes):
    edges = _equal_steps(low, high, classes)
    assert 0.0 in edges
    assert all(math.copysign(1.0, e) == 1.0 for e in edges if e == 0)
