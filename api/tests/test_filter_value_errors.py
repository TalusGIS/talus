"""A filter value that is not its field's type answers 422 with a sentence, not 500.

The query door compares a range filter (gte/lte/gt/lt) in the field's own type, so a value such as
`not-a-date` on a date field fails in the database. `layer_query.filter_value_errors` turns those
failures into a 422 naming the type the value had to be. These cases run the door's own WHERE against a temporary table
in a transaction that is rolled back; they skip when no database is reachable.
"""
import asyncio
import os

import psycopg
import pytest
from fastapi import HTTPException
from psycopg import sql

from app.routers import layer_query

_DSN = os.environ.get("TEST_DATABASE_URL", "postgresql://talus:changeme@localhost:5432/talusgis")

# Real columns as a layer table has them, and owner fields of each type that casts.
_PROPS = {
    "inspected_on": ("date", None),
    "seen_at": ("datetime", None),
    "count": ("number", None),
    "note": ("text", None),
}
_REAL = {"id", "objectid", "created_at", "props"}


async def _open_or_skip() -> psycopg.AsyncConnection:
    try:
        return await psycopg.AsyncConnection.connect(_DSN, connect_timeout=3)
    except Exception as exc:  # noqa: BLE001 — any connect failure -> skip
        pytest.skip(f"no DB at {_DSN}: {exc.__class__.__name__}")


async def _run(filters: list[str], feature_ids: list[str] | None = None) -> int:
    """Count the rows of a scratch table matching `filters`, the way the features route does."""
    conn = await _open_or_skip()
    try:
        async with conn.cursor() as cur:
            await cur.execute(
                "CREATE TEMP TABLE fv (id uuid PRIMARY KEY, objectid integer, "
                "created_at timestamptz, props jsonb) ON COMMIT DROP"
            )
            await cur.execute(
                "INSERT INTO fv VALUES (gen_random_uuid(), 1, '2026-12-07T14:30:00Z', "
                "'{\"inspected_on\": \"2026-12-07\", \"seen_at\": \"2026-12-07T14:30:00Z\", "
                "\"count\": 3, \"note\": \"x\"}')"
            )
            where_sql, params = layer_query._where(filters, None, feature_ids, _REAL, _PROPS)
            q = sql.SQL("SELECT count(*) FROM pg_temp.fv AS t WHERE {w}").format(w=where_sql)
            with layer_query.filter_value_errors():
                await cur.execute(q, params)
            return (await cur.fetchone())[0]
    finally:
        await conn.rollback()
        await conn.close()


@pytest.mark.parametrize(
    ("spec", "words"),
    [
        ("inspected_on:gte:not-a-date", 'A filter value is not a date, such as 2026-12-07.'),
        ("inspected_on:lte:2026-13-45", 'A filter value is not a real date or time.'),
        ("seen_at:gte:soon", 'A filter value is not a date and time, such as 2026-12-07T14:30:00Z.'),
        ("created_at:lt:junk", 'A filter value is not a date and time, such as 2026-12-07T14:30:00Z.'),
        ("count:gt:abc", 'A filter value is not a number.'),
        ("objectid:gt:1.5", 'A filter value is not a whole number.'),
        ("objectid:gt:99999999999999999999", 'A filter value is out of range for its field.'),
    ],
)
def test_a_value_not_of_the_fields_type_is_a_422_naming_it(spec, words):
    with pytest.raises(HTTPException) as e:
        asyncio.run(_run([spec]))
    assert e.value.status_code == 422
    assert e.value.detail == words


def test_an_id_that_is_not_an_id_matches_nothing():
    # Ids are compared as text, so a value that is not an id is a fair question answered "none".
    assert asyncio.run(_run([], feature_ids=["not-an-id"])) == 0


def test_good_values_still_filter():
    assert asyncio.run(_run(["inspected_on:gte:2026-12-07", "seen_at:lt:2026-12-08T00:00:00Z",
                             "created_at:gte:2026-12-07", "count:gte:3", "objectid:gt:0"])) == 1
    assert asyncio.run(_run(["inspected_on:gt:2026-12-07"])) == 0
    # Text-compared ops never cast, so any value is a fair question with a plain answer.
    assert asyncio.run(_run(["inspected_on:eq:not-a-date", "note:ilike:anything"])) == 0


def test_other_database_errors_are_not_dressed_as_a_bad_filter():
    async def case() -> None:
        conn = await _open_or_skip()
        try:
            async with conn.cursor() as cur:
                with pytest.raises(psycopg.errors.DivisionByZero):
                    with layer_query.filter_value_errors():
                        await cur.execute("SELECT 1/0")
        finally:
            await conn.rollback()
            await conn.close()

    asyncio.run(case())


def test_the_message_never_repeats_the_value():
    # A database message can, in rare cases, quote a stored value rather than the caller's; only the
    # type is passed on, and an unrecognised message is not passed on at all.
    class _Diag:
        message_primary = 'invalid input syntax for type money: "a stored secret"'

    class _Err(Exception):
        diag = _Diag()

    assert layer_query.filter_value_message(_Err()) == "A filter value could not be read as its field's type."
    _Diag.message_primary = 'invalid input syntax for type numeric: "a stored secret"'
    assert layer_query.filter_value_message(_Err()) == "A filter value is not a number."
