"""A refused request does not send back what was sent.

When a request does not fit the shape its route declares, the framework refuses it before any
handler runs. Its own answer repeats the request: the refused value, or the whole body when a
required member is missing. `app/refused_request.py` replaces that answer for the whole application
with one that keeps `type`, `loc` and `msg` for each problem and nothing else, each cut to a fixed
length. This test holds that:

  * the application really answers with that handler, and has no part (a mounted application,
    a WebSocket route) that would answer a refusal for itself;
  * every request model a route takes as its body, refused in each of several ways, gets an answer
    with those three members only, and nothing in it is longer than the fixed length;
  * a value sent in a member that holds a secret (the list is below) is nowhere in the answer,
    however the request was refused. Each of those models starts from a body it accepts, so the
    rules that judge the secret, and the rules about the body as a whole, are all reached;
  * a member whose name looks like a secret is on that list, or on the short list beside it that
    says why it is not one. A new password or token member fails here until someone decides.

The same requests are also sent to an application WITHOUT the handler, and there the value must come
back. That is what shows the requests really are the kind that get repeated: if the framework stops
repeating them, or a request here stops being refused, this test says so instead of passing on
nothing.

It needs no database and no running server. The request models are found on the real application
and mounted, one each, on a throwaway one. Routes that live in another tree are checked by that
tree's own tests, which reuse the helpers here.
"""
import inspect
import json
import re
import typing

import fastapi.routing
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict, field_validator

from app import refused_request

# A value that is in no model, message or route. LONG is the same value many times over: longer
# than anything the answer may carry.
MARK = "Zq7MARKERxK4"
LONG = MARK * 50
KEPT = {"type", "loc", "msg"}

# (model, member): a member that holds a secret. Whatever is sent in it never comes back.
SECRETS = frozenset({
    ("ConnectionWrite", "password"),
    ("ConnectionWrite", "caPem"),
    ("BackupDestinationUpdate", "accessKey"),
    ("BackupDestinationUpdate", "secretKey"),
    ("GeocoderWrite", "token"),
    ("GeocoderTestRequest", "token"),
    ("PasswordChange", "currentPassword"),
    ("PasswordChange", "newPassword"),
})
# A body each of those models accepts, with MARK in every secret. The secret test starts from it
# and breaks it one way at a time.
_PEM = "-----BEGIN CERTIFICATE-----\n" + MARK + "\n-----END CERTIFICATE-----\n"
FITS = {
    "ConnectionWrite": {"name": "c", "dialect": "postgresql", "host": "db.example.org", "port": 5432,
                        "database": "d", "username": "u", "password": MARK, "caPem": _PEM},
    "BackupDestinationUpdate": {"endpoint": "https://s3.example.org", "accessKey": MARK, "secretKey": MARK},
    "GeocoderWrite": {"name": "g", "type": "arcgis", "url": "https://geocode.example.org/GeocodeServer",
                      "token": MARK},
    "GeocoderTestRequest": {"type": "arcgis", "url": "https://geocode.example.org/GeocodeServer", "token": MARK},
    "PasswordChange": {"currentPassword": MARK, "newPassword": MARK},
}
# Bodies with a good secret in them that a rule about the body as a whole refuses.
ALSO_REFUSED = {
    "GeocoderWrite": [
        {"name": "g", "type": "nominatim", "url": "https://geocode.example.org/search", "token": MARK},
        {"name": "g", "type": "arcgis", "url": "https://geocode.example.org/GeocodeServer", "token": MARK,
         "clearToken": True},
        {"name": "g", "type": "arcgis", "token": MARK},
    ],
    "BackupDestinationUpdate": [
        {"endpoint": "s3.example.org", "accessKey": MARK, "secretKey": MARK},
        {"endpoint": "https://s3.example.org", "accessKey": MARK + " " + MARK, "secretKey": MARK},
    ],
}
# Members that take an address or a host name. A login can be typed with an address
# (https://user:password@host), and anything can be pasted into a host name, so the reason for
# refusing one is a fixed sentence that never quotes what was typed. Model -> bodies, each with MARK
# typed into such a member; every one must be refused, and MARK is nowhere in the answer.
TYPED_ADDRESSES = {
    "BackupDestinationUpdate": [
        {"endpoint": f"https://user:{MARK}@s3.example.org", "accessKey": "a", "secretKey": "s"},
        # the same with a host name the address parser itself refuses, two ways
        {"endpoint": f"https://user:{MARK}@s3\u2100.example.org", "accessKey": "a", "secretKey": "s"},
        {"endpoint": f"https://user:{MARK}@[s3.example.org", "accessKey": "a", "secretKey": "s"},
        {"endpoint": f"user:{MARK}@s3.example.org", "accessKey": "a", "secretKey": "s"},     # no scheme
        {"endpoint": f"https://[{MARK}]", "accessKey": "a", "secretKey": "s"},               # a third way
        # a whole pre-signed address pasted in, and one with no host
        {"endpoint": f"https://s3.example.org/bucket?X-Amz-Signature={MARK}", "accessKey": "a", "secretKey": "s"},
        {"endpoint": f"https:///{MARK}", "accessKey": "a", "secretKey": "s"},
    ],
}
# (model, member): the name looks like a secret and it is not one.
NOT_SECRETS = {
    ("ConnectionWrite", "clearPassword"): "a yes or no: forget the stored password",
    ("GeocoderWrite", "clearToken"): "a yes or no: forget the stored token",
}
LOOKS_SECRET = re.compile(r"password|passphrase|secret|token|pem|credential|accesskey|apikey|privatekey", re.I)


