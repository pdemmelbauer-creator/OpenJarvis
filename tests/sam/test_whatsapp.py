import hashlib
import hmac
import json

import pytest

from openjarvis.sam.autonomy import AutonomyPolicy, InboundMessage, normalize_number
from openjarvis.sam.core import SamCore
from openjarvis.sam.whatsapp import SamWhatsApp, parse_cloud_webhook, verify_signature

CLOUD = {
    "entry": [
        {
            "changes": [
                {
                    "value": {
                        "contacts": [
                            {"wa_id": "436601111", "profile": {"name": "Markus"}}
                        ],
                        "messages": [
                            {
                                "from": "436601111",
                                "id": "wamid.1",
                                "type": "text",
                                "text": {"body": "Danke!"},
                            },
                            {
                                "from": "436601111",
                                "id": "wamid.2",
                                "type": "image",
                                "image": {"caption": "Schau mal"},
                            },
                        ],
                    }
                }
            ]
        }
    ]
}


def test_normalize_number():
    assert normalize_number("+43 660 1111") == "436601111"
    assert normalize_number("436601111@s.whatsapp.net") == "436601111"
    assert normalize_number("436601111:12@s.whatsapp.net") == "436601111"
    assert normalize_number("0043 660 1111") == "436601111"


def test_parse_cloud_webhook():
    msgs = parse_cloud_webhook(CLOUD)
    assert [m.text for m in msgs] == ["Danke!", "[Bild] Schau mal"]
    assert msgs[0].sender_name == "Markus" and msgs[0].message_id == "wamid.1"


def test_signature():
    body = b'{"a":1}'
    sig = "sha256=" + hmac.new(b"s3cret", body, hashlib.sha256).hexdigest()
    assert verify_signature("s3cret", body, sig)
    assert not verify_signature("s3cret", body, "sha256=00")


@pytest.fixture()
def wired(tmp_path, monkeypatch):
    core = SamCore(str(tmp_path / "b.db"), str(tmp_path / "c.db"))
    wa = SamWhatsApp(core, "linked")
    sent = []

    class FakeLinked:
        def send(self, jid, text):
            sent.append((jid, text))
            return True

    wa._linked = FakeLinked()
    core.whatsapp = wa
    return core, wa, sent


def test_known_contact_assist_autoreplies_and_dedupes(wired):
    core, wa, sent = wired
    core.queue.save_policy(
        AutonomyPolicy(
            channel_levels={"whatsapp": 3}, known_contacts={"436601111": "Markus"}
        )
    )
    msg = InboundMessage(
        "whatsapp",
        "436601111@s.whatsapp.net",
        "Danke!",
        thread_id="436601111@s.whatsapp.net",
        message_id="m1",
    )
    wa.handle(msg)
    wa.handle(msg)  # duplicate delivery
    assert len(sent) == 1 and sent[0][0] == "436601111@s.whatsapp.net"
    item = core.queue.list()[0]
    assert item["status"] == "sent" and item["sender_name"] == "Markus"


def test_groups_and_unknowns_never_autoreply(wired):
    core, wa, sent = wired
    core.queue.save_policy(AutonomyPolicy(default_level=4))
    wa.handle(
        InboundMessage(
            "whatsapp",
            "4369912",
            "Danke!",
            thread_id="x@g.us",
            message_id="g1",
            is_group=True,
        )
    )
    wa.handle(InboundMessage("whatsapp", "4369913", "Danke!", message_id="u1"))
    assert not sent
    assert {i["status"] for i in core.queue.list()} == {"logged", "notified"}


def test_own_reply_supersedes_draft_but_not_sams_echo(wired):
    core, wa, sent = wired
    jid = "436601111@s.whatsapp.net"
    core.queue.save_policy(AutonomyPolicy(known_contacts={"436601111": "Markus"}))
    wa.handle(
        InboundMessage(
            "whatsapp", jid, "Kommst du morgen?", thread_id=jid, message_id="a"
        )
    )
    wa.handle(
        InboundMessage(
            "whatsapp", jid, "Und hast du Zeit?", thread_id=jid, message_id="b"
        )
    )
    first, second = core.queue.list("pending")
    core.queue.resolve(second["id"], True)
    assert core.dispatch(core.queue.get(second["id"]))
    wa.handle_own_message(jid, sent[-1][1])  # Sam's own send echoing back
    assert len(core.queue.list("pending")) == 1
    wa.handle_own_message(jid, "Ja, bin dabei")  # Patrick typed on his phone
    assert core.queue.list("pending") == []


def test_failed_autoreply_becomes_draft(tmp_path):
    core = SamCore(str(tmp_path / "b.db"), str(tmp_path / "c.db"))
    core.queue.save_policy(
        AutonomyPolicy(
            channel_levels={"whatsapp": 3}, known_contacts={"436601111": "Markus"}
        )
    )
    core.process(InboundMessage("whatsapp", "436601111", "Danke!"))
    assert core.queue.list()[0]["status"] == "pending"


def test_cloud_webhook_route(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from openjarvis.sam.webhooks import create_webhook_router

    monkeypatch.setenv("WHATSAPP_VERIFY_TOKEN", "vt")
    monkeypatch.setenv("WHATSAPP_APP_SECRET", "sec")
    core = SamCore(str(tmp_path / "b.db"), str(tmp_path / "c.db"))
    core.whatsapp = SamWhatsApp(core, "cloud")
    processed = []
    core.whatsapp.handle_cloud_payload = lambda p: processed.append(p)
    app = FastAPI()
    app.include_router(create_webhook_router(core))
    c = TestClient(app)
    ok = c.get(
        "/webhooks/sam/whatsapp",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": "vt",
            "hub.challenge": "42",
        },
    )
    assert ok.text == "42"
    assert (
        c.get(
            "/webhooks/sam/whatsapp",
            params={"hub.mode": "subscribe", "hub.verify_token": "no"},
        ).status_code
        == 403
    )
    body = json.dumps(CLOUD).encode()
    sig = "sha256=" + hmac.new(b"sec", body, hashlib.sha256).hexdigest()
    assert (
        c.post(
            "/webhooks/sam/whatsapp",
            content=body,
            headers={"X-Hub-Signature-256": "sha256=bad"},
        ).status_code
        == 401
    )
    assert (
        c.post(
            "/webhooks/sam/whatsapp", content=body, headers={"X-Hub-Signature-256": sig}
        ).status_code
        == 200
    )
