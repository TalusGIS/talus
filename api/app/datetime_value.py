"""The one reading of a date and time, for every door that writes one.

A date-and-time field stores its value as text in one spelling: `YYYY-MM-DDTHH:MM:SSZ`, in UTC, to the
second. With a single spelling, sorting the text sorts by time and two equal times are equal text, so
a filter never has to guess. The database refuses any other spelling; this module is what turns the
spellings people and programs actually send into that one, before the write.

What is accepted:
  * ISO 8601 / RFC 3339 text with a `T` or a space between the day and the time, seconds optional,
    an optional fraction of a second (dropped, not rounded: the field keeps whole seconds), and a time
    zone: `Z`, or an offset such as `-05:00`, `-0500` or `-05`.
  * At the ArcGIS door only, a whole number of milliseconds since 1970-01-01 UTC, which is how that
    protocol sends a date. A time before 1970 is a negative number.

A time with no zone is refused. Without one there is no way to know which instant was meant, and the
server keeps no zone of its own to assume. The one exception is a file being imported: the person
importing it is asked which zone its zoneless times are in, and the import door hands that zone in
here for that import alone. A wall time the zone's clocks pass twice (the autumn change) is read as
the first; one they skip (the spring change) is moved forward by the hour skipped.

The input is untrusted. Its length is capped before it is matched, the pattern has no nested
repetition, and every part is range-checked by building a real datetime from it. Years run 0001 to
9999 in UTC; a value that falls outside them once its offset is applied is refused.
"""
from __future__ import annotations

import re
import zoneinfo
from datetime import datetime, timedelta, timezone, tzinfo
from functools import lru_cache
from typing import Any

# The sentence a person sees when a value cannot be read. The field's name goes in front of it.
HUMAN = ("a date and time with a time zone, such as 2026-12-05T14:30:00Z "
         "or 2026-12-05T09:30:00-05:00")

# Longest accepted text: `2026-12-05T14:30:00.123456789+05:30` is 35 characters.
_MAX_LEN = 40

_TEXT = re.compile(
    r"([0-9]{4})-([0-9]{2})-([0-9]{2})[Tt ]([0-9]{2}):([0-9]{2})"
    r"(?::([0-9]{2})(?:[.,][0-9]{1,9})?)?"
    r"(?:([Zz])|([+-])([0-9]{2})(?::?([0-9]{2}))?)?"
)
# The zone part is optional in the pattern so a zoneless time can be recognised and named; whether
# one is accepted is decided below, by whether the caller gave a zone.

# Longest accepted zone name. The server's own list of zones tops out near 30 characters.
_MAX_ZONE_LEN = 64

_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_MIN = datetime(1, 1, 1, tzinfo=timezone.utc)
_MAX = datetime(9999, 12, 31, 23, 59, 59, tzinfo=timezone.utc)
# The milliseconds of _MIN and _MAX, so an out-of-range number is refused before any arithmetic.
_MIN_MS = (_MIN - _EPOCH) // timedelta(milliseconds=1)
_MAX_MS = (_MAX - _EPOCH) // timedelta(milliseconds=1) + 999


def _stored(moment: datetime) -> str:
    utc = moment.astimezone(timezone.utc)
    if not (_MIN <= utc <= _MAX.replace(microsecond=999_999)):
        raise ValueError("outside the years 0001 to 9999")
    # Built by hand: strftime's %Y does not pad a year below 1000 to four digits on every platform.
    return (f"{utc.year:04d}-{utc.month:02d}-{utc.day:02d}"
            f"T{utc.hour:02d}:{utc.minute:02d}:{utc.second:02d}Z")


def _parts(value: str):
    if len(value) > _MAX_LEN:
        raise ValueError("too long to be a date and time")
    m = _TEXT.fullmatch(value)
    if m is None:
        raise ValueError("not a date and time")
    return m.groups()


def _offset(sign: str, off_h: str, off_m: str | None) -> timezone:
    oh, om = int(off_h), int(off_m or 0)
    if oh > 23 or om > 59:
        raise ValueError("not a real time zone offset")
    delta = timedelta(hours=oh, minutes=om)
    return timezone(-delta if sign == "-" else delta)


