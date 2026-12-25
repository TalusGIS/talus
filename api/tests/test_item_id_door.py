"""Every route is handed a UUID-keyed id in its one standard spelling.

Some kinds of item, and every account, are identified by a UUID, which can be typed several ways.
The database reads them all as the same row; the authorization service, the identity provider and
the names of stored files compare text. So a route never reads such an id from its path as text: it
declares the id as `Depends(path_id(...))` (app/item_ids.py) and is handed the standard spelling.
An id in a request body is declared `UuidText`.

What is here:

  the door itself
  * hand on the id as typed                               -> test_the_door_hands_on_the_standard_spelling
  * make it a plain function (it would queue behind the
    worker pool on every request)                         -> test_the_door_runs_inline
  * accept what is not a UUID, or what a looser reader
    would take for one                                    -> test_the_door_refuses_what_is_not_a_uuid
  * refuse where a route keeps its own answer             -> test_the_door_can_leave_the_answer_to_the_route,
                                                             test_the_by_kind_door_can_leave_the_answer_to_the_route
  * touch a layer's or a group's id on a by-kind route    -> test_the_by_kind_door_touches_only_uuid_keyed_kinds
  * answer for a kind the route does not serve            -> test_the_by_kind_door_leaves_a_kind_the_route_does_not_serve_to_the_route
  * leave a body id as typed                              -> test_a_body_id_is_put_into_the_standard_spelling

  every registered route (asked of FastAPI; no database, no server)
  * take one of these ids from the path as text           -> test_every_path_id_comes_through_the_door
  * add a path parameter nobody has said is text          -> test_every_path_id_comes_through_the_door
  * run the door before the sign-in                       -> test_the_door_is_declared_after_everything_else
  * leave a name on a list that no route uses             -> test_the_written_lists_name_only_what_exists
  * add a body field that looks like an id, as plain text -> test_every_body_id_is_marked_or_named
  * the walk itself stops seeing one of these             -> test_the_walk_reports_each_kind_of_mistake

  the authorization calls pass on exactly what they are handed
  * change a spelling inside them                         -> test_the_authorization_calls_pass_on_what_they_are_handed

  what a route does with an id typed oddly (real share and ownership functions, a stand-in service)
  * shares set with the map's id in capitals              -> test_shares_set_with_the_id_typed_oddly_end_as_asked
  * ownership handed over, both ids in capitals           -> test_a_transfer_typed_oddly_leaves_exactly_one_owner
  * the last administrator, id in capitals                -> test_the_last_administrator_is_kept_however_the_id_is_typed
  * a successor's id in capitals                          -> test_a_body_id_is_put_into_the_standard_spelling
  * group members and group items                         -> test_group_members_and_items_are_looked_up_in_one_spelling
  * a raster named in a web map                           -> test_a_raster_named_in_a_web_map_is_kept_in_one_spelling
  * WMTS and WCS, and the sign-in asked for first         -> test_the_desktop_protocols_ask_about_the_standard_spelling
  * a field project's file                                -> test_the_field_project_file_asks_for_the_sign_in_then_the_id
  * the sign-in comes before anything about the id        -> test_a_caller_who_is_not_signed_in_is_told_so_first
  * who is asking is checked before a group route says
    anything about an id                                  -> test_a_group_route_checks_who_is_asking_before_the_id
  * a kind the route does not serve keeps its answer      -> test_a_kind_the_route_does_not_serve_keeps_its_answer
  * the public raster page's one answer                   -> test_the_public_raster_page_keeps_its_one_answer
  * the API's description of a by-kind route              -> test_the_description_keeps_the_kinds_a_route_takes

The walk is written so another tree's routes can be held to it (`path_problems`, `order_problems`,
`body_problems` take the app and the lists).
"""
import asyncio
import inspect
import re
import typing
from types import SimpleNamespace
from uuid import UUID

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from pydantic import AfterValidator, BaseModel

from app import authz, item_ids
from app.db import get_db
from app.item_ids import ONE_SPELLING, UuidText, kind_path_id, path_id, require_uuid, standard_uuid
from app.routers import field_projects, groups, open_data, ownership, users, wcs, web_maps, wmts
from door_call import through_door
from test_route_inventory import PREFIX, _inventory, _registered, reaches

_ID = "0a0a0a0a-0a0a-4a0a-8a0a-0a0a0a0a0a0a"
_OTHER = "0b0b0b0b-0b0b-4b0b-8b0b-0b0b0b0b0b0b"
_USER = "11111111-1111-4111-8111-11111111abcd"
_NEW = "22222222-2222-4222-8222-22222222cdef"
_SPELLINGS = (_ID.upper(), "{" + _ID + "}", _ID.replace("-", ""), "urn:uuid:" + _ID, _ID)
_NOT_IDS = ("", "not-an-id", "0a0a0a0a", "tal_0a0a0a0a", _ID + "0", "*")
# Text a looser reader would take for a UUID. None of it is one here.
_NOT_QUITE_IDS = (
    " " + _ID, _ID + "\n", "0x" + _ID.replace("-", "")[2:], "+" + _ID.replace("-", "")[1:],
    _ID.replace("-", "_", 1), "{" + _ID, _ID + "}", "uuid:" + _ID, "urn:" + _ID,
    "0a0a-0a0a0a0a4a0a8a0a0a0a0a0a0a0a", "\u0661" + _ID[1:], _ID.replace("-", "") + "-",
)
_HEX_SLUG = "deadbeefdeadbeefdeadbeefdeadbeef"  # a group's id that happens to read as a UUID


def _run(coro):
    try:
        return asyncio.run(coro)
    except HTTPException as exc:
        return exc


# ---- the door itself -----------------------------------------------------------------------------


def _through(door, **typed):
    return _run(door(**typed))


def test_the_door_hands_on_the_standard_spelling():
    door = path_id("thing_id", "thing not found")
    assert list(inspect.signature(door).parameters) == ["thing_id"]  # it reads that path parameter, and only it
    assert door.path_id_params == ("thing_id",)
    for typed in _SPELLINGS + ("URN:UUID:{" + _ID.upper() + "}", "{" + _ID.replace("-", "") + "}"):
        assert _through(door, thing_id=typed) == _ID
        assert require_uuid(typed, "x") == _ID
        assert standard_uuid(typed) == _ID
    for shared in (item_ids.web_map_path_id, item_ids.raster_path_id, item_ids.field_project_path_id):
        name = shared.path_id_params[0]
        assert _through(shared, **{name: _ID.upper()}) == _ID


def test_the_door_runs_inline():
    """A dependency that is a plain function is handed to the worker pool on every request, behind
    whatever else is queued there. The door is a coroutine function, so it is not."""
    for door in (path_id("x", "y"), path_id("x", None), kind_path_id(), kind_path_id(not_found=None),
                 item_ids.web_map_path_id, item_ids.raster_path_id, item_ids.field_project_path_id):
        assert inspect.iscoroutinefunction(door)