# ---- finding the request models -------------------------------------------------------------

def _registered(app):
    """(route as written, route as registered) for everything the app serves, whether the
    framework keeps included routers nested or flat."""
    walk = getattr(fastapi.routing, "iter_route_contexts", None)
    if walk is None:
        return [(r, r) for r in app.routes]
    return [(c.original_route, c) for c in walk(app.routes)]


def _body_params(dependant) -> list:
    out = list(getattr(dependant, "body_params", None) or ())
    for sub in getattr(dependant, "dependencies", None) or ():
        out += _body_params(sub)
    return out


def _models_in(annotation, nested: bool, seen: set) -> list:
    """The request models an annotation names: `Model`, `Model | None`, `list[Model]`. With
    `nested`, also the models their members name."""
    if inspect.isclass(annotation) and issubclass(annotation, BaseModel):
        if annotation in seen:
            return []
        seen.add(annotation)
        out = [annotation]
        if nested:
            for field in annotation.model_fields.values():
                out += _models_in(field.annotation, nested, seen)
        return out
    out = []
    for arg in typing.get_args(annotation):
        out += _models_in(arg, nested, seen)
    return out


def body_models(app, owner: str) -> tuple[dict, list]:
    """Two things. Every request model that a route whose handler's module starts with `owner`
    takes as its body, with the routes that take it. And those models together with every model
    their members name."""
    taken: dict = {}
    for written, registered in _registered(app):
        if not isinstance(written, APIRoute):
            continue
        if not (getattr(written.endpoint, "__module__", "") or "").startswith(owner):
            continue
        path = getattr(registered, "path", None) or written.path
        methods = sorted(set(getattr(registered, "methods", None) or written.methods or ()) - {"HEAD"})
        dependant = getattr(registered, "dependant", None) or written.dependant
        for param in _body_params(dependant):
            for model in _models_in(param.field_info.annotation, False, set()):
                taken.setdefault(model, []).append(f"{'|'.join(methods)} {path}")
    every, seen = [], set()
    for model in taken:
        every += _models_in(model, True, seen)
    return taken, every


# ---- a throwaway application that takes each model -----------------------------------------

def _door_taking(model):
    async def door(body):
        return {"taken": True}
    door.__annotations__ = {"body": model}
    return door


def client_for(models, ours: bool = True) -> TestClient:
    """One POST door for each model, at /m/<position>. With `ours`, refusals are answered by the
    application's handler; without, by the framework's own."""
    app = FastAPI()
    if ours:
        app.add_exception_handler(RequestValidationError, refused_request.request_refused)
    for position, model in enumerate(models):
        app.add_api_route(f"/m/{position}", _door_taking(model), methods=["POST"])
    return TestClient(app)


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from _strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)


def wrong_with(response, never: str) -> list[str]:
    """What is wrong with one answer from the handler; empty when nothing is. `never` is a value
    that was sent and must not be anywhere in it."""
    if response.status_code == 200:
        return []                       # the request fits the model: nothing was refused
    if response.status_code != 422:
        return [f"answered {response.status_code}, not 422"]
    wrong = []
    body = response.json()
    items = body.get("detail") if isinstance(body, dict) else None
    if not isinstance(items, list) or not items or set(body) != {"detail"}:
        return [f"the answer is not a list of problems under `detail`: {response.text[:200]}"]
    for item in items:
        if not isinstance(item, dict) or set(item) != KEPT:
            wrong.append(f"a problem carries {sorted(item) if isinstance(item, dict) else type(item).__name__}, "
                         f"not exactly {sorted(KEPT)}")
    if len(items) > refused_request.MOST:
        wrong.append(f"the answer lists {len(items)} problems, over the {refused_request.MOST} listed at most")
    longest = max((len(s) for s in _strings(body)), default=0)
    if longest > refused_request.KEEP:
        wrong.append(f"a piece of the answer is {longest} characters, over the {refused_request.KEEP} kept")
    if never in response.text:
        wrong.append("the answer repeats the value that was sent")
    return wrong


