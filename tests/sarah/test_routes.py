import pytest

pytest.importorskip("fastapi")
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.sarah.routes import create_sarah_router


@pytest.fixture()
def client(tmp_path):
    app = FastAPI()
    app.include_router(
        create_sarah_router(
            brain_db=str(tmp_path / "b.db"), core_db=str(tmp_path / "c.db")
        )
    )
    sent = []
    app.state.sarah_dispatch = lambda item: sent.append(item) or True
    c = TestClient(app)
    c.sent = sent
    return c


def test_full_flow(client):
    assert client.get("/api/sarah/status").json()["name"] == "S.A.R.A.H."
    r = client.post(
        "/api/sarah/brain/capture",
        json={"title": "Projekt Nexus", "body": "Dashboard für [[SARAH]] #ki"},
    )
    assert r.status_code == 200 and r.json()["comment"]
    assert client.get("/api/sarah/brain/search", params={"q": "Nexus"}).json()[
        "results"
    ]
    assert len(client.get("/api/sarah/brain/graph").json()["nodes"]) == 2

    scan = client.post(
        "/api/sarah/guardian/scan",
        json={"text": "Hallo Mama neue Nummer, bitte Geld überweisen dringend"},
    )
    assert scan.json()["blocks_autonomy"]

    d = client.post(
        "/api/sarah/inbound",
        json={
            "channel": "whatsapp",
            "sender": "+431",
            "text": "Hast du morgen Zeit für ein Meeting?",
            "known_contact": True,
        },
    ).json()
    assert d["action"] == "draft"
    res = client.post(
        f"/api/sarah/queue/{d['queue_id']}/resolve", json={"approve": True}
    ).json()
    assert res["dispatched"] and res["item"]["status"] == "sent"
    assert (
        client.post(
            f"/api/sarah/queue/{d['queue_id']}/resolve", json={"approve": True}
        ).status_code
        == 409
    )

    p = client.put("/api/sarah/policy", json={"channel_levels": {"whatsapp": 3}}).json()
    assert p["policy"]["channel_levels"]["whatsapp"] == 3
    auto = client.post(
        "/api/sarah/inbound",
        json={
            "channel": "whatsapp",
            "sender": "+431",
            "text": "Danke!",
            "known_contact": True,
        },
    ).json()
    assert auto["action"] == "auto_reply" and auto["dispatched"]
    assert client.put("/api/sarah/policy", json={"default_level": 9}).status_code == 400
    assert client.get("/api/sarah/audit").json()["entries"]