def test_the_door_refuses_what_is_not_a_uuid():
    door = path_id("thing_id", "thing not found")
    other = path_id("thing_id", "invalid thing id", status_code=400)
    for typed in _NOT_IDS + _NOT_QUITE_IDS:
        assert standard_uuid(typed) is None, typed
        refused = _through(door, thing_id=typed)
        assert isinstance(refused, HTTPException) and (refused.status_code, refused.detail) == (404, "thing not found")
        refused = _through(other, thing_id=typed)
        assert isinstance(refused, HTTPException) and (refused.status_code, refused.detail) == (400, "invalid thing id")
    for not_text in (None, 42, b"0a0a"):
        assert standard_uuid(not_text) is None


def test_the_door_can_leave_the_answer_to_the_route():
    door = path_id("thing_id", None)
    assert _through(door, thing_id="{" + _ID + "}") == _ID
    for typed in _NOT_IDS + _NOT_QUITE_IDS:
        assert _through(door, thing_id=typed) == typed  # handed on as typed; the route's own check answers


def test_the_by_kind_door_touches_only_uuid_keyed_kinds():
    door = kind_path_id()
    assert door.path_id_params == ("item_id",)
    for kind in item_ids.UUID_KEYED_KINDS:
        assert _through(door, item_type=kind, item_id=_ID.upper()) == _ID
        refused = _through(door, item_type=kind, item_id="not-an-id")
        assert isinstance(refused, HTTPException) and (refused.status_code, refused.detail) == (404, "item not found")
    for kind in ("layer", "group", "external", "no-such-kind"):
        for typed in ("tal_1A2B3C4D", "xref_0a0b0c0d", _HEX_SLUG, _ID.upper(), "not-an-id"):
            assert _through(door, item_type=kind, item_id=typed) == typed


def test_the_by_kind_door_can_leave_the_answer_to_the_route():
    door = kind_path_id(not_found=None)
    assert _through(door, item_type="web_map", item_id="{" + _ID + "}") == _ID
    assert _through(door, item_type="web_map", item_id="not-an-id") == "not-an-id"  # the route's own check answers
    assert _through(door, item_type="layer", item_id="tal_1A2B3C4D") == "tal_1A2B3C4D"


def test_the_by_kind_door_leaves_a_kind_the_route_does_not_serve_to_the_route():
    door = kind_path_id(kinds={"layer", "web_map"})
    assert _through(door, item_type="web_map", item_id=_ID.upper()) == _ID
    refused = _through(door, item_type="web_map", item_id="not-an-id")
    assert isinstance(refused, HTTPException) and refused.status_code == 404
    # a report is identified by a UUID, but this route does not serve reports: its "no such kind" answers
    for typed in ("not-an-id", _ID.upper()):
        assert _through(door, item_type="report", item_id=typed) == typed
    # the kind keeps the type the route declares for it
    literal = typing.Literal["layer", "web_map"]
    assert inspect.signature(kind_path_id(kind_annotation=literal)).parameters["item_type"].annotation == literal


def test_a_body_id_is_put_into_the_standard_spelling():
    class Body(BaseModel):
        one: UuidText
        many: list[UuidText] = []
        maybe: UuidText | None = None

    body = Body(one=_ID.upper(), many=["{" + _ID + "}", "not-an-id"], maybe=_ID.replace("-", ""))
    assert (body.one, body.many, body.maybe) == (_ID, [_ID, "not-an-id"], _ID)  # not an id: left for the route to refuse
    assert Body(one="x").maybe is None
    # the bodies that name an account or an item
    assert ownership.TransferRequest(newOwnerId=_NEW.upper()).newOwnerId == _NEW
    assert users.ReassignRequest(successor_id="{" + _NEW + "}").successor_id == _NEW
    assert groups.MembersAdd(user_ids=[_USER.upper(), _NEW]).user_ids == [_USER, _NEW]
    assert groups.TransferOwner(user_id=_USER.upper()).user_id == _USER
    assert groups.ItemRef(item_type="web_map", id=_ID.upper()).id == _ID
    assert groups.ItemRef(item_type="raster", id="{" + _ID + "}").id == _ID
    assert groups.ItemRef(item_type="layer", id="tal_1A2B3C4D").id == "tal_1A2B3C4D"
    assert groups.ItemRef(item_type="layer", id=_ID.upper()).id == _ID.upper()  # a layer's id is never touched


# ---- every registered route ----------------------------------------------------------------------

# Path parameters that must reach their handler through the door.
MUST_COME_THROUGH_THE_DOOR = frozenset({"map_id", "raster_id", "project_id", "user_id", "item_id"})

# Path parameters that are NOT put through the door: the reason, and where. `None` means on any
# route; otherwise the parameter is excused only on routes whose path starts with one of the
# prefixes, so the same name on a new route elsewhere has to be decided again. A path parameter that
# is text, is not handed over by the door and is not excused here fails the test.
_OWN_UUID = "a UUID its own router reads into a UUID value and uses only as that"
NOT_THROUGH_THE_DOOR: dict[str, tuple[str, tuple[str, ...] | None]] = {
    "layer_id": ("a layer's, view's or table's id is text and is matched exactly", None),
    "group_id": ("a group's id is text and is matched exactly", None),
    "item_type": ("the kind of item, not an id", None),
    "ref_id": ("an outside-service item's id is text and is matched exactly", ("/external-refs/",)),
    "view_id": ("a layer view's id is a layer's id", ("/layer-views/",)),
    "table_id": ("a table's id is a layer's id", ("/layer-views/join-tables/",)),
    "source_id": ("a layer's id on the layer-view routes; on the web-source routes, " + _OWN_UUID,
                  ("/layer-views/sources/", "/web-sources/")),
    "feature_id": ("a feature's id inside one layer, matched by the database",
                   ("/ogc/collections/", "/ogc-auth/collections/")),
    "slot": ("a tile slot's name", ("/tiles/",)),
    "ticket": ("not an id: a one-use download link, random text that is hashed before anything is looked up",
               ("/export-download/",)),
    "filename": ("a file's name", ("/esri/layers/", "/esri-auth/layers/")),
    "field": ("a column's name", ("/layers/",)),
    "schema": ("a schema's name in another database", ("/sql-connections/",)),
    "table": ("a table's name in another database", ("/sql-connections/",)),
    "client_id": ("a service account's client id is text and is matched exactly", ("/service-accounts/",)),
    "cid": (_OWN_UUID, ("/sql-connections/",)),
    "pid": (_OWN_UUID, ("/sql-pulls/",)),
    "rid": (_OWN_UUID, ("/sql-pull-runs/",)),
    "gid": (_OWN_UUID, ("/geocoders/",)),
    "host_id": (_OWN_UUID, ("/admin/web-source-hosts/",)),
    "run_id": (_OWN_UUID, ("/web-source-runs/",)),
    "job_id": ("a job's id, matched by the database; a job is not one of the UUID-keyed kinds",
               ("/import-jobs/", "/geocode/batch/jobs/")),
    "token_id": ("an access token's id, compared as text with the one stored spelling", ("/me/tokens/",)),
}