def from_text(value: str, zone: tzinfo | None = None) -> str:
    """ISO 8601 text -> the stored spelling. A zone written in the text wins; `zone` is used only
    for text that carries none, and with no `zone` such text is refused. Raises ValueError."""
    year, month, day, hour, minute, second, zulu, sign, off_h, off_m = _parts(value)
    if zulu:
        tz: tzinfo = timezone.utc
    elif sign:
        tz = _offset(sign, off_h, off_m)
    elif zone is not None:
        tz = zone
    else:
        raise ValueError("a date and time with no time zone")
    try:
        # fold=0: of a wall time the zone passes twice, the first. A wall time it skips is read with
        # the offset in force before the change, which lands it the skipped hour later.
        moment = datetime(int(year), int(month), int(day), int(hour), int(minute), int(second or 0),
                          tzinfo=tz, fold=0)
    except ValueError:
        raise ValueError("not a real date and time")
    try:
        return _stored(moment)
    except OverflowError:
        raise ValueError("outside the years 0001 to 9999")


def time_shape(value: Any) -> bool | None:
    """For an importer typing a file's columns: None when `value` is not a date and time this module
    reads; True when it is one with its own zone; False when it is one with none (the import must
    then ask which zone the file's times are in). A plain day is not a date and time."""
    if not isinstance(value, str):
        return None
    try:
        year, month, day, hour, minute, second, zulu, sign, off_h, off_m = _parts(value)
        datetime(int(year), int(month), int(day), int(hour), int(minute), int(second or 0))
        if sign:
            _offset(sign, off_h, off_m)
    except ValueError:
        return None
    return bool(zulu or sign)


# Names some systems list beside the zones that are not a place: `localtime` and `posixrules` are links
# to whatever zone this machine is set to (and the server keeps no zone of its own to assume), and
# `Factory` is the database's placeholder for "no zone set".
_NOT_A_PLACE = frozenset({"localtime", "posixrules", "Factory"})


@lru_cache(maxsize=1)
def _zone_names() -> frozenset[str]:
    return frozenset(zoneinfo.available_timezones()) - _NOT_A_PLACE


def zone_named(name: Any) -> tzinfo:
    """A zone a person picked for a file's zoneless times -> the zone. The name is untrusted: it is
    accepted only if it is in the server's own list of zones, so nothing else (a path, say) is ever
    handed to the zone loader. Raises ValueError."""
    if not isinstance(name, str) or not name or len(name) > _MAX_ZONE_LEN:
        raise ValueError("not a time zone name")
    if name == "UTC":
        return timezone.utc
    if name not in _zone_names():
        raise ValueError("not a time zone name")
    return zoneinfo.ZoneInfo(name)


def from_epoch_ms(value: int | float) -> str:
    """Milliseconds since 1970-01-01 UTC (the ArcGIS door's dates) -> the stored spelling. The time of
    day is kept; only a fraction of a second is dropped. Raises ValueError."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("not a number of milliseconds")
    if value != value or value in (float("inf"), float("-inf")):  # NaN or infinite
        raise ValueError("not a number of milliseconds")
    if not (_MIN_MS <= value <= _MAX_MS):
        raise ValueError("outside the years 0001 to 9999")
    # Whole seconds, counted down: -1500 ms is 23:59:58.5 the day before, kept as 23:59:58.
    seconds = int(value // 1000)
    return _stored(_EPOCH + timedelta(seconds=seconds))


def to_stored(value: Any, zone: tzinfo | None = None) -> str:
    """Any value a write door may hand over for a date-and-time field -> the stored spelling.
    Text must carry a zone, and a datetime must be zone-aware, unless the caller passes `zone`: an
    import whose person said which zone the file's zoneless times are in. Numbers are NOT read here:
    only the ArcGIS door sends milliseconds, and it calls from_epoch_ms itself. Raises ValueError."""
    if isinstance(value, str):
        return from_text(value, zone)
    if isinstance(value, datetime):
        if value.tzinfo is None or value.tzinfo.utcoffset(value) is None:
            if zone is None:
                raise ValueError("a date and time with no time zone")
            value = value.replace(tzinfo=zone, fold=0)
        try:
            return _stored(value)
        except OverflowError:
            raise ValueError("outside the years 0001 to 9999")
    raise ValueError("not a date and time")
