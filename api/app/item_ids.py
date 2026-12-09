"""One spelling for an item's id.

Some kinds of item, and every account, are identified by a UUID. A UUID can be written several
ways (capitals, braces, no hyphens, a `urn:uuid:` prefix) and the database reads them all as the
same row. A store that compares TEXT does not: the authorization service, the identity provider,
the metadata table, the favourites table, the administrator audit log and the names of stored files
would each see a differently spelled id as a different thing. So wherever an id of one of these
kinds is used, it is used in its one standard spelling: lower case, with hyphens, as the product
itself hands it out.

How a route gets it. A route does not read such an id from its path as text. It declares the id as
`Depends(path_id(...))`, so the value the handler receives is already in the standard spelling and
the handler never holds what was typed. An id in a request body is declared `UuidText`. A test
walks every registered route and every body model and fails when one takes such an id any other
way.

The rule is applied by KIND, never by what an id looks like. A layer's id and a group's id are text
in their own tables as well, are matched exactly there, and are never touched here; a group's id
that happened to be 32 hex characters must stay as it is.
"""
from __future__ import annotations

import inspect
import re
from typing import Annotated, Any, Callable, Collection
from uuid import UUID

from fastapi import HTTPException, status
from pydantic import AfterValidator

# The authorization model's object types whose id is a UUID, and an account.
UUID_KEYED_KINDS = frozenset(
    {"web_map", "raster", "field_project", "story_map", "dashboard", "report", "user"}
)


# The spellings of a UUID that are read as one: with hyphens or without, in either case, optionally
# inside braces, optionally after `urn:uuid:`. Nothing looser: no spaces, no other digits, no other
# prefix. Text outside these is not an id.
_UUID_SPELLING = re.compile(
    r"(?:urn:uuid:)?(?:(?P<plain>{h}{{8}}-{h}{{4}}-{h}{{4}}-{h}{{4}}-{h}{{12}}|{h}{{32}})"
    r"|\{{(?P<braced>{h}{{8}}-{h}{{4}}-{h}{{4}}-{h}{{4}}-{h}{{12}}|{h}{{32}})\}})".format(h="[0-9a-f]"),
    re.ASCII | re.IGNORECASE,
)


def standard_uuid(value: object) -> str | None:
    """`value` in the standard spelling of a UUID, or None when it is not a UUID at all."""
    if not isinstance(value, (str, UUID)):
        return None
    match = _UUID_SPELLING.fullmatch(str(value))
    if match is None:
        return None
    digits = (match.group("plain") or match.group("braced")).replace("-", "").lower()
    return f"{digits[:8]}-{digits[8:12]}-{digits[12:16]}-{digits[16:20]}-{digits[20:]}"


def canonical_id(kind: str | None, item_id: object) -> str:
    """`item_id` as text, in its standard spelling when `kind` is identified by a UUID. An id of
    such a kind that is not a UUID is returned as typed: it names nothing, and the caller's own
    checks say so."""
    text = str(item_id)
    if kind not in UUID_KEYED_KINDS:
        return text
    return standard_uuid(text) or text


def canonical_ref(ref: str) -> str:
    """A reference as the authorization service takes it (`kind:id`, or `kind:id#relation`), with
    the id in its standard spelling. Anything else (`user:*`, a bare `kind:` prefix, a group or a
    layer) comes back unchanged."""
    kind, colon, rest = ref.partition(":")
    if not colon:
        return ref
    ident, hash_mark, relation = rest.partition("#")
    return f"{kind}:{canonical_id(kind, ident)}{hash_mark}{relation}"


def require_uuid(value: object, not_found: str, *, status_code: int = status.HTTP_404_NOT_FOUND) -> str:
    """`value` in its standard spelling. What is not a UUID names nothing and is refused with
    `not_found`.

    For the few places an id does not arrive as a path parameter of a route that requires a sign-in
    before anything else: a query parameter, or a route that asks for the sign-in inside its
    handler and must do that first. Every other route uses `path_id`."""
    standard = standard_uuid(value)
    if standard is None:
        raise HTTPException(status_code=status_code, detail=not_found)
    return standard