# Routes that ask for the sign-in inside the handler and so check the id there, after it, by calling
# `require_uuid`. Each names the path parameter. (A route that asks for its sign-in in the handler
# may not use a door: the door would answer first.)
ID_CHECKED_IN_HANDLER: dict[str, str] = {
    "GET /field-projects/{project_id}/archive": "project_id",
    "GET /wmts/1.0.0/{raster_id}/default/GoogleMapsCompatible/{z}/{y}/{x}.png": "raster_id",
    "GET /wmts-auth/1.0.0/{raster_id}/default/GoogleMapsCompatible/{z}/{y}/{x}.png": "raster_id",
}

# Body fields that look like an id, are text, and are NOT put into one spelling, with the reason.
# Keyed by the field's name, or by "Model.field" where the name alone does not say.
BODY_ID_NOT_ONE_SPELLING: dict[str, str] = {
    "layerId": "a layer's id is text and is matched exactly",
    "sourceLayerId": "a layer's id", "joinTableId": "a layer's id", "relatedTableId": "a layer's id",
    "featureIds": "features of one layer, matched by the database",
    "domainId": "a custom domain's id, matched by the database",
    "GeocoderTestRequest.id": "a geocoder's id, compared as text with the one stored spelling; "
                              "a geocoder is not one of the UUID-keyed kinds",
    "ItemRef.id": "put into one spelling by kind in the model's own validator (a layer's id is left alone)",
}

# What a path parameter may be declared as and count as "not text".
_NOT_TEXT = (int, float, bool, UUID)


def _flat(dependant):
    yield dependant
    for sub in dependant.dependencies:
        yield from _flat(sub)


def _in_the_order_they_run(dependant):
    """A route's dependencies in the order they are resolved: each one after the ones it needs."""
    for sub in dependant.dependencies:
        yield from _in_the_order_they_run(sub)
        yield sub.call


def _routes(app, owner: str):
    """(key, the route as written, its dependant as registered) for each API route under /api/v1
    whose handler's module starts with `owner`. (Every such route is also answered at the root by
    the same handler behind the same dependencies; the route-list test holds the two together.)"""
    for written, registered in _registered(app):
        if not isinstance(written, APIRoute):
            continue
        path = getattr(registered, "path", None) or written.path
        if not (path.startswith(PREFIX + "/") and (written.endpoint.__module__ or "").startswith(owner)):
            continue
        methods = set(getattr(registered, "methods", None) or written.methods or ())
        if "GET" in methods:
            methods.discard("HEAD")
        dependant = getattr(registered, "dependant", None) or written.dependant
        yield f"{'|'.join(sorted(methods))} {path[len(PREFIX):]}", written, dependant


def _is_a_door(call) -> bool:
    return bool(getattr(call, "path_id_params", ()))


def _doors(dependant):
    """{path parameter: the door that hands it over} for one route."""
    found = {}
    for sub in _flat(dependant):
        for name in getattr(sub.call, "path_id_params", ()):
            found[name] = sub.call
    return found


def _is_text(field) -> bool:
    """Anything that is not plainly a number, a boolean or a UUID value is text: `str`, a
    constrained or renamed string, a choice of strings."""
    annotation = field.field_info.annotation
    return not (isinstance(annotation, type) and issubclass(annotation, _NOT_TEXT))


def _excused(name, path, not_through_the_door) -> bool:
    if name not in not_through_the_door:
        return False
    _reason, prefixes = not_through_the_door[name]
    return prefixes is None or any(path.startswith(prefix) for prefix in prefixes)


# The id checked in the handler: its result has to be what the handler goes on to use.
_CHECKED_HERE = r"\b{name} = require_uuid\({name}\b"


def path_problems(app, owner, *, must, not_through_the_door, checked_in_handler,
                  sign_in_checked_in_handler=frozenset()) -> list[str]:
    out = []
    for key, written, dependant in _routes(app, owner):
        path = key.split(" ", 1)[1]
        doors = _doors(dependant)
        # every place the route itself reads the parameter from the path as it was typed: the
        # handler, or a dependency that is not a door
        typed_by = {f.name for sub in _flat(dependant) if not _is_a_door(sub.call) for f in sub.path_params}
        if doors and key in sign_in_checked_in_handler:
            out.append(f"{key}: asks for its sign-in inside the handler, so a door would answer first; "
                       "check the id in the handler with require_uuid and name the route in ID_CHECKED_IN_HANDLER")
        if doors and reaches(written.endpoint, ".path_params"):
            out.append(f"{key}: takes an id through the door and also reads the request's path parameters")
        for name in re.findall(r"{(\w+)(?::\w+)?}", path):
            fields = [f for sub in _flat(dependant) for f in sub.path_params if f.name == name]
            if checked_in_handler.get(key) == name:
                pattern = re.compile(_CHECKED_HERE.format(name=re.escape(name)))
                if name in doors or not reaches(written.endpoint, pattern):
                    out.append(f"{key}: listed as checking {{{name}}} in its handler, but it "
                               + ("takes it through the door" if name in doors
                                  else f"never does `{name} = require_uuid({name}, ...)`"))
                continue
            if name in doors:
                if name in typed_by:
                    out.append(f"{key}: {{{name}}} comes through the door AND is read as typed by the "
                               "handler or by another dependency")
                continue
            if name in must:
                out.append(f"{key}: {{{name}}} must be declared Depends(path_id(...)), so the handler is "
                           "handed the id in its standard spelling")
            elif not fields:
                out.append(f"{key}: {{{name}}} is in the path and nothing reads it")
            elif any(_is_text(f) for f in fields) and not _excused(name, path, not_through_the_door):
                out.append(f"{key}: {{{name}}} is text. If it is a UUID-keyed id, hand it over with "
                           "Depends(path_id(...)); if it is text on purpose, name it (and where) in "
                           "NOT_THROUGH_THE_DOOR")
    return out


def order_problems(app, owner) -> list[str]:
    """Nothing runs after a door except another door: every sign-in, role and licence check, at any
    depth, has answered before anything is said about an id."""
    out = []
    for key, _written, dependant in _routes(app, owner):
        is_door = [_is_a_door(call) for call in _in_the_order_they_run(dependant)]
        if any(is_door) and not all(is_door[is_door.index(True):]):
            out.append(f"{key}: a door runs before another dependency; declare it last")
    return out