def _name(model, member: str) -> str:
    return model.model_fields[member].alias or member


def model_problems(models) -> tuple[list[str], int]:
    """Every model refused in several ways, each time carrying LONG as a value. Returns what is
    wrong, and how many requests were refused (so a caller can see the check was not empty)."""
    models = list(models)
    ours, theirs = client_for(models), client_for(models, ours=False)
    problems, refused = [], 0
    for position, model in enumerate(models):
        url, who = f"/m/{position}", model.__name__
        ways = [("the body is not an object", LONG), ("only a made-up member", {"madeUpMember": LONG})]
        ways += [(f"`{member}` is a list", {_name(model, member): [[LONG]]}) for member in model.model_fields]
        for way, body in ways:
            answer = ours.post(url, json=body)
            refused += answer.status_code == 422
            problems += [f"{who}, {way}: {w}" for w in wrong_with(answer, MARK)]
        # The fixture must bite: a body that is not an object is always refused, and the framework's
        # own answer repeats it.
        if ours.post(url, json=LONG).status_code != 422:
            problems.append(f"{who}: a body that is not an object was not refused, so nothing was checked")
        if LONG not in theirs.post(url, json=LONG).text:
            problems.append(f"{who}: the framework's own answer no longer repeats the body; "
                            "this test no longer shows what it is for")
    return problems, refused


def _required(model) -> list[str]:
    return [_name(model, member) for member, field in model.model_fields.items() if field.is_required()]


def secret_problems(models, secrets, fits, also_refused) -> list[str]:
    """Each model that holds a secret, starting from a body it accepts (`fits`) with MARK in every
    secret, and broken one way at a time: each secret spoiled, each required member left out, a
    made-up member added, and the bodies in `also_refused`. Whenever the request is refused, MARK is
    nowhere in the answer. For each secret, at least one request is refused that the framework's own
    answer would have repeated."""
    problems = []
    by_name: dict = {}
    for model in models:
        by_name.setdefault(model.__name__, []).append(model)
    members: dict = {}
    for model_name, member in sorted(secrets):
        members.setdefault(model_name, []).append(member)
    for model_name, mine in sorted(members.items()):
        found = by_name.get(model_name, [])
        if len(found) != 1:
            problems.append(f"{model_name}: {len(found)} request models have that name; the list needs exactly one "
                            "(renamed or removed? change the list)")
            continue
        model, fit = found[0], fits.get(model_name)
        if fit is None:
            problems.append(f"{model_name}: no body in FITS, so its rules cannot be reached")
            continue
        ours, theirs = client_for([model]), client_for([model], ours=False)
        if ours.post("/m/0", json=fit).status_code != 200:
            problems.append(f"{model_name}: the body in FITS is not accepted any more: "
                            f"{ours.post('/m/0', json=fit).text[:300]}")
            continue
        # (what was done, the body, the secret it is about or None)
        ways = []
        for member in mine:
            if member not in model.model_fields:
                problems.append(f"{model_name}.{member}: no such member (renamed or removed? change the list)")
                continue
            key = _name(model, member)
            if MARK not in str(fit.get(key, "")):
                problems.append(f"{model_name}.{member}: the body in FITS does not carry the value in it")
                continue
            good = fit[key]
            ways += [
                (f"`{member}` with a control character", {**fit, key: good + "\u0000"}, member),
                (f"`{member}` far too long", {**fit, key: good * 6000}, member),
                (f"`{member}` as a list", {**fit, key: [good]}, member),
                (f"`{member}` and nothing else", {key: good}, member),
            ]
        for key in _required(model):
            ways.append((f"a good body without `{key}`", {k: v for k, v in fit.items() if k != key}, None))
        ways.append(("a good body and a made-up member", {**fit, "madeUpMember": 1}, None))
        for body in also_refused.get(model_name, ()):
            if ours.post("/m/0", json=body).status_code != 422:
                problems.append(f"{model_name}: a body in ALSO_REFUSED is not refused any more: {sorted(body)}")
            ways.append((f"a body the model refuses as a whole {sorted(body)}", body, None))
        shown = {member: 0 for member in mine}      # refused by us, and repeated by the framework
        for way, body, member in ways:
            answer = ours.post("/m/0", json=body)
            problems += [f"{model_name}, {way}: {w}" for w in wrong_with(answer, MARK)]
            if answer.status_code == 422 and MARK in theirs.post("/m/0", json=body).text:
                for m in ([member] if member else mine):
                    if MARK in json.dumps(body.get(_name(model, m), "")):
                        shown[m] += 1
        for member, times in sorted(shown.items()):
            if not times:
                problems.append(f"{model_name}.{member}: no request carrying it was refused and repeated by the "
                                "framework's own answer, so nothing was checked")
    return problems


