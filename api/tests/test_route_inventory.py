"""Every route the API registers is on a list that says who may call it.

`route_inventory.ROUTES` has one line for each route: its method and path under /api/v1, and a word
from a short vocabulary (written out in that file). This test asks FastAPI for every route it has
really registered and fails when

  * a route has no line: someone added a route and did not say who may call it;
  * a line has no route: a route was removed or renamed and the list was not updated;
  * a word disagrees with the code, where the code can be asked. A route listed for administrators
    must carry the administrator dependency; a route that takes no sign-in at all may only be listed
    as open; a route listed as open must be on the short list of routes that are open on purpose;
  * a route listed by a role or as "sign-in" takes an id, and the list does not say whether its answer
    depends on whose thing that is; or the list says it does and the handler never asks;
  * a route is registered twice. The server answers with the first, so a second copy behind other
    dependencies could be the one that serves while the one that was looked at does not.

The word is checked against what a route DECLARES. Whether "item" means view, edit or own is the
handler's business and is not checked here.

It needs no database and no running server. Routes that live in another tree are checked by that
tree's own tests, which reuse `discover` and `problems` from here.
"""
import importlib.util
import inspect
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import fastapi.routing
from fastapi.routing import APIRoute

PREFIX = "/api/v1"

WORDS = ("open", "sign-in", "role:administrator", "role:publisher", "item", "item-or-public")

# Dependencies that refuse a caller who is not signed in. A dependency that is not named here does
# not count: a route protected by a new kind of sign-in fails below until its name is added, which
# is the moment to decide what it proves.
SIGN_IN = frozenset({
    "get_current_user", "get_current_user_rw", "require_principal", "_require_principal",
    "_require_admin", "_require_publisher",
})
# Dependencies that let an anonymous caller through and hand the handler `None`. The handler then
# decides, so these never count as a sign-in by themselves.
OPTIONAL = frozenset({"get_optional_user", "_optional_claims"})
# A role word, the dependency that enforces it, and the check a handler makes when it enforces the
# role itself (allowed only for the routes named in the list's ROLE_CHECKED_IN_HANDLER).
ROLE = {
    "role:administrator": ("_require_admin", "_has_admin_role"),
    "role:publisher": ("_require_publisher", "_has_publish_role"),
}
_NEEDS_SIGN_IN = ("sign-in", "item", "role:administrator", "role:publisher")


@dataclass(frozen=True)
class Found:
    key: str                    # "GET /layers/{layer_id}/features"; two methods are "GET|POST /x"
    endpoint: Callable[..., Any]
    deps: frozenset             # the name of every dependency the route runs, router-level ones included
    versioned: bool             # registered under /api/v1 (False: at the unversioned root)
    calls: tuple = ()           # the dependency functions themselves, for a check that needs more than a name


def _registered(app):
    """(route as written, route as registered) for everything the app serves. Since FastAPI began
    keeping included routers nested, `app.routes` alone no longer lists the API routes; the walk
    below does, with each route's final path and final dependencies."""
    walk = getattr(fastapi.routing, "iter_route_contexts", None)
    if walk is None:
        return [(r, r) for r in app.routes]
    return [(c.original_route, c) for c in walk(app.routes)]


def _dep_calls(dependant) -> list:
    calls = []
    for dep in getattr(dependant, "dependencies", None) or ():
        calls.append(dep.call)
        calls += _dep_calls(dep)
    return calls


def discover(app, owner: str):
    """Three lists: every API route whose handler's module starts with `owner`; the paths of
    everything the app serves that is not an API route (the documentation pages); and every API
    route whose handler lives somewhere else, as "METHOD /path  (module)". The third list is why a
    route can never be skipped silently: whoever calls this must say what those routes are."""
    found, other, elsewhere = [], [], []
    for written, registered in _registered(app):
        path = getattr(registered, "path", None) or getattr(written, "path", "")
        if not isinstance(written, APIRoute):
            other.append(path)
            continue
        endpoint = written.endpoint
        methods = set(getattr(registered, "methods", None) or written.methods or ())
        if "GET" in methods:
            methods.discard("HEAD")
        module = getattr(endpoint, "__module__", "") or ""
        if not module.startswith(owner):
            elsewhere.append(f"{'|'.join(sorted(methods))} {path}  ({module or type(endpoint).__name__})")
            continue
        versioned = path == PREFIX or path.startswith(PREFIX + "/")
        shown = path[len(PREFIX):] if versioned else path
        calls = _dep_calls(getattr(registered, "dependant", None) or written.dependant)
        found.append(Found(
            key=f"{'|'.join(sorted(methods))} {shown}", endpoint=endpoint,
            deps=frozenset(getattr(c, "__name__", type(c).__name__) for c in calls),
            versioned=versioned, calls=tuple(calls),
        ))
    return found, other, elsewhere