def _is_one_spelling(metadata) -> bool:
    """The mark AND the step that does the work: the mark alone changes nothing."""
    does_it = any(isinstance(m, AfterValidator) and m.func is item_ids._standard_or_as_typed for m in metadata)
    return does_it and any(m is ONE_SPELLING for m in metadata)


def _mentioned(annotation):
    """Every plain type an annotation mentions, and whether it is put into one spelling."""
    types, marked, stack = [], False, [annotation]
    while stack:
        a = stack.pop()
        if typing.get_origin(a) is typing.Annotated:
            marked = marked or _is_one_spelling(a.__metadata__)
        args = [x for x in typing.get_args(a) if not isinstance(x, (str, int, float, bool)) or isinstance(x, type)]
        if args:
            stack.extend(args)
        else:
            types.append(a)
    return types, marked


def _models(annotation, seen):
    for t in _mentioned(annotation)[0]:
        if isinstance(t, type) and issubclass(t, BaseModel) and t not in seen:
            seen.add(t)
            for f in t.model_fields.values():
                _models(f.annotation, seen)
    return seen


def _looks_like_an_id(name: str) -> bool:
    return name == "id" or name.endswith(("Id", "_id", "Ids", "_ids"))


def _cannot_hold_a_uuid(field) -> bool:
    patterns = [m.pattern for m in field.metadata if getattr(m, "pattern", None)]
    return any(re.fullmatch(p, _ID) is None and re.fullmatch(p, _ID.upper()) is None for p in patterns)


def body_id_fields(app, owner):
    """{(model name, field name): marked?} for every body field that looks like an id, is text, and
    is not held by a pattern to something no UUID matches (an element's own id inside a document)."""
    found = {}
    for _key, _written, dependant in _routes(app, owner):
        for sub in _flat(dependant):
            for param in sub.body_params:
                for model in _models(param.field_info.annotation, set()):
                    for name, field in model.model_fields.items():
                        types, marked = _mentioned(field.annotation)
                        if not _looks_like_an_id(name) or str not in types or _cannot_hold_a_uuid(field):
                            continue
                        found[(model.__name__, name)] = marked or _is_one_spelling(field.metadata)
    return found


def body_problems(app, owner, *, not_one_spelling) -> list[str]:
    out = []
    for (model, name), marked in sorted(body_id_fields(app, owner).items()):
        if not marked and name not in not_one_spelling and f"{model}.{name}" not in not_one_spelling:
            out.append(f"{model}.{name}: looks like an id and is plain text. If it is a UUID-keyed id, "
                       "declare it UuidText; if not, name it in the list with the reason")
    return out


def unused_names(app, owner, *, not_through_the_door, checked_in_handler, not_one_spelling) -> list[str]:
    used, keys = set(), set()
    for key, _written, _dependant in _routes(app, owner):
        keys.add(key)
        path = key.split(" ", 1)[1]
        for name in re.findall(r"{(\w+)(?::\w+)?}", path):
            used.add(name)
            for prefix in (not_through_the_door.get(name) or ("", None))[1] or ():
                if path.startswith(prefix):
                    used.add((name, prefix))
    fields = body_id_fields(app, owner)
    named = {n for _m, n in fields} | {f"{m}.{n}" for m, n in fields}
    unused_prefixes = [f"NOT_THROUGH_THE_DOOR excuses {n!r} under {prefix!r}, where no route takes it"
                       for n, (_why, prefixes) in sorted(not_through_the_door.items())
                       for prefix in prefixes or () if (n, prefix) not in used]
    return ([f"NOT_THROUGH_THE_DOOR names {n!r}, which no route takes" for n in sorted(set(not_through_the_door) - used)]
            + unused_prefixes
            + [f"ID_CHECKED_IN_HANDLER names {k!r}, which is not a route" for k in sorted(set(checked_in_handler) - keys)]
            + [f"the body list names {n!r}, which no body has" for n in sorted(set(not_one_spelling) - named)])


def _app():
    from app.main import app

    return app


def _say(lines, what):
    return what + ":\n  " + "\n  ".join(lines)


def test_the_walk_finds_the_routes_we_know_about():
    """The walk can fail quietly: if it found nothing, every test below would pass on anything."""
    found = {key: _doors(dependant) for key, _w, dependant in _routes(_app(), "app.")}
    assert len(found) > 250
    assert set(found["PUT /web-maps/{map_id}/shares"]) == {"map_id"}
    assert set(found["GET /rasters/{raster_id}/tiles/{z}/{x}/{y}.png"]) == {"raster_id"}
    assert set(found["DELETE /admin/users/{user_id}"]) == {"user_id"}
    assert set(found["POST /catalog/{item_type}/{item_id}/transfer"]) == {"item_id"}
    assert found["GET /layers/{layer_id}/features"] == {}
    with_a_door = [k for k, doors in found.items() if doors]
    assert len(with_a_door) >= 50, len(with_a_door)


def test_every_path_id_comes_through_the_door():
    assert not MUST_COME_THROUGH_THE_DOOR & set(NOT_THROUGH_THE_DOOR)
    wrong = path_problems(_app(), "app.", must=MUST_COME_THROUGH_THE_DOOR,
                          not_through_the_door=NOT_THROUGH_THE_DOOR, checked_in_handler=ID_CHECKED_IN_HANDLER,
                          sign_in_checked_in_handler=_inventory().SIGN_IN_CHECKED_IN_HANDLER)
    assert not wrong, _say(wrong, "a route takes an id from its path in a way this test does not know")


def test_the_door_is_declared_after_everything_else():
    wrong = order_problems(_app(), "app.")
    assert not wrong, _say(wrong, "a caller who is not signed in must be told so before anything about an id")


def test_every_body_id_is_marked_or_named():
    wrong = body_problems(_app(), "app.", not_one_spelling=BODY_ID_NOT_ONE_SPELLING)
    assert not wrong, _say(wrong, "a request body carries an id this test does not know")
    marked = {k for k, is_marked in body_id_fields(_app(), "app.").items() if is_marked}
    assert marked == {("TransferRequest", "newOwnerId"), ("ReassignRequest", "successor_id"),
                      ("MembersAdd", "user_ids"), ("TransferOwner", "user_id"), ("OperationalLayer", "rasterId")}


def test_the_written_lists_name_only_what_exists():
    stale = unused_names(_app(), "app.", not_through_the_door=NOT_THROUGH_THE_DOOR,
                         checked_in_handler=ID_CHECKED_IN_HANDLER, not_one_spelling=BODY_ID_NOT_ONE_SPELLING)
    assert not stale, _say(stale, "a list in this file names something that is gone")


# ---- the authorization calls pass on exactly what they are handed -------------------------------


class _Http:
    """Stands in for the HTTP client the authorization calls use; keeps every body sent."""

    sent: list = []

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def post(self, url, json=None):
        _Http.sent.append((url.rsplit("/", 1)[1], json))
        return SimpleNamespace(raise_for_status=lambda: None,
                               json=lambda: {"allowed": True, "tuples": [], "objects": []})


