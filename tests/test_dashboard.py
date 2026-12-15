import pytest
from conftest import proposal

from pmdesk import db, novelty
from pmdesk.dashboard.app import create_app
from pmdesk.models import Proposal

HEAD = {"X-PM-Desk": "1"}


@pytest.fixture
def client():
    with db.connect() as con:
        novelty.submit(con, "analyst-macro", Proposal.model_validate(proposal()))
    return create_app().test_client()


def test_pages_and_state(client):
    assert client.get("/").status_code == 200
    assert client.get("/api/state").json["strategies"][0]["status"] == "PROPOSED"
    assert client.get("/api/strategy/1").json["assumptions"]
    assert client.get("/api/strategy/99").status_code == 400
    assert client.get("/api/book").json["nav"] == 1_000_000


def test_reject_needs_a_reason_then_sticks(client):
    assert client.post("/api/decide", json={"id": 1, "action": "reject"}, headers=HEAD).status_code == 400
    assert client.post("/api/decide", json={"id": 1, "action": "reject", "reason": "Too crowded"}, headers=HEAD).status_code == 200
    out = client.get("/api/state").json
    assert out["strategies"][0]["rejection_reason"] == "Too crowded" and out["decisions"][0]["via"] == "dashboard"


def test_other_sites_cannot_click_for_the_pm(client):
    body = {"id": 1, "action": "research"}
    assert client.post("/api/decide", json=body).status_code == 403
    assert client.post("/api/decide", json=body, headers=HEAD | {"Origin": "https://evil.example"}).status_code == 403
    assert client.get("/api/state", headers={"Host": "evil.example"}).status_code == 403