def _as_dependency(door: Callable[..., Any], params: list[inspect.Parameter], hands_over: str) -> Callable[..., Any]:
    # The dependency takes exactly the path parameters named, by the names the path gives them.
    door.__signature__ = inspect.Signature(params)  # type: ignore[attr-defined]
    door.__name__ = f"path_id_{hands_over}"
    door.path_id_params = (hands_over,)  # type: ignore[attr-defined]  # read by the test that walks the routes
    return door


def path_id(
    param: str, not_found: str | None, *, status_code: int = status.HTTP_404_NOT_FOUND
) -> Callable[..., Any]:
    """A dependency that reads the path parameter `param` and hands the handler the id in its
    standard spelling; what is not a UUID is refused with `not_found`.

        web_map_id = path_id("map_id", "web map not found")

        @router.get("/web-maps/{map_id}")
        async def get_web_map(user: User = Depends(get_current_user), map_id: str = Depends(web_map_id)): ...

    Declare it LAST, as above: dependencies run in the order they are written, and a caller who is
    not signed in is to be told so before being told anything about an id.

    A route that already has its own answer for an id that names nothing, and gives it only after
    it has checked who is asking, passes `not_found=None`: text that is not a UUID is then handed on
    as typed and that answer is the one given.

    The dependency is a coroutine function so that it runs inline; a plain function would be handed
    to the worker pool on every request."""

    async def door(**values: str) -> str:
        if not_found is None:
            return standard_uuid(values[param]) or values[param]
        return require_uuid(values[param], not_found, status_code=status_code)

    return _as_dependency(
        door, [inspect.Parameter(param, inspect.Parameter.KEYWORD_ONLY, annotation=str)], param
    )


def kind_path_id(
    kind_param: str = "item_type", id_param: str = "item_id", *,
    not_found: str | None = "item not found",
    kinds: Collection[str] | None = None,
    kind_annotation: Any = str,
) -> Callable[..., Any]:
    """As `path_id`, for a route whose path names the KIND of item as well as its id
    (`/items/{item_type}/{item_id}/...`). The id is put into its standard spelling when the kind is
    identified by a UUID. An id of any other kind (a layer, a group, a kind this function has never
    heard of) is handed on exactly as typed, and the route's own checks decide.

    An id of a UUID-keyed kind that is not a UUID is refused with `not_found`, or handed on as typed
    when `not_found` is None (see `path_id`). `kinds` names the kinds the route serves: an id of
    any other kind is handed on as typed, so the route's own "no such kind" is the answer given.
    `kind_annotation` is the type the route declares for the kind, so the API's description keeps it."""

    async def door(**values: str) -> str:
        kind, item_id = values[kind_param], values[id_param]
        if kind not in UUID_KEYED_KINDS or (kinds is not None and kind not in kinds):
            return item_id
        if not_found is None:
            return standard_uuid(item_id) or item_id
        return require_uuid(item_id, not_found)

    return _as_dependency(
        door,
        [inspect.Parameter(kind_param, inspect.Parameter.KEYWORD_ONLY, annotation=kind_annotation),
         inspect.Parameter(id_param, inspect.Parameter.KEYWORD_ONLY, annotation=str)],
        id_param,
    )


class _OneSpelling:
    """Marks a body field as an id that is put into its standard spelling. Read by the test that
    walks the body models."""

    def __repr__(self) -> str:
        return "ONE_SPELLING"


ONE_SPELLING = _OneSpelling()


def _standard_or_as_typed(value: Any) -> Any:
    return standard_uuid(value) or value


# An id of a UUID-keyed kind in a request body. A UUID in any spelling becomes the standard one. Text
# that is not a UUID is left as typed, on purpose: it names nothing, and each route already has its
# own answer for an id that names nothing.
UuidText = Annotated[str, AfterValidator(_standard_or_as_typed), ONE_SPELLING]


# The doors for the UUID-keyed kinds this API serves from more than one router.
web_map_path_id = path_id("map_id", "web map not found")
raster_path_id = path_id("raster_id", "raster not found")
field_project_path_id = path_id("project_id", "field project not found")
