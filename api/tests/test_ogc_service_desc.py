"""Each OGC API Features door describes itself, and its landing page points there.

The landing page of an OGC API Features server must link to a description of the API (`rel=service-desc`). QGIS will
not open the connection without that link, and it downloads the description and reads it as JSON before it reads any
layer. If the answer is not JSON, QGIS stops, in its connection dialog and when a saved project opens the layer.

The link used to name the framework's own document at `/openapi.json`. An installed server does not publish that
document, because it describes every route to anyone, and its web edge passes only `/api/` addresses to the api, so the
link answered with the web app's page. Development serves the document and has no edge, which is why it worked there.
So these cases build the app the way an installed server builds it, with the documentation switched off, and follow the
link from each door. They also hold that the full document stays off, and that the door's own description lists only
the door, the same for every caller.
"""
import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient

API_DIR = Path(__file__).resolve().parents[1]
DOORS = ("/api/v1/ogc", "/api/v1/ogc-auth")
_MARK = "SERVICE-DESC-RESULT "

# Run in a child process: the documentation switch is read once, when the app module is first imported, so the
# installed-server app cannot be built inside this test process without disturbing every other test's app.
_CHILD = r'''
import json
from fastapi.testclient import TestClient
from app.auth import get_optional_user
from app.config import settings
from app.main import app

out = {"docs": settings.expose_api_docs, "gate": {}, "doors": {}}
client = TestClient(app)
for path in ("/openapi.json", "/docs", "/redoc"):
    out["gate"][path] = client.get(path).status_code
signed_in = object()  # the doors only ask whether a caller signed in; nothing here reads the database
for door, caller in (("/api/v1/ogc", None), ("/api/v1/ogc-auth", signed_in)):
    app.dependency_overrides[get_optional_user] = lambda caller=caller: caller
    landing = client.get(door)
    hrefs = [link["href"] for link in landing.json().get("links", []) if link.get("rel") == "service-desc"]
    door_out = {"landing": landing.status_code, "hrefs": hrefs}
    if len(hrefs) == 1:
        answer = client.get(hrefs[0])
        door_out.update(status=answer.status_code, type=answer.headers.get("content-type", ""), body=answer.text)
    out["doors"][door] = door_out
print("''' + _MARK + r'''" + json.dumps(out))
'''


@pytest.fixture(scope="module")
def installed():
    """What the app answers when it is built as an installed server builds it: documentation off."""
    env = {**os.environ, "EXPOSE_API_DOCS": "false"}
    proc = subprocess.run([sys.executable, "-c", _CHILD], cwd=API_DIR, env=env,
                          capture_output=True, text=True, timeout=180)
    assert proc.returncode == 0, f"the child process failed:\n{proc.stderr[-4000:]}"
    lines = [line for line in proc.stdout.splitlines() if line.startswith(_MARK)]
    assert len(lines) == 1, f"the child process said nothing readable:\n{proc.stdout[-4000:]}"
    return json.loads(lines[0][len(_MARK):])


def test_the_installed_case_really_has_the_documentation_off(installed):
    assert installed["docs"] is False


@pytest.mark.parametrize("door", DOORS)
def test_the_service_description_answers_json_on_an_installed_server(installed, door):
    seen = installed["doors"][door]
    assert seen["landing"] == 200, f"{door}: the landing page answered {seen['landing']}"
    assert len(seen["hrefs"]) == 1, f"{door}: the landing page has {len(seen['hrefs'])} service-desc links"
    path = urlsplit(seen["hrefs"][0]).path
    # The edge passes only /api/ addresses to the api; anything else gets the web app's page.
    assert path.startswith(door + "/"), f"{door}: the service-desc link is {path}, not under the door itself"
    assert seen["status"] == 200, f"{door}: the service description at {path} answered {seen['status']}"
    assert "json" in seen["type"], f"{door}: the service description is {seen['type']!r}, not JSON"
    doc = json.loads(seen["body"])
    assert str(doc.get("openapi", "")).startswith("3.0"), f"{door}: not an OpenAPI 3.0 document"


def test_the_full_api_description_stays_off(installed):
    assert installed["gate"] == {"/openapi.json": 404, "/docs": 404, "/redoc": 404}


# --- the description itself, from the app as this process built it --------------------------------------------------