def split_mounts(found):
    """The routes to hold the list against, and what is wrong with the unversioned copy.

    Every versioned route is, for now, also answered at the unversioned root by the same handler
    behind the same dependencies. That copy is counted once. A route found ONLY at the root (the
    liveness check) is a route in its own right."""
    versioned = {f.key: f for f in found if f.versioned}
    root = {f.key: f for f in found if not f.versioned}
    root_only = {k: f for k, f in root.items() if k not in versioned}
    copied = set(root) - set(root_only)
    wrong = []
    if copied and copied != set(versioned):
        wrong = [f"{k}  (versioned, with no unversioned copy)" for k in sorted(set(versioned) - copied)]
    for k in sorted(copied):
        if root[k].deps != versioned[k].deps:
            wrong.append(f"{k}  (the unversioned copy runs different dependencies)")
    return {**versioned, **root_only}, set(root_only), wrong


def registered_twice(found) -> list:
    """The routes one mount holds more than once. The list is keyed by method and path, so a second copy
    would otherwise stand in for the first without a word."""
    seen, twice = set(), set()
    for f in found:
        place = (f.versioned, f.key)
        if place in seen:
            twice.add(f"{f.key}  ({'/api/v1' if f.versioned else 'the unversioned root'})")
        seen.add(place)
    return sorted(twice)


def _source(fn) -> str:
    try:
        return inspect.getsource(fn)
    except (OSError, TypeError):
        return ""


def reaches(fn, needle, depth: int = 2, skip=()) -> bool:
    """Does `fn`, or a helper it calls from its own file or its enclosing function, contain `needle`
    (a string, or a compiled pattern)? Helpers whose name is in `skip` are not looked into."""
    source = _source(fn)
    if (needle.search(source) is not None) if hasattr(needle, "search") else (needle in source):
        return True
    if depth == 0 or not hasattr(fn, "__code__"):
        return False
    helpers = []
    for cell in fn.__closure__ or ():
        try:
            value = cell.cell_contents
        except ValueError:
            continue
        if inspect.isfunction(value):
            helpers.append(value)
    module = inspect.getmodule(fn)
    for name in fn.__code__.co_names:
        value = getattr(module, name, None)
        if inspect.isfunction(value):
            helpers.append(value)
    return any(reaches(h, needle, depth - 1, skip) for h in helpers if h.__name__ not in skip)


# A handler's own refusal of a caller who is not signed in: the test for "no principal" and, as the
# very next statement, an HTTP error. `principal is None` alone is not enough: handlers also write
# it to mean "this caller is anonymous, serve the public view".
_OWN_REFUSAL = re.compile(
    r"if [^\n]*\bprincipal is None\b[^\n]*:[^\n]*\n(?:[ \t]*#[^\n]*\n)*[ \t]*raise HTTPException"
)


# A handler asking whose thing an id names: it compares an owner with the caller, or asks the
# authorization service what the caller may do with it.
_ASKS_WHOSE = re.compile(
    r"\bowns\(|\bowner_id = %s|\[\"ownerId\"\] != str\(user\.id\)|run_owner\([^)]*\) != str\(user\.id\)|\"can_view\""
)


def whose_is_it(routes_found, routes, asks, same_for_everyone) -> list:
    """What is wrong with what the list says about routes that take an id and are judged by a role or a
    sign-in: each is named in exactly one of the two, nothing else is, and one said to ask does."""
    judged = {k for k, w in routes.items() if "{" in k and w in ("sign-in", "role:publisher")}
    asks, same = set(asks), set(same_for_everyone)
    wrong = [f"{k}: takes an id, and neither ASKS_WHOSE_IT_IS nor SAME_FOR_EVERYONE names it" for k in sorted(judged - asks - same)]
    wrong += [f"{k}: named in both ASKS_WHOSE_IT_IS and SAME_FOR_EVERYONE" for k in sorted(asks & same)]
    wrong += [f"{k}: named in ASKS_WHOSE_IT_IS or SAME_FOR_EVERYONE, which are for a listed route that takes an id and is "
              "judged by the publisher role or a sign-in" for k in sorted((asks | same) - judged)]
    wrong += [f"{k}: in ASKS_WHOSE_IT_IS, but nothing in its handler asks whose it is" for k in sorted(asks & judged)
              if k in routes_found and not reaches(routes_found[k].endpoint, _ASKS_WHOSE)]
    return wrong


def _on_sign_in_mount(key: str) -> bool:
    """The desktop protocols are each served twice: once for anyone, once at a `…-auth` path that
    challenges a caller who sent no credential. Same handlers; the guard differs."""
    first = key.split(" ", 1)[1].strip("/").split("/", 1)[0]
    return first.endswith("-auth")