def test_the_authorization_calls_pass_on_what_they_are_handed(monkeypatch):
    """One spelling is each route's job, at its door. The calls to the authorization service change
    nothing: the code above them compares what it reads back with what it holds, as text, and that
    only works while both are exactly what was written."""
    monkeypatch.setattr(authz.httpx, "AsyncClient", _Http)
    monkeypatch.setattr(authz.settings, "openfga_store_id", "store")
    monkeypatch.setattr(authz.settings, "openfga_model_id", "model")
    _Http.sent = []
    typed, account = _ID.upper(), "{" + _USER + "}"
    asyncio.run(authz._openfga_check(account, "can_view", typed, object_type="web_map"))
    asyncio.run(authz._openfga_write([(f"user:{account}", "owner", f"web_map:{typed}")]))
    asyncio.run(authz._openfga_delete([(f"user:{account}", "owner", f"web_map:{typed}")]))
    asyncio.run(authz._openfga_read_object_tuples(f"web_map:{typed}"))
    keys = []
    for _op, body in _Http.sent:
        keys.append(body.get("tuple_key") or (body.get("writes") or body.get("deletes"))["tuple_keys"][0])
    assert [k.get("object") for k in keys] == [f"web_map:{typed}"] * 4
    assert [k.get("user") for k in keys[:3]] == [f"user:{account}"] * 3
    assert "item_ids" not in inspect.getsource(authz)


# ---- what a route does with an id typed oddly ----------------------------------------------------


class _Service:
    """A stand-in for the authorization service's store, behind the four calls everything else is
    built on. The real share and ownership functions run against it."""

    def __init__(self, tuples):
        self.tuples = set(tuples)

    def install(self, monkeypatch, *modules):
        async def read(object_ref):
            return sorted(t for t in self.tuples if t[2] == object_ref)

        async def write(tuples):
            if any(t in self.tuples for t in tuples):
                return  # "already exists" is success, as the real call treats it
            self.tuples.update(tuples)

        async def delete(tuples):
            missing = [t for t in tuples if t not in self.tuples]
            assert not missing, f"asked to delete a tuple that is not stored: {missing}"
            self.tuples.difference_update(tuples)

        async def check(user_id, relation, object_id, *, object_type="layer"):
            return (f"user:{user_id}", relation, f"{object_type}:{object_id}") in self.tuples

        for module in (authz, *modules):
            for name, fake in (("_openfga_read_object_tuples", read), ("_openfga_write", write),
                               ("_openfga_delete", delete), ("_openfga_check", check)):
                if hasattr(module, name):
                    monkeypatch.setattr(module, name, fake)

    def on(self, object_ref):
        return sorted((u, r) for u, r, o in self.tuples if o == object_ref)


class _Conn:
    """A database for these tests: `answer(sql, params)` returns the rows of one query."""

    def __init__(self, answer):
        self._answer, self._rows, self.asked = answer, [], []

    def cursor(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, sql, params=None):
        self.asked.append((" ".join(str(sql).split()), params))
        self._rows = list(self._answer(" ".join(str(sql).split()), params) or [])

    async def fetchone(self):
        return self._rows[0] if self._rows else None

    async def fetchall(self):
        return list(self._rows)

    async def commit(self):
        return None

    async def rollback(self):
        return None


_ADMIN = SimpleNamespace(id=_USER, is_admin=True)


def test_shares_set_with_the_id_typed_oddly_end_as_asked(monkeypatch):
    ref = f"web_map:{_ID}"
    service = _Service({(f"user:{_USER}", "owner", ref), ("org:talus", "org_shared", ref),
                        ("group:crew", "shared_group", ref), ("group:roads", "shared_group", ref)})
    service.install(monkeypatch, web_maps)
    monkeypatch.setattr(authz, "_ORG_OBJECT", "org:talus")
    monkeypatch.setattr(web_maps, "_has_admin_role", lambda claims: True)

    def answer(sql, params):
        if "FROM platform.web_maps WHERE id" in sql:
            return [(1,)] if params[0] == _ID else []
        if "FROM platform.groups" in sql:
            return [(g, g.title()) for g in params[0]]
        raise AssertionError(sql)

    payload = web_maps.WebMapShareUpdate(organizationOnly=False, groups=["crew", "parks"], publicAccess=False)
    for typed in (_ID.upper(), "{" + _ID + "}", _ID):
        reply = _run(through_door(web_maps.set_web_map_shares, map_id=typed, payload=payload,
                                  conn=_Conn(answer), claims={}, user=_ADMIN))
        assert sorted(g.group_id for g in reply.groups) == ["crew", "parks"] and reply.organizationOnly is False
        # the one map has exactly what was asked for, its owner is untouched, and nothing was written anywhere else
        assert service.on(ref) == [("group:crew", "shared_group"), ("group:parks", "shared_group"),
                                   (f"user:{_USER}", "owner")]
        assert {o for _u, _r, o in service.tuples} == {ref}


def test_a_transfer_typed_oddly_leaves_exactly_one_owner(monkeypatch):
    ref = f"web_map:{_ID}"
    service = _Service({(f"user:{_USER}", "owner", ref), ("group:crew", "shared_group", ref)})
    service.install(monkeypatch, ownership)
    monkeypatch.setattr(ownership, "_has_admin_role", lambda claims: True)

    async def no_audit(*args, **kwargs):
        return None

    monkeypatch.setattr(ownership.admin_audit, "record", no_audit)
    updates = []

    def answer(sql, params):
        if sql.startswith("SELECT 1 FROM platform.web_maps"):
            return [(1,)] if params[0] == _ID else []
        if "FROM platform.users WHERE id" in sql:
            return [("human", "New Owner")] if params[0] == _NEW else []
        if sql.startswith("UPDATE platform.web_maps SET owner_id"):
            updates.append(params)
            return []
        raise AssertionError(sql)

    payload = ownership.TransferRequest(newOwnerId="{" + _NEW.upper() + "}")
    reply = _run(through_door(ownership.transfer_ownership, item_type="web_map", item_id=_ID.upper(),
                              payload=payload, conn=_Conn(answer), claims={}, user=_ADMIN))
    assert (reply.itemId, reply.newOwnerId, reply.previousOwnerId) == (_ID, _NEW, _USER)
    assert service.on(ref) == [("group:crew", "shared_group"), (f"user:{_NEW}", "owner")]  # one owner, shares kept
    assert {o for _u, _r, o in service.tuples} == {ref} and updates == [(_NEW, _ID)]
    # handing it to the owner it already has changes nothing
    again = ownership.TransferRequest(newOwnerId=_NEW.upper())
    _run(through_door(ownership.transfer_ownership, item_type="web_map", item_id="{" + _ID + "}",
                      payload=again, conn=_Conn(answer), claims={}, user=_ADMIN))
    assert service.on(ref) == [("group:crew", "shared_group"), (f"user:{_NEW}", "owner")]