def _client(base_url: str = "http://testserver"):
    from app.auth import get_optional_user
    from app.main import app

    app.dependency_overrides[get_optional_user] = lambda: None  # no credential
    return app, TestClient(app, base_url=base_url)


@pytest.fixture
def anonymous():
    from app.auth import get_optional_user

    app, client = _client()
    yield client
    app.dependency_overrides.pop(get_optional_user, None)


def _description(base_url: str = "http://testserver") -> dict:
    from app.auth import get_optional_user

    app, client = _client(base_url)
    try:
        answer = client.get("/api/v1/ogc/api")
    finally:
        app.dependency_overrides.pop(get_optional_user, None)
    assert answer.status_code == 200, f"the public door's description answered {answer.status_code}"
    return answer.json()


def _ogc_spelling(route_path: str, mount: str) -> str:
    rest = route_path[len(mount):] or "/"
    return rest.replace("{layer_id}", "{collectionId}").replace("{feature_id}", "{featureId}")


@pytest.mark.parametrize("which", ["public", "auth"])
def test_the_description_lists_exactly_the_doors_routes(which):
    from fastapi.routing import APIRoute

    from app.routers import ogc

    router, mount = (ogc.public_router, ogc.PUBLIC_MOUNT) if which == "public" else (ogc.auth_router, ogc.AUTH_MOUNT)
    routes = {_ogc_spelling(r.path, mount) for r in router.routes if isinstance(r, APIRoute) and "GET" in r.methods}
    described = set(_description()["paths"])
    assert described == routes, (f"described but not a route: {sorted(described - routes)}; "
                                 f"a route but not described: {sorted(routes - described)}")
    for path, item in _description()["paths"].items():
        assert set(item) == {"get"}, f"{path}: the door answers GET only"


def test_the_page_limits_are_the_doors_own():
    from app.routers import ogc

    doc = _description()
    limit = doc["components"]["parameters"]["limit"]
    # QGIS reads exactly this place for its page size.
    assert limit["schema"]["maximum"] == ogc._MAX_LIMIT and limit["schema"]["default"] == ogc._DEFAULT_LIMIT
    items = doc["paths"]["/collections/{collectionId}/items"]["get"]["parameters"]
    assert {"$ref": "#/components/parameters/limit"} in items


def test_qgis_finds_no_filter_the_door_does_not_have():
    """QGIS offers, as a filter, any form-style query parameter of an items path that is not one of the standard ones.
    The door has no such filter, so the description must not look as if it had one."""
    doc = _description()
    standard = {"crs", "bbox", "bbox-crs", "filter", "filter-lang", "filter-crs", "datetime", "limit"}
    for path, item in doc["paths"].items():
        if not (path.startswith("/collections/") and path.endswith("/items")):
            continue
        for parameter in item["get"].get("parameters", []):
            if "$ref" in parameter:
                parameter = doc["components"]["parameters"][parameter["$ref"].rsplit("/", 1)[1]]
            looks_like_a_filter = (parameter.get("in") == "query" and parameter.get("style") == "form"
                                   and parameter.get("explode") is False and parameter.get("name") not in standard)
            assert not looks_like_a_filter, f"{path}: QGIS would offer {parameter['name']!r} as a filter"


def test_the_description_names_no_one_and_is_the_same_for_every_caller():
    first, second = _description("http://one.example"), _description("http://two.example")
    assert first["servers"] == [{"url": "http://one.example/api/v1/ogc"}]
    assert second["servers"] == [{"url": "http://two.example/api/v1/ogc"}]
    assert {**first, "servers": None} == {**second, "servers": None}
    assert "contact" not in first["info"]  # QGIS copies it into every layer's metadata
    assert "datetime" not in json.dumps(first)  # accepted and ignored, so not promised as a filter


def test_the_sign_in_doors_description_refuses_a_caller_with_no_credential(anonymous):
    answer = anonymous.get("/api/v1/ogc-auth/api")
    assert answer.status_code == 401
    assert answer.headers.get("www-authenticate", "").startswith("Basic")


def test_the_public_doors_description_answers_a_caller_with_no_credential(anonymous):
    answer = anonymous.get("/api/v1/ogc/api")
    assert answer.status_code == 200
    assert answer.headers.get("cache-control") == "no-store"