def _guard_challenges(fn, depth: int = 2) -> bool:
    """On a `…-auth` path the handlers call a shared `guard`, built with `challenge=True`. True when
    `fn` can reach a guard that was really built that way: the path's name alone proves nothing."""
    for cell in getattr(fn, "__closure__", None) or ():
        try:
            value = cell.cell_contents
        except ValueError:
            continue
        if not inspect.isfunction(value):
            continue
        free = value.__code__.co_freevars
        if value.__name__ == "guard" and "challenge" in free:
            return value.__closure__[free.index("challenge")].cell_contents is True
        if depth and _guard_challenges(value, depth - 1):
            return True
    return False


def _refuses_the_anonymous(f: "Found", key: str, checked_in_handler) -> bool:
    """A route with only an optional sign-in still requires one if its handler turns away a caller
    who is not signed in: through the challenging guard of a `…-auth` path, or by its own check
    (allowed only for the routes the list names)."""
    # The shared guard is looked at separately: its text contains the same test whether or not it
    # was built to challenge, so finding that text inside it would prove nothing.
    own_check = reaches(f.endpoint, _OWN_REFUSAL, skip=("guard",))
    if _on_sign_in_mount(key):
        return own_check or (reaches(f.endpoint, "guard(") and _guard_challenges(f.endpoint))
    return key in checked_in_handler and own_check


def problems(routes_found, routes, *, open_by_design, sign_in_checked_in_handler,
             role_checked_in_handler, sign_in=SIGN_IN) -> dict:
    """Everything wrong between the routes found and the list, by kind. Empty lists mean agreement."""
    out = {"not on the list": [], "on the list but not registered": [], "not a word": [], "word and code disagree": []}
    out["not on the list"] = sorted(k for k in routes_found if k not in routes)
    out["on the list but not registered"] = sorted(k for k in routes if k not in routes_found)
    out["not a word"] = sorted(f"{k}: {w!r}" for k, w in routes.items() if w not in WORDS)
    bad = out["word and code disagree"]

    for name, keys in (("OPEN_BY_DESIGN", open_by_design), ("SIGN_IN_CHECKED_IN_HANDLER", sign_in_checked_in_handler),
                       ("ROLE_CHECKED_IN_HANDLER", role_checked_in_handler)):
        bad += [f"{k}: named in {name} but not on the list" for k in sorted(keys) if k not in routes]

    for key, f in sorted(routes_found.items()):
        word = routes.get(key)
        if word not in WORDS:
            continue
        signed = bool(f.deps & sign_in)
        optional = bool(f.deps & OPTIONAL)

        # A route that runs both role dependencies is an administrator's route: every administrator
        # is a publisher, so the stricter one decides.
        strictest = next((w for w, (dependency, _) in ROLE.items() if dependency in f.deps), None)
        for role_word, (dependency, in_handler_check) in ROLE.items():
            if dependency in f.deps and word != role_word and role_word == strictest:
                bad.append(f"{key}: runs {dependency} but is listed as {word!r}")
            if word == role_word and dependency not in f.deps:
                if key not in role_checked_in_handler:
                    bad.append(f"{key}: listed as {word!r} but does not run {dependency}")
                elif not (signed and reaches(f.endpoint, in_handler_check)):
                    bad.append(f"{key}: in ROLE_CHECKED_IN_HANDLER, but the handler has no sign-in "
                               f"dependency or never calls {in_handler_check}")
        if key in role_checked_in_handler and word not in ROLE:
            bad.append(f"{key}: in ROLE_CHECKED_IN_HANDLER but listed as {word!r}")

        if (word == "open") != (key in open_by_design):
            bad.append(f"{key}: listed as {word!r}; OPEN_BY_DESIGN "
                       f"{'does not name it' if word == 'open' else 'names it'}")
        if word == "open" and signed:
            bad.append(f"{key}: listed as open but requires a sign-in")
        if not signed and not optional and word != "open":
            bad.append(f"{key}: listed as {word!r} but takes no sign-in of any kind, so anyone can call it")

        if word in _NEEDS_SIGN_IN and not signed:
            if not (optional and _refuses_the_anonymous(f, key, sign_in_checked_in_handler)):
                bad.append(f"{key}: listed as {word!r} but nothing it runs requires a sign-in "
                           "(no sign-in dependency; not named in SIGN_IN_CHECKED_IN_HANDLER with a "
                           "handler that refuses a caller who is not signed in)")
        if key in sign_in_checked_in_handler and (signed or word not in _NEEDS_SIGN_IN):
            bad.append(f"{key}: in SIGN_IN_CHECKED_IN_HANDLER, but it "
                       f"{'has a sign-in dependency' if signed else f'is listed as {word!r}'}")

        if word == "item-or-public" and (signed or not optional or _on_sign_in_mount(key)):
            bad.append(f"{key}: listed as 'item-or-public', which needs an optional sign-in and no required one")
    return out


