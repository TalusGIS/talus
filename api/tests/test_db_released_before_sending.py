"""A database connection goes back to the pool before an answer is sent, not after the last byte of it.

The pool holds ten. A door that streams a file kept one for the whole download, so ten slow downloads at once
stopped the server. The connection is asked for with `scope="function"`, which ends when the door's own code does.
"""
import asyncio
import re
from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.responses import StreamingResponse

from app import db
from app.main import _PRODUCT_ROUTERS

_ROOT = Path(__file__).resolve().parents[2]


def test_every_door_asks_for_its_connection_by_the_one_spelling():
    """One way everywhere: two ways in one request take two connections."""
    bare = re.compile(r"Depends\(\s*(?:db\.)?get_(?:owner_)?db\s*\)")
    found = [
        f"{path.relative_to(_ROOT)}:{n}"
        for folder in ("api/app", "paid/api") if (_ROOT / folder).is_dir()
        for path in sorted((_ROOT / folder).rglob("*.py")) if "tests" not in path.parts
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1) if bare.search(line)
    ]
    assert found == []


def test_every_route_of_the_app_gives_its_connection_back_when_its_code_ends():
    """The same, asked of the routes as the framework holds them: whatever a door or its sign-in check is made of."""
    wrong, seen = [], 0

    def walk(dependant, route):
        nonlocal seen
        for d in dependant.dependencies:
            if d.call in (db.get_db, db.get_owner_db):
                seen += 1
                if d.scope != "function":
                    wrong.append(route)
            walk(d, route)

    for router in _PRODUCT_ROUTERS:
        for route in router.routes:
            if getattr(route, "dependant", None) is not None:
                walk(route.dependant, f"{sorted(route.methods or [])} {route.path}")
    assert wrong == []
    assert seen > 300  # it did look


def test_the_connection_is_back_before_the_first_byte_of_a_download():
    log: list[str] = []

    class _Lease:
        async def __aenter__(self):
            log.append("taken")
            return object()

        async def __aexit__(self, *_exc):
            log.append("back")

    class _Pool:
        def connection(self):
            return _Lease()

    app = FastAPI()

    async def who(conn=Depends(db.get_db, scope="function")):
        return "someone"

    @app.get("/file")
    async def file(conn=Depends(db.get_db, scope="function"), _who=Depends(who)):
        return StreamingResponse(iter([b"a", b"b"]))

    async def receive():
        await asyncio.sleep(3600)

    async def send(message):
        log.append(message["type"])

    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET", "path": "/file",
             "raw_path": b"/file", "query_string": b"", "headers": [], "server": ("t", 1), "client": ("t", 1),
             "scheme": "http", "root_path": ""}
    was, db.pool = db.pool, _Pool()
    try:
        asyncio.run(app(scope, receive, send))
    finally:
        db.pool = was
    assert log[:2] == ["taken", "back"]                 # one connection, for the door and its sign-in check together
    assert log[2] == "http.response.start"
    assert "taken" not in log[2:]