def typed_address_problems(models, typed) -> list[str]:
    """Each body in `typed` is refused, and the answer does not carry MARK: the reason for refusing
    an address or a host name does not quote it."""
    problems = []
    by_name: dict = {}
    for model in models:
        by_name.setdefault(model.__name__, []).append(model)
    for model_name, bodies in sorted(typed.items()):
        found = by_name.get(model_name, [])
        if len(found) != 1:
            problems.append(f"{model_name}: {len(found)} request models have that name; the list needs exactly one")
            continue
        ours = client_for([found[0]])
        for n, body in enumerate(bodies):
            answer = ours.post("/m/0", json=body)
            if answer.status_code != 422:
                problems.append(f"{model_name}: body {n} in TYPED_ADDRESSES is not refused (answered "
                                f"{answer.status_code})")
                continue
            problems += [f"{model_name}, body {n} in TYPED_ADDRESSES: {w}" for w in wrong_with(answer, MARK)]
    return problems


def unlisted_secrets(every_model, secrets, not_secrets, looks_secret=LOOKS_SECRET) -> list[str]:
    """Members whose name looks like a secret and that are on neither list, and lines on the lists
    that name no member."""
    found = {(m.__name__, member) for m in every_model for member in m.model_fields}
    wrong = [f"{model}.{member}  (looks like a secret: add it to SECRETS, or to NOT_SECRETS with the reason)"
             for model, member in sorted(found)
             if looks_secret.search(member) and (model, member) not in secrets and (model, member) not in not_secrets]
    wrong += [f"{model}.{member}  (on a list, but no request model has it)"
              for model, member in sorted(set(secrets) | set(not_secrets)) if (model, member) not in found]
    return wrong


def _say(lines, what):
    return what + ":\n  " + "\n  ".join(lines)


# ---- the tests ---------------------------------------------------------------------------------

_OWNER = "app."


def _core_models():
    from app.main import app
    return body_models(app, _OWNER)


def test_the_application_answers_refusals_with_this_handler():
    from app.main import app
    assert app.exception_handlers.get(RequestValidationError) is refused_request.request_refused, (
        "the application does not answer a refused request with app/refused_request.py, "
        "so the framework's own answer, which repeats the request, is what callers get"
    )


def test_no_part_of_the_application_answers_refusals_for_itself():
    """The handler is the whole application's. An application mounted inside it, and a WebSocket
    route, would each answer a refusal in the framework's own words, which repeat the request."""
    from starlette.routing import Mount, WebSocketRoute

    from app.main import app

    def walk(routes):
        for route in routes:
            yield route
            yield from walk(getattr(route, "routes", None) or ())

    seen = list(walk(app.routes)) + [written for written, _registered_as in _registered(app)]
    assert len(seen) > 300, "the walk over the application found almost nothing"
    own = [f"{type(r).__name__} {getattr(r, 'path', '')}" for r in seen if isinstance(r, (Mount, WebSocketRoute))]
    assert not own, _say(sorted(set(own)), "these answer a refused request for themselves")


def test_discovery_finds_the_models_we_know_about():
    taken, every = _core_models()
    names = {m.__name__ for m in taken}
    missing = {"ConnectionWrite", "PasswordChange", "GeocoderWrite", "BackupDestinationUpdate"} - names
    assert not missing, f"the walk over the application no longer finds {sorted(missing)}"
    assert len(taken) >= 60 and len(every) >= len(taken), (len(taken), len(every))


def test_no_refusal_carries_more_than_type_loc_and_msg():
    taken, _every = _core_models()
    problems, refused = model_problems(taken)
    assert not problems, _say(problems, "a refused request got an answer it should not")
    assert refused >= len(taken), f"only {refused} requests were refused for {len(taken)} models"


def test_a_secret_never_comes_back():
    taken, _every = _core_models()
    problems = secret_problems(taken, SECRETS, FITS, ALSO_REFUSED)
    assert not problems, _say(problems, "a secret was repeated, or could not be checked")