def _load(path: Path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- the open-source API ------------------------------------------------------------------------

_OWNER = "app."            # this file ships in the open-source tree and looks at its own routes only
_DOCUMENTATION = {"/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"}
_MUST_FIND = (
    "GET /health", "GET /layers/{layer_id}/features", "POST /import-jobs",
    "PUT /admin/backups/settings", "GET /ogc-auth/collections", "GET|POST /esri/rest/info",
)


def _inventory():
    return _load(Path(__file__).with_name("route_inventory.py"))


def _found():
    from app.main import app

    return discover(app, _OWNER)


def _core():
    found, other, elsewhere = _found()
    routes, root_only, mirror_wrong = split_mounts(found)
    return routes, root_only, mirror_wrong, other, elsewhere


def _problems():
    inv = _inventory()
    return problems(
        _core()[0], inv.ROUTES, open_by_design=set(inv.OPEN_BY_DESIGN),
        sign_in_checked_in_handler=inv.SIGN_IN_CHECKED_IN_HANDLER,
        role_checked_in_handler=inv.ROLE_CHECKED_IN_HANDLER,
    )


def _say(lines, what):
    return what + ":\n  " + "\n  ".join(lines)


def test_discovery_finds_the_routes_we_know_about():
    """Discovery can fail quietly: if it found nothing, every test below would pass on anything."""
    routes = _core()[0]
    for key in _MUST_FIND:
        assert key in routes, f"discovery no longer finds {key}"
    assert len(routes) > 250, f"discovery found only {len(routes)} routes"


def test_every_registered_route_is_on_the_list():
    missing = _problems()["not on the list"]
    assert not missing, _say(missing, "these routes are registered but have no line in route_inventory.ROUTES "
                                      "(add each with the word that says who may call it)")


def test_no_line_is_for_a_route_that_is_gone():
    dead = _problems()["on the list but not registered"]
    assert not dead, _say(dead, "route_inventory.ROUTES names routes the API does not register")


def test_every_word_is_from_the_vocabulary():
    wrong = _problems()["not a word"]
    assert not wrong, _say(wrong, f"not one of {WORDS}")


def test_each_word_agrees_with_what_the_route_declares():
    wrong = _problems()["word and code disagree"]
    assert not wrong, _say(wrong, "the list and the code disagree")


def test_no_route_is_registered_twice():
    twice = registered_twice(_found()[0])
    assert not twice, _say(twice, "registered more than once; the server answers with the first")


def test_a_route_that_takes_an_id_says_whether_it_asks_whose_it_is():
    inv = _inventory()
    wrong = whose_is_it(_core()[0], inv.ROUTES, inv.ASKS_WHOSE_IT_IS, inv.SAME_FOR_EVERYONE)
    assert not wrong, _say(wrong, "a role or a sign-in says who may use a route, not on whose things")
    assert all(why.strip() for why in inv.SAME_FOR_EVERYONE.values())


def test_every_route_open_on_purpose_says_why():
    inv = _inventory()
    assert all(isinstance(why, str) and why.strip() for why in inv.OPEN_BY_DESIGN.values())


def test_no_route_is_outside_every_list():
    """A route whose handler does not live in this tree is not on this list. That is right for an
    extension module the server was told to mount, which keeps its own list beside its own code. It
    is wrong for anything else: a router pulled in from a library, or a handler wrapped so that it
    no longer reports where it lives, would be served and checked by nobody."""
    from app.config import settings

    extensions = tuple(
        name.strip().split(".", 1)[0] + "." for name in settings.talus_extra_modules.split(",") if name.strip()
    )
    stray = [line for line in _core()[4] if not line.rsplit("(", 1)[1].startswith(extensions or ("\0",))]
    assert not stray, _say(stray, "these routes are served, and their handlers are neither in this tree "
                                  "nor in a mounted extension module, so no list accounts for them")


def test_the_unversioned_copy_is_the_same_routes():
    _, root_only, mirror_wrong, _, _ = _core()
    assert not mirror_wrong, _say(mirror_wrong, "the unversioned copy of the API differs from /api/v1")
    assert root_only == {"GET /health"}, f"routes registered only at the unversioned root: {sorted(root_only)}"


def test_the_only_other_pages_are_the_documentation():
    from app.config import settings

    other = set(_core()[3])
    assert other <= _DOCUMENTATION, f"served, and not an API route: {sorted(other - _DOCUMENTATION)}"
    if not settings.expose_api_docs:
        assert not other, f"the documentation pages are switched off but still served: {sorted(other)}"
