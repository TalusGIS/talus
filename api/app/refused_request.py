"""What a caller is told when a request is refused before any handler runs.

The framework checks each request against the shape its route declares. When the request does not
fit, the framework's own answer lists the problems and, with each one, repeats what was sent: the
refused value, or the whole request body when a required member is missing or a rule about the body
as a whole refuses it. A request can carry a password, a token or a whole file. A secret that is
stored write-only must not come back in an answer, where a screen, a proxy log or a bug report can
keep it; and a refused upload must not be sent back in full.

So the answer written here keeps three things for each problem and nothing else:

    type   the kind of problem, from the framework's fixed list ("missing", "string_too_long", ...)
    loc    where it is: "body", then the member's name
    msg    the reason, in words

That is the same list a client already reads, without the members that repeat the request (`input`,
and `ctx`, which can hold a piece of it). `loc` can hold a member name the caller made up, and `msg`
can quote a short piece of a refused value, so each is cut to a fixed length: no one piece can carry
a file or a long secret. A rule that judges a secret must not quote it in its reason; the test
beside this module holds the members that are secrets to that.

A request can be wrong in very many places at once (a body with thousands of members the route does
not know gets one problem for each), so the list stops after a fixed number of problems. The answer
to a refused request stays small whatever was sent; a caller that fixes what is listed and sends
again is told the rest.

This is the answer for every route, including routes added later and routers included from another
module, because it replaces the framework's default for the whole application. A handler that writes
its own refusal is not affected. An application mounted inside this one would answer for itself, and
so would a WebSocket route; there is none, and the test fails if one is added.
"""
from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

# The longest `msg`, and the longest single part of `loc`, sent back.
KEEP = 200
# The most problems listed in one answer: the first ones, in the framework's order.
MOST = 100
_CUT = "…"


def _short(value: object) -> str:
    text = value if isinstance(value, str) else str(value)
    return text if len(text) <= KEEP else text[: KEEP - len(_CUT)] + _CUT


def _loc_part(part: object) -> str | int:
    # A position in a list is a number and stays one; `bool` is not a position.
    if isinstance(part, int) and not isinstance(part, bool):
        return part
    return _short(part)


def problems(exc: RequestValidationError) -> list[dict]:
    """The list sent back: `type`, `loc` and `msg` for each of the first `MOST` problems, and no
    other member."""
    out = []
    for err in exc.errors()[:MOST]:
        out.append({
            "type": _short(err.get("type", "")),
            "loc": [_loc_part(p) for p in (err.get("loc") or ())],
            "msg": _short(err.get("msg", "")),
        })
    return out


async def request_refused(_request: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": problems(exc)})