def test_a_refused_address_or_host_name_is_not_quoted():
    taken, _every = _core_models()
    problems = typed_address_problems(taken, TYPED_ADDRESSES)
    assert not problems, _say(problems, "the reason for refusing an address quotes what was typed")


def test_a_member_that_looks_like_a_secret_is_on_a_list():
    _taken, every = _core_models()
    wrong = unlisted_secrets(every, SECRETS, NOT_SECRETS)
    assert not wrong, _say(wrong, "members that look like secrets and are not accounted for")
    assert all(NOT_SECRETS.values()), "every line in NOT_SECRETS says why"


# ---- the handler by itself -----------------------------------------------------------------


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    colour: str | None = None

    @field_validator("colour")
    @classmethod
    def _known(cls, v):
        if v is not None and v not in ("red", "green"):
            raise ValueError(f"unknown colour {v}")     # quotes the value, as some rules do
        return v


def test_the_shape_clients_read_is_kept():
    """`type`, `loc` and `msg` are word for word what the framework writes."""
    answer = client_for([_Strict]).post("/m/0", json={})
    assert answer.status_code == 422
    assert answer.json() == {"detail": [{"type": "missing", "loc": ["body", "name"], "msg": "Field required"}]}
    answer = client_for([_Strict]).post("/m/0", json={"name": "a", "extraMember": 1})
    assert answer.json() == {"detail": [{"type": "extra_forbidden", "loc": ["body", "extraMember"],
                                         "msg": "Extra inputs are not permitted"}]}


def test_a_long_member_name_and_a_long_reason_are_cut():
    client = client_for([_Strict])
    long_name = "k" * 5000
    answer = client.post("/m/0", json={"name": "a", long_name: 1})
    assert not wrong_with(answer, long_name), wrong_with(answer, long_name)
    (item,) = answer.json()["detail"]
    assert item["loc"][0] == "body" and len(item["loc"][1]) == refused_request.KEEP
    assert item["loc"][1].startswith("kkk") and item["loc"][1].endswith("…")
    answer = client.post("/m/0", json={"name": "a", "colour": LONG})
    assert not wrong_with(answer, LONG), wrong_with(answer, LONG)
    (item,) = answer.json()["detail"]
    assert len(item["msg"]) == refused_request.KEEP and "unknown colour" in item["msg"]


def test_an_answer_lists_no_more_than_a_fixed_number_of_problems():
    client = client_for([_Strict])
    most = refused_request.MOST
    # one problem for each made-up member: a few are all listed, very many stop at the ceiling
    few = {f"made_up_{i}": 1 for i in range(5)}
    answer = client.post("/m/0", json={"name": "a", **few})
    assert not wrong_with(answer, MARK) and len(answer.json()["detail"]) == 5, answer.text[:300]
    exactly = {f"made_up_{i}": 1 for i in range(most)}
    answer = client.post("/m/0", json={"name": "a", **exactly})
    assert len(answer.json()["detail"]) == most
    many = {f"made_up_{i}": MARK for i in range(most * 30)}
    answer = client.post("/m/0", json={"name": "a", **many})
    assert not wrong_with(answer, MARK), wrong_with(answer, MARK)
    listed = answer.json()["detail"]
    assert len(listed) == most
    # the first ones, in the order the framework found them
    assert [item["loc"] for item in listed] == [["body", f"made_up_{i}"] for i in range(most)]
    # the fixture bites: the framework's own answer lists every one of them
    theirs = client_for([_Strict], ours=False).post("/m/0", json={"name": "a", **many})
    assert len(theirs.json()["detail"]) == most * 30


def test_a_body_that_is_not_json_and_a_bad_address_are_not_repeated():
    app = FastAPI()
    app.add_exception_handler(RequestValidationError, refused_request.request_refused)

    @app.post("/things/{thing_id}")
    async def door(thing_id: int, body: _Strict, limit: int = 10):
        return {"taken": True}

    client = TestClient(app)
    answer = client.post("/things/1", content=json.dumps({"name": MARK})[:-1],
                         headers={"Content-Type": "application/json"})
    assert answer.status_code == 422 and not wrong_with(answer, MARK), answer.text
    answer = client.post(f"/things/{MARK}?limit={MARK}", json={"name": "a"})
    assert answer.status_code == 422 and not wrong_with(answer, MARK), answer.text
    assert {tuple(i["loc"]) for i in answer.json()["detail"]} == {("path", "thing_id"), ("query", "limit")}
    assert client.post("/things/1?limit=5", json={"name": "a"}).json() == {"taken": True}
