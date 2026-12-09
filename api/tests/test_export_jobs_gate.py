"""Who may reach the export of everything.

The routes are called through the app with real signed tokens. The database handed to them fails
the test if it is touched, so a refusal here is a refusal made before any work.

  * no sign-in: 401 on every administrator route;
  * a viewer, an editor and a publisher: 403 on every one, with a well-formed job id and with nonsense;
  * an administrator role held by a service account, not a person: 403;
  * the one-use link with text that could not be a ticket: 404, and the database is never asked.
"""
import pytest
from fastapi.testclient import TestClient

from app import auth
from app.db import get_db
from app.main import app
from app.models.user import User

JOB = "3f2504e0-4f89-11d3-9a0c-0305e82c3301"
ADMIN_ROUTES = [
    ("GET", "/api/v1/admin/export-jobs"),
    ("POST", "/api/v1/admin/export-jobs"),
    ("POST", f"/api/v1/admin/export-jobs/{JOB}/cancel"),
    ("DELETE", f"/api/v1/admin/export-jobs/{JOB}"),
    ("GET", f"/api/v1/admin/export-jobs/{JOB}/download"),
    ("POST", f"/api/v1/admin/export-jobs/{JOB}/download-link"),
    ("POST", "/api/v1/admin/export-jobs/not-an-id/cancel"),
    ("GET", "/api/v1/admin/export-jobs/talus-media/download"),
]
SUB = "11111111-1111-1111-1111-111111111111"


class _Untouchable:
    """Stands in for the database. Using it at all fails the test."""

    def __getattr__(self, name):
        raise AssertionError(f"the database was used ({name}) by a request that should have been refused first")


@pytest.fixture
def client(monkeypatch):
    async def db():
        yield _Untouchable()

    async def no_touch(*_a, **_k):
        return None

    monkeypatch.setattr(auth, "_touch_last_seen", no_touch)
    app.dependency_overrides[get_db] = db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_db, None)


def _signed_in_as(monkeypatch, make_token, roles, principal_type="human"):
    async def user(_conn, user_id):
        return User(id=user_id, username="u", email="u@example.org", display_name="U", principal_type=principal_type)

    monkeypatch.setattr(auth, "_user_from_db", user)
    return {"Authorization": f"Bearer {make_token(SUB, realm_access={'roles': roles})}"}


@pytest.mark.parametrize("method, path", ADMIN_ROUTES)
def test_no_sign_in_is_refused(client, method, path):
    assert client.request(method, path, json={}).status_code == 401


@pytest.mark.parametrize("roles", [["talus-viewer"], ["talus-data-editor"], ["talus-publisher"], []])
@pytest.mark.parametrize("method, path", ADMIN_ROUTES)
def test_an_account_that_is_not_an_administrator_is_refused(client, monkeypatch, make_token, roles, method, path):
    headers = _signed_in_as(monkeypatch, make_token, roles)
    response = client.request(method, path, json={}, headers=headers)
    assert response.status_code == 403, response.text


@pytest.mark.parametrize("method, path", ADMIN_ROUTES)
def test_a_service_account_is_refused_even_with_the_administrator_role(client, monkeypatch, make_token, method, path):
    headers = _signed_in_as(monkeypatch, make_token, ["talus-admin"], principal_type="service")
    response = client.request(method, path, json={}, headers=headers)
    assert response.status_code == 403, response.text
    assert "person" in response.json()["detail"]


def test_an_administrator_gets_past_the_gate(client, monkeypatch, make_token):
    """The control: the same call by a person who is an administrator is not refused at the gate. It
    then reaches for the database, which here is the stand-in, so the request ends in that error and
    not in a 401 or 403. Without this, every refusal above could be a route that refuses everyone."""
    headers = _signed_in_as(monkeypatch, make_token, ["talus-admin"])
    with pytest.raises(AssertionError, match="the database was used"):
        client.get("/api/v1/admin/export-jobs", headers=headers)


@pytest.mark.parametrize("ticket", [
    "x", "not-a-ticket", "A" * 42, "A" * 44, "A" * 42 + "!", "..%2F..%2Fetc%2Fpasswd", JOB,
    "%00" * 10, "A" * 2000,
])
def test_text_that_could_not_be_a_ticket_gets_404_without_asking_the_database(client, ticket):
    response = client.get(f"/api/v1/export-download/{ticket}")
    assert response.status_code == 404
    assert response.json() == {"detail": "not found"} or response.json().get("detail") == "Not Found"
