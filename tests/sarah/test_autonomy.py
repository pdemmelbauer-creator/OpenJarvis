from openjarvis.sarah.autonomy import (
    ActionQueue,
    AutonomyLevel,
    AutonomyPolicy,
    InboundMessage,
    classify_intent,
    decide,
)
from openjarvis.sarah.guardian import Guardian

G = Guardian()


def _msg(text, known=True, sender="+43123", channel="whatsapp"):
    return InboundMessage(
        channel=channel, sender=sender, text=text, known_contact=known
    )


def test_intents():
    assert classify_intent("Danke!") == "routine"
    assert (
        classify_intent("Hast du morgen um 10 Uhr Zeit für ein Meeting") == "scheduling"
    )
    assert classify_intent("Die Rechnung ist fällig") == "sensitive"
    assert classify_intent("Wie geht's dir?") == "question"


def test_default_drafts():
    d = decide(_msg("Wie geht's dir?"), AutonomyPolicy(), G)
    assert d.action == "draft" and d.reply


def test_assist_auto_sends_only_routine():
    pol = AutonomyPolicy(channel_levels={"whatsapp": AutonomyLevel.ASSIST})
    assert decide(_msg("Danke!"), pol, G).action == "auto_reply"
    assert decide(_msg("Wie geht's dir?"), pol, G).action == "draft"


def test_money_never_auto_even_autonomous():
    pol = AutonomyPolicy(default_level=AutonomyLevel.AUTONOMOUS)
    assert decide(_msg("Kannst du die 50 Euro zahlen?"), pol, G).action == "draft"


def test_unknown_contacts_capped_and_scams_quarantined():
    pol = AutonomyPolicy(default_level=AutonomyLevel.AUTONOMOUS)
    assert decide(_msg("Hallo, wer ist da?", known=False), pol, G).action == "notify"
    scam = _msg("Hallo Papa, neue Nummer! Bitte sofort 900€ überweisen", known=False)
    assert decide(scam, pol, G).action == "quarantine"


def test_reply_fn_used_and_failure_falls_back():
    pol = AutonomyPolicy()
    assert (
        decide(_msg("Wie geht's?"), pol, G, reply_fn=lambda m, i: "Gut, danke!").reply
        == "Gut, danke!"
    )

    def boom(m, i):
        raise RuntimeError("llm down")

    assert decide(_msg("Wie geht's?"), pol, G, reply_fn=boom).reply


def test_queue_roundtrip(tmp_path):
    q = ActionQueue(str(tmp_path / "core.db"))
    m = _msg("Wie geht's?")
    d = decide(m, q.load_policy(), G)
    qid = q.record(m, d)
    assert q.list("pending")[0]["id"] == qid
    item = q.resolve(qid, True, "Bestens!")
    assert item["status"] == "approved" and item["reply"] == "Bestens!"
    pol = AutonomyPolicy(default_level=3, signature="– P.")
    q.save_policy(pol)
    assert q.load_policy().signature == "– P."
    assert q.audit()