def test_the_last_administrator_is_kept_however_the_id_is_typed(monkeypatch):
    asked = []

    async def administrators(role, strict=False):
        return {_USER}

    async def set_enabled(sub, enabled):
        asked.append(("set_enabled", sub))
        return True

    monkeypatch.setattr(users.keycloak_admin, "subs_with_realm_role", administrators)
    monkeypatch.setattr(users.keycloak_admin, "set_user_enabled", set_enabled)

    def answer(sql, params):
        if "removed_at FROM platform.users WHERE id" in sql:
            return [("human", "The Administrator", None)] if params[0] == _USER else []
        if "pg_try_advisory_xact_lock" in sql:
            return [(True,)]  # nobody else is changing an administrator
        if "WHERE principal_type = 'human' AND disabled_at IS NULL" in sql:
            return [(_USER,)]
        raise AssertionError(sql)

    for typed in (_USER.upper(), "{" + _USER + "}", _USER.replace("-", ""), _USER):
        conn = _Conn(answer)
        reply = _run(through_door(users.disable_user, user_id=typed, conn=conn, _admin=_ADMIN))
        assert isinstance(reply, HTTPException) and reply.status_code == 409, typed
        assert asked == [] and not any(sql.startswith("UPDATE") for sql, _ in conn.asked)
    refused = _run(through_door(users.disable_user, user_id="not-an-id", conn=_Conn(answer), _admin=_ADMIN))
    assert isinstance(refused, HTTPException) and (refused.status_code, refused.detail) == (400, "invalid user id")


def test_group_members_and_items_are_looked_up_in_one_spelling(monkeypatch):
    group = "group:crew"
    service = _Service({(f"user:{_USER}", "owner", group), (f"user:{_USER}", "member", group),
                        (f"user:{_NEW}", "member", group), (group, "shared_group", f"web_map:{_ID}")})
    service.install(monkeypatch, groups)
    monkeypatch.setattr(groups, "_has_admin_role", lambda claims: True)

    async def no_audit(*args, **kwargs):
        return None

    monkeypatch.setattr(groups.admin_audit, "record", no_audit)

    def answer(sql, params):
        if "FROM platform.groups WHERE group_id" in sql:
            return [(False, False, "crew")] if "system" in sql or "protected" in sql else [(1,)]
        if "FROM platform.users WHERE id = ANY" in sql:
            assert all(standard_uuid(i) == i for i in params[0]), params  # only ids, in one spelling
            return [(i, "human", None) for i in params[0] if i == _OTHER]
        raise AssertionError(sql)

    async def manageable(conn, claims, user, group_id):
        return False, False, _USER

    monkeypatch.setattr(groups, "_load_manageable", manageable)

    # a member's id typed oddly is that member
    gone = _run(through_door(groups.remove_member, group_id="crew", user_id=_NEW.upper(),
                             conn=_Conn(answer), claims={}, user=_ADMIN))
    assert gone["removed"] == _NEW and (f"user:{_NEW}", "member", group) not in service.tuples
    # the owner cannot be removed, however the id is typed
    kept = _run(through_door(groups.remove_member, group_id="crew", user_id="{" + _USER + "}",
                             conn=_Conn(answer), claims={}, user=_ADMIN))
    assert isinstance(kept, HTTPException) and kept.status_code == 409
    # adding: one spelling is written; what is not an id is refused and never reaches the database
    added = _run(groups.add_members("crew", groups.MembersAdd(user_ids=[_OTHER.upper()]),
                                    conn=_Conn(answer), claims={}, user=_ADMIN))
    assert added["added"] == [_OTHER] and (f"user:{_OTHER}", "member", group) in service.tuples
    refused = _run(groups.add_members("crew", groups.MembersAdd(user_ids=["not-an-id"]),
                                      conn=_Conn(answer), claims={}, user=_ADMIN))
    assert isinstance(refused, HTTPException) and refused.status_code == 400
    # an item shared to the group is found, and unshared, under any spelling of its id
    unshared = _run(through_door(groups.remove_item, group_id="crew", item_type="web_map", item_id=_ID.upper(),
                                 conn=_Conn(answer), claims={}, user=_ADMIN))
    assert unshared["removed"] == f"web_map:{_ID}" and (group, "shared_group", f"web_map:{_ID}") not in service.tuples
    shared = _run(groups.add_items("crew", groups.ItemsAdd(items=[groups.ItemRef(item_type="web_map", id="{" + _ID + "}")]),
                                   conn=_Conn(answer), claims={}, user=_ADMIN))
    assert shared["added"] == [f"web_map:{_ID}"]
    assert {o for _u, _r, o in service.tuples} == {group, f"web_map:{_ID}"}  # nothing under another spelling


def test_a_raster_named_in_a_web_map_is_kept_in_one_spelling():
    layer = web_maps.OperationalLayer(kind="raster", rasterId=_ID.upper())
    assert layer.rasterId == _ID
    asked = []

    def answer(sql, params):
        asked.append(params[0])
        return [(_ID,)]

    definition = SimpleNamespace(tables=[], operationalLayers=[
        SimpleNamespace(kind="raster", rasterId=_ID, layerId=None),
        SimpleNamespace(kind="raster", rasterId="not-an-id", layerId=None)])
    refused = _run(web_maps._assert_layers_exist(_Conn(answer), definition))
    assert isinstance(refused, HTTPException) and refused.status_code == 400 and "not-an-id" in refused.detail
    assert asked == [[_ID]]  # what is not an id is never put to the database
    fine = SimpleNamespace(tables=[], operationalLayers=[SimpleNamespace(kind="raster", rasterId=_ID, layerId=None)])
    assert _run(web_maps._assert_layers_exist(_Conn(answer), fine)) is None


def _desktop_client(monkeypatch, module, asked, *, signed_in, admin=False, answer=None):
    async def check(user_id, relation, object_id, *, object_type="layer"):
        asked.append((relation, object_type, object_id))
        return False

    async def public(conn, object_id, *, object_type):
        asked.append(("public?", object_type, object_id))
        return False

    monkeypatch.setattr(module, "_openfga_check", check)
    monkeypatch.setattr(module, "public_object_allowed", public)
    app = FastAPI()
    app.include_router(module.public_router)
    app.include_router(module.auth_router)

    async def db():
        yield _Conn(answer or (lambda sql, params: []))

    app.dependency_overrides[get_db] = db
    from app.auth import get_optional_user

    app.dependency_overrides[get_optional_user] = (
        (lambda: SimpleNamespace(id=_USER, is_admin=admin)) if signed_in else (lambda: None))
    return TestClient(app)


