"""The one reading of a date and time (app/datetime_value.py, V123): what it accepts, what it refuses.

Every write door converts through this module, so its refusals are the server's refusals. The negative
cases below are here because this is new parsing of untrusted input: each shape it must refuse is tested.
"""
import math
from datetime import datetime, timedelta, timezone

import pytest

from app import datetime_value as dv


@pytest.mark.parametrize("given, stored", [
    ("2026-12-05T14:30:00Z", "2026-12-05T14:30:00Z"),
    ("2026-12-05t14:30:00z", "2026-12-05T14:30:00Z"),            # RFC 3339 allows lower case
    ("2026-12-05 14:30:00Z", "2026-12-05T14:30:00Z"),            # a space for the T
    ("2026-12-05T14:30Z", "2026-12-05T14:30:00Z"),               # no seconds
    ("2026-12-05T09:30:00-05:00", "2026-12-05T14:30:00Z"),
    ("2026-12-05T09:30:00-0500", "2026-12-05T14:30:00Z"),
    ("2026-12-05T19:30:00+05", "2026-12-05T14:30:00Z"),
    ("2026-12-05T20:00:00+05:30", "2026-12-05T14:30:00Z"),
    ("2026-12-05T14:30:00.999Z", "2026-12-05T14:30:00Z"),        # a fraction is dropped, not rounded
    ("2026-12-05T14:30:00,5Z", "2026-12-05T14:30:00Z"),
    ("2026-12-05T14:30:00.123456789Z", "2026-12-05T14:30:00Z"),
    ("2026-12-05T23:30:00-05:00", "2026-12-06T04:30:00Z"),       # the offset moves the day
    ("1899-01-08T00:00:00Z", "1899-01-08T00:00:00Z"),            # before 1970
    ("0001-01-01T00:00:00Z", "0001-01-01T00:00:00Z"),
    ("0099-06-01T12:00:00Z", "0099-06-01T12:00:00Z"),            # a year below 1000 keeps four digits
    ("9999-12-31T23:59:59Z", "9999-12-31T23:59:59Z"),
    ("2024-02-29T00:00:00Z", "2024-02-29T00:00:00Z"),
])
def test_accepted_spellings(given, stored):
    assert dv.from_text(given) == stored
    assert dv.to_stored(given) == stored


def test_stored_spelling_is_a_fixed_point():
    for s in ("2026-12-05T14:30:00Z", "1899-01-08T00:00:00Z", "0001-01-01T00:00:00Z"):
        assert dv.to_stored(dv.to_stored(s)) == s


@pytest.mark.parametrize("given", [
    "2026-12-05T14:30:00",            # no zone: no way to know which instant was meant
    "2026-12-05 14:30",
    "2026-12-05",                      # a day is not a date and time
    "2026-12-05T14:30:00+",            # half an offset
    "2026-12-05T14:30:00 Z",
    " 2026-12-05T14:30:00Z",           # surrounding space
    "2026-12-05T14:30:00Z ",
    "2026-12-05T14:30:00Z\n",
    "2026-02-30T00:00:00Z",            # not a real day
    "2023-02-29T00:00:00Z",
    "2026-13-01T00:00:00Z",
    "2026-12-05T24:00:00Z",            # 24:00 is not a time here
    "2026-12-05T23:59:60Z",            # nor a leap second
    "2026-12-05T14:60:00Z",
    "2026-12-05T14:30:00+24:00",       # offsets stop short of a day
    "2026-12-05T14:30:00+05:60",
    "0000-01-01T00:00:00Z",            # no year 0
    "10000-01-01T00:00:00Z",           # no fifth digit
    "0001-01-01T00:30:00+01:00",       # lands in year 0 in UTC
    "9999-12-31T23:30:00-01:00",       # lands in year 10000 in UTC
    "2026-12-05T14:30:00.1234567890Z", # a fraction past nine digits
    "２０２６-12-05T14:30:00Z",          # digits from another script
    "2026-12-05T14:30:00Z" + "0" * 30, # past the length cap
    "x" * 10_000,                      # a long string is refused by length, before the pattern
    "",
    "now",
])
def test_refused_text(given):
    with pytest.raises(ValueError):
        dv.from_text(given)
    with pytest.raises(ValueError):
        dv.to_stored(given)


@pytest.mark.parametrize("given", [None, 1733409000000, 1.5, True, [], {}, b"2026-12-05T14:30:00Z"])
def test_to_stored_reads_no_numbers_or_other_kinds(given):
    # Only the ArcGIS door sends milliseconds, and it calls from_epoch_ms itself.
    with pytest.raises(ValueError):
        dv.to_stored(given)


def test_datetime_objects():
    aware = datetime(2026, 12, 5, 9, 30, 15, 999_999, tzinfo=timezone(timedelta(hours=-5)))
    assert dv.to_stored(aware) == "2026-12-05T14:30:15Z"
    with pytest.raises(ValueError):
        dv.to_stored(datetime(2026, 12, 5, 9, 30))  # naive: no zone
    with pytest.raises(ValueError):
        dv.to_stored(datetime(1, 1, 1, 0, 30, tzinfo=timezone(timedelta(hours=1))))


@pytest.mark.parametrize("ms, stored", [
    (0, "1970-01-01T00:00:00Z"),
    (1733409000123, "2024-12-05T14:30:00Z"),       # milliseconds dropped, the time of day kept
    (-1500, "1969-12-31T23:59:58Z"),               # before 1970: counted down, not toward zero
    (-1, "1969-12-31T23:59:59Z"),
    (-2240524800000, "1899-01-01T00:00:00Z"),
    (-2240524800000 + 7 * 86_400_000, "1899-01-08T00:00:00Z"),
    (-62135596800000, "0001-01-01T00:00:00Z"),
    (253402300799999, "9999-12-31T23:59:59Z"),
    (1733409000123.9, "2024-12-05T14:30:00Z"),
])
def test_epoch_ms(ms, stored):
    assert dv.from_epoch_ms(ms) == stored


@pytest.mark.parametrize("ms", [
    -62135596800001, 253402300800000, 10**20, -(10**20),
    math.nan, math.inf, -math.inf, True, False, "1733409000000", None,
])
def test_epoch_ms_refused(ms):
    with pytest.raises(ValueError):
        dv.from_epoch_ms(ms)


def test_round_trip_through_milliseconds():
    # What the ArcGIS door serves (_epoch_ms of the stored text) comes back as the same text.
    from app.routers.geoservices import _epoch_ms

    for s in ("1899-01-08T00:00:00Z", "1969-12-31T23:59:59Z", "2026-12-05T14:30:00Z", "0001-01-01T00:00:00Z"):
        assert dv.from_epoch_ms(_epoch_ms(s)) == s
