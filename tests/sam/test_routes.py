import pytest

pytest.importorskip("fastapi")
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.sam.routes import create_sam_router


@pytest.fixture()
def client(tmp_path):
    app = FastAPI()
    app.include_router(
        create_sam_router(
            brain_db=str(tmp_path / "b.db"), core_db=str(tmp_path / "c.db")
        )
    )
    sent = []
    app.state.sam_dispatch = lambda item: sent.append(item) or True
    c = TestClient(app)
    c.sent = sent
    return c


def test_full_flow(client):
    assert client.get("/api/sam/status").json()["name"] == "Sam"
    r = client.post(
        "/api/sam/brain/capture",
        json={"title": "Projekt Nexus", "body": "Dashboard für [[SAM]] #ki"},
    )
    assert r.status_code == 200 and r.json()["comment"]
    assert client.get("/api/sam/brain/search", params={"q": "Nexus"}).json()["results"]
    assert len(client.get("/api/sam/brain/graph").json()["nodes"]) == 2

    scan = client.post(
        "/api/sam/guardian/scan",
        json={"text": "Hallo Mama neue Nummer, bitte Geld überweisen dringend"},
    )
    assert scan.json()["blocks_autonomy"]

    d = client.post(
        "/api/sam/inbound",
        json={
            "channel": "whatsapp",
            "sender": "+431",
            "text": "Hast du morgen Zeit für ein Meeting?",
            "known_contact": True,
        },
    ).json()
    assert d["action"] == "draft"
    res = client.post(
        f"/api/sam/queue/{d['queue_id']}/resolve", json={"approve": True}
    ).json()
    assert res["dispatched"] and res["item"]["status"] == "sent"
    assert (
        client.post(
            f"/api/sam/queue/{d['queue_id']}/resolve", json={"approve": True}
        ).status_code
        == 409
    )

    p = client.put("/api/sam/policy", json={"channel_levels": {"whatsapp": 3}}).json()
    assert p["policy"]["channel_levels"]["whatsapp"] == 3
    auto = client.post(
        "/api/sam/inbound",
        json={
            "channel": "whatsapp",
            "sender": "+431",
            "text": "Danke!",
            "known_contact": True,
        },
    ).json()
    assert auto["action"] == "auto_reply" and auto["dispatched"]
    assert client.put("/api/sam/policy", json={"default_level": 9}).status_code == 400
    assert client.get("/api/sam/audit").json()["entries"]


def test_voice_command_route(client):
    r = client.post(
        "/api/sam/command", json={"text": "Sam, merk dir Projekt Nexus läuft"}
    )
    assert r.json()["action"] == "remember"
    assert client.post("/api/sam/speak", json={"text": "Hallo"}).status_code in (
        200,
        503,
    )
    ev = client.get("/api/sam/events", params={"since": 0}).json()
    assert "now" in ev