def test_the_desktop_protocols_ask_about_the_standard_spelling(monkeypatch):
    typed = _ID.upper()
    tile = f"/1.0.0/{typed}/default/GoogleMapsCompatible/0/0/0.png"
    for signed_in, expected in ((True, ("can_view", "raster", _ID)), (False, ("public?", "raster", _ID))):
        asked = []
        client = _desktop_client(monkeypatch, wmts, asked, signed_in=signed_in)
        assert client.get("/wmts" + tile).status_code == 404 and asked == [expected]
        asked.clear()
        client = _desktop_client(monkeypatch, wcs, asked, signed_in=signed_in)
        got = client.get("/wcs", params={"SERVICE": "WCS", "VERSION": "1.0.0", "REQUEST": "GetCoverage",
                                         "COVERAGE": typed})
        assert got.status_code == 404 and asked == [expected]
    # what is not an id names nothing: refused, and nothing is asked about it
    asked = []
    client = _desktop_client(monkeypatch, wmts, asked, signed_in=True)
    assert client.get("/wmts/1.0.0/not-an-id/default/GoogleMapsCompatible/0/0/0.png").status_code == 404
    client = _desktop_client(monkeypatch, wcs, asked, signed_in=True)
    assert client.get("/wcs", params={"REQUEST": "GetCoverage", "COVERAGE": "not-an-id"}).status_code == 404
    assert asked == []
    # a coverage asked for by name is looked up in one spelling: typed in capitals, it is the one listed
    async def no_file(object_key, raster_id):
        return None

    monkeypatch.setattr(wcs, "_meta_or_none", no_file)
    listed = lambda sql, params: [(_ID, "Elevation", "k")]  # noqa: E731
    client = _desktop_client(monkeypatch, wcs, asked, signed_in=True, admin=True, answer=listed)
    for typed, expected in ((_ID.upper(), 200), ("{" + _ID + "}", 200), (_OTHER.upper(), 404), ("not-an-id", 404)):
        got = client.get("/wcs", params={"REQUEST": "DescribeCoverage", "COVERAGE": typed})
        assert got.status_code == expected, (typed, got.status_code)
    # on the sign-in path a client that sent no credential is asked for one first, whatever the id
    client = _desktop_client(monkeypatch, wmts, asked, signed_in=False)
    for path in ("/wmts-auth" + tile, "/wmts-auth/1.0.0/not-an-id/default/GoogleMapsCompatible/0/0/0.png"):
        assert client.get(path).status_code == 401
    assert asked == []


def test_the_field_project_file_asks_for_the_sign_in_then_the_id(monkeypatch):
    asked = []

    async def check(user_id, relation, object_id, *, object_type="layer"):
        asked.append((relation, object_type, object_id))
        return False

    monkeypatch.setattr(field_projects, "_openfga_check", check)
    request = SimpleNamespace(state=SimpleNamespace(), headers={})
    conn = _Conn(lambda sql, params: [("T", "k", 1, "sha", None)] if params[0] == _ID else [])
    for typed in ("not-an-id", _ID.upper()):
        nobody = _run(field_projects.serve_field_project(request, typed, conn=conn, principal=None))
        assert isinstance(nobody, HTTPException) and nobody.status_code == 401
    assert asked == []
    stranger = SimpleNamespace(id=_USER, is_admin=False)
    refused = _run(field_projects.serve_field_project(request, "{" + _ID + "}", conn=conn, principal=stranger))
    assert isinstance(refused, HTTPException) and refused.status_code == 403
    assert asked == [("can_view", "field_project", _ID)]
    no_such = _run(field_projects.serve_field_project(request, "not-an-id", conn=conn, principal=stranger))
    assert isinstance(no_such, HTTPException) and no_such.status_code == 404 and len(asked) == 1


def test_a_caller_who_is_not_signed_in_is_told_so_first():
    """Through the real routing: with no credential, a route answers 401 for a well-formed id and
    for one that is not an id alike; the id is looked at only afterwards."""
    app = FastAPI()
    for router in (web_maps.router, users.router, open_data.router, ownership.router, groups.router):
        app.include_router(router)

    async def db():
        yield _Conn(lambda sql, params: [])

    app.dependency_overrides[get_db] = db
    client = TestClient(app)
    for method, path in (
        ("GET", "/web-maps/{id}/shares"), ("DELETE", "/web-maps/{id}"), ("POST", "/admin/users/{id}/disable"),
        ("POST", "/open-data/rasters/{id}/curate"), ("DELETE", "/groups/crew/members/{id}"),
        ("DELETE", "/groups/crew/items/web_map/{id}"),
    ):
        for typed in (_ID, _ID.upper(), "not-an-id"):
            reply = client.request(method, path.replace("{id}", typed))
            assert reply.status_code == 401, (method, path, typed, reply.status_code)
    reply = client.post("/catalog/web_map/not-an-id/transfer", json={"newOwnerId": _NEW})
    assert reply.status_code == 401


def test_a_group_route_checks_who_is_asking_before_the_id(monkeypatch):
    """Text that is not an id names nobody and nothing, and the group routes say so only to a caller
    they would have answered anyway: who is asking, and whether the group exists, come first."""
    service = _Service(set())
    service.install(monkeypatch, groups)
    monkeypatch.setattr(groups, "_has_admin_role", lambda claims: False)
    stranger = SimpleNamespace(id=_OTHER, is_admin=False)

    async def refuse(conn, claims, user, group_id):
        raise HTTPException(status_code=403, detail="not authorized to manage this group")

    monkeypatch.setattr(groups, "_load_manageable", refuse)
    for typed in ("not-an-id", _NEW.upper()):
        reply = _run(through_door(groups.remove_member, group_id="crew", user_id=typed,
                                  conn=_Conn(lambda sql, params: [(1,)]), claims={}, user=stranger))
        assert isinstance(reply, HTTPException) and reply.status_code == 403, typed
        reply = _run(through_door(groups.remove_item, group_id="crew", item_type="web_map", item_id=typed,
                                  conn=_Conn(lambda sql, params: [(1,)]), claims={}, user=stranger))
        assert isinstance(reply, HTTPException) and reply.status_code == 403, typed
        no_group = _run(through_door(groups.remove_item, group_id="gone", item_type="web_map", item_id=typed,
                                     conn=_Conn(lambda sql, params: []), claims={}, user=stranger))
        assert isinstance(no_group, HTTPException) and (no_group.status_code, no_group.detail) == (404, "group not found")
    # and to a caller who may manage the group, text that is not an id is "not a member" / "not shared"
    async def allow(conn, claims, user, group_id):
        return False, False, _USER

    monkeypatch.setattr(groups, "_load_manageable", allow)
    monkeypatch.setattr(groups, "_has_admin_role", lambda claims: True)
    reply = _run(through_door(groups.remove_member, group_id="crew", user_id="not-an-id",
                              conn=_Conn(lambda sql, params: [(1,)]), claims={}, user=_ADMIN))
    assert isinstance(reply, HTTPException) and (reply.status_code, reply.detail) == (404, "user is not a member of this group")
    reply = _run(through_door(groups.remove_item, group_id="crew", item_type="raster", item_id="not-an-id",
                              conn=_Conn(lambda sql, params: [(1,)]), claims={}, user=_ADMIN))
    assert isinstance(reply, HTTPException) and (reply.status_code, reply.detail) == (404, "item is not shared to this group")


def test_a_kind_the_route_does_not_serve_keeps_its_answer():
    from app.routers import metadata

    for kind in ("user", "group", "no-such-kind"):
        for typed in ("not-an-id", _ID.upper()):
            reply = _run(through_door(ownership.transfer_ownership, item_type=kind, item_id=typed,
                                      payload=ownership.TransferRequest(newOwnerId=_NEW),
                                      conn=_Conn(lambda sql, params: []), claims={}, user=_ADMIN))
            assert isinstance(reply, HTTPException) and reply.status_code == 400 and "unknown item type" in reply.detail
    for kind in ("story_map", "dashboard", "report", "user", "no-such-kind"):
        for typed in ("not-an-id", _ID.upper()):
            reply = _run(through_door(metadata.get_metadata, item_type=kind, item_id=typed,
                                      conn=_Conn(lambda sql, params: []), claims={}, user=_ADMIN))
            assert isinstance(reply, HTTPException) and reply.status_code == 404 and "unknown item type" in reply.detail
    # a kind the route does serve: text that is not an id is "not found", and the database is not asked
    conn = _Conn(lambda sql, params: [])
    for route, extra in ((ownership.transfer_ownership, {"payload": ownership.TransferRequest(newOwnerId=_NEW)}),
                         (metadata.get_metadata, {})):
        reply = _run(through_door(route, item_type="web_map", item_id="not-an-id", conn=conn, claims={},
                                  user=_ADMIN, **extra))
        assert isinstance(reply, HTTPException) and (reply.status_code, reply.detail) == (404, "item not found")
    assert conn.asked == []


def test_the_public_raster_page_keeps_its_one_answer():
    # the page answers every refusal with the same words; the raster's own routes say what is not found
    refused = _through(open_data._public_raster_id, raster_id="not-an-id")
    assert isinstance(refused, HTTPException) and (refused.status_code, refused.detail) == (404, "not found")
    refused = _through(item_ids.raster_path_id, raster_id="not-an-id")
    assert isinstance(refused, HTTPException) and (refused.status_code, refused.detail) == (404, "raster not found")
    refused = _through(users._account_id, user_id="not-an-id")
    assert isinstance(refused, HTTPException) and (refused.status_code, refused.detail) == (400, "invalid user id")


def test_the_description_keeps_the_kinds_a_route_takes():
    app = FastAPI()
    app.include_router(groups.router)
    described = app.openapi()["paths"]["/groups/{group_id}/items/{item_type}/{item_id}"]["delete"]["parameters"]
    kinds = next(p for p in described if p["name"] == "item_type")["schema"]
    assert kinds.get("enum") == ["layer", "web_map", "raster"]
    assert sorted(p["name"] for p in described) == ["group_id", "item_id", "item_type"]


# ---- the walk reports each kind of mistake -------------------------------------------------------


def _mistakes():
    """A small API in which every route breaks the rule a different way."""
    from typing import Annotated

    from fastapi import APIRouter, Depends, Request
    from pydantic import constr

    door = path_id("map_id", "web map not found")

    async def sign_in():
        return None

    async def reads_it_as_typed(map_id: str):
        return map_id

    async def door_then_sign_in(map_id: str = Depends(door), user=Depends(sign_in)):
        return map_id

    class Marked(BaseModel):
        newOwnerId: Annotated[str, ONE_SPELLING]  # the mark with nothing behind it

    class Plain(BaseModel):
        fooId: str

    class Nested(BaseModel):
        inner: list[Plain]

    router = APIRouter(prefix=PREFIX)

    @router.get("/a/{new_text_id}")
    async def a(new_text_id: str): ...

    @router.get("/b/{rid}")  # a name that is excused elsewhere
    async def b(rid: str): ...

    @router.get("/c/{map_id}")
    async def c(map_id: str): ...

    @router.get("/d/{map_id}")
    async def d(map_id: str = Depends(door), user=Depends(sign_in)): ...

    @router.get("/e/{map_id}")
    async def e(both=Depends(door_then_sign_in)): ...

    @router.get("/f/{map_id}")
    async def f(user=Depends(sign_in), typed=Depends(reads_it_as_typed), map_id: str = Depends(door)): ...

    @router.get("/g/{map_id}")
    async def g(request: Request, map_id: str = Depends(door)):
        return request.path_params["map_id"]

    @router.get("/h/{shaped_id}")
    async def h(shaped_id: constr(min_length=1)): ...  # type: ignore[valid-type]

    @router.post("/i")
    async def i(body: Marked): ...

    @router.post("/j")
    async def j(body: Nested): ...

    @router.get("/k/{map_id}")
    async def k(map_id: str = Depends(door)): ...  # stands for a route that asks for its sign-in in the handler

    @router.get("/ok/{map_id}/{layer_id}/{n}")
    async def ok(layer_id: str, n: int, user=Depends(sign_in), map_id: str = Depends(door)): ...

    app = FastAPI()
    app.include_router(router)
    return app


def test_the_walk_reports_each_kind_of_mistake():
    app, here = _mistakes(), __name__
    paths = path_problems(app, here, must=MUST_COME_THROUGH_THE_DOOR, not_through_the_door=NOT_THROUGH_THE_DOOR,
                          checked_in_handler={}, sign_in_checked_in_handler={"GET /k/{map_id}"})
    reported = {line.split(":", 1)[0] for line in paths}
    assert reported == {"GET /a/{new_text_id}", "GET /b/{rid}", "GET /c/{map_id}", "GET /f/{map_id}",
                        "GET /g/{map_id}", "GET /h/{shaped_id}", "GET /k/{map_id}"}, paths
    order = {line.split(":", 1)[0] for line in order_problems(app, here)}
    assert order == {"GET /d/{map_id}", "GET /e/{map_id}"}
    bodies = body_problems(app, here, not_one_spelling={})
    assert [line.split(":", 1)[0] for line in bodies] == ["Marked.newOwnerId", "Plain.fooId"]
    # a route listed as checking its id in the handler has to do it, to the value it goes on to use
    listed = path_problems(app, here, must=MUST_COME_THROUGH_THE_DOOR, not_through_the_door=NOT_THROUGH_THE_DOOR,
                           checked_in_handler={"GET /c/{map_id}": "map_id"})
    assert any(line.startswith("GET /c/{map_id}: listed as checking") for line in listed)
