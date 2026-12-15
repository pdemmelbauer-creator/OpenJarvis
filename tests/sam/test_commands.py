import pytest

from openjarvis.sam.autonomy import ActionQueue, InboundMessage, decide
from openjarvis.sam.brain import SecondBrain
from openjarvis.sam.commands import Commander, strip_wake_word
from openjarvis.sam.guardian import Guardian


@pytest.fixture()
def sam(tmp_path):
    brain = SecondBrain(str(tmp_path / "b.db"))
    queue = ActionQueue(str(tmp_path / "c.db"))
    sent = []
    cmd = Commander(brain, queue, dispatch_fn=lambda item: sent.append(item) or True)
    cmd.sent = sent
    return cmd


def _pending(cmd, text="Hast du morgen Zeit fürs Meeting?", who="Markus"):
    m = InboundMessage("whatsapp", "+43", text, who, True)
    return cmd.queue.record(m, decide(m, cmd.queue.load_policy(), Guardian()))


def test_wake_word():
    assert strip_wake_word("Sam, Lagebericht") == "Lagebericht"
    assert strip_wake_word("hey sem: merk dir x") == "merk dir x"


def test_remember_and_recall(sam):
    r = sam.handle("Sam, merk dir dass Lisa am 14. März Geburtstag hat")
    assert r.action == "remember"
    r = sam.handle("Sam, was weißt du über Lisa?")
    assert r.action == "recall" and "März" in r.speech


def test_read_then_approve_requires_focus(sam):
    qid = _pending(sam)
    # "senden" without having heard the item → announce first, send nothing
    r = sam.handle("senden")
    assert r.action == "announce" and r.focus_id == qid and not sam.sent
    r = sam.handle("Sam, senden", focus_id=qid)
    assert r.action == "done" and sam.sent[0]["id"] == qid
    assert sam.queue.get(qid)["status"] == "sent"


def test_edit_and_reject_chain(sam):
    a = _pending(sam, who="Anna")
    b = _pending(sam, text="Kommst du am Samstag?", who="Ben")
    r = sam.handle("lies vor")
    assert r.focus_id == a and "2 offen" in r.speech
    r = sam.handle("antworte stattdessen: Ja, 18 Uhr passt.", focus_id=a)
    assert sam.sent[-1]["reply"] == "Ja, 18 Uhr passt."
    assert r.focus_id == b  # moves on to the next one automatically
    r = sam.handle("verwerfen", focus_id=b)
    assert sam.queue.get(b)["status"] == "rejected"


def test_autonomy_and_status(sam):
    r = sam.handle("Sam, setz die Autonomie für WhatsApp auf drei")
    assert sam.queue.load_policy().channel_levels["whatsapp"] == 3, r.speech
    sam.handle("Autonomie auf eins")
    assert sam.queue.load_policy().default_level == 1
    assert sam.handle("Lagebericht").action == "status"


def test_scan_and_unknown(sam):
    r = sam.handle("prüfe: Hallo Mama, neue Nummer, bitte dringend 500 Euro überweisen")
    assert r.action == "scan" and "kritisch" in r.speech
    assert sam.handle("Wie wird das Wetter?").action == "unknown"
    sam.chat_fn = lambda t: "Sonnig."
    assert sam.handle("Wie wird das Wetter?").speech == "Sonnig."
    assert sam.handle("Stopp").action == "stop"


def test_yes_after_arrival_reads_never_sends(sam):
    qid = _pending(sam)
    r = sam.handle("ja bitte")  # answer to "Soll ich vorlesen?"
    assert r.action == "announce" and r.focus_id == qid and not sam.sent
    assert sam.handle("ja").action == "announce"


def test_contact_learning_and_scam_refusal(sam):
    m = InboundMessage(
        "whatsapp", "4366012345@s.whatsapp.net", "Hi, wer ist da?", "", False
    )
    qid = sam.queue.record(m, decide(m, sam.queue.load_policy(), Guardian()))
    r = sam.handle("Sam, speichere den Kontakt als Tante Eva", focus_id=qid)
    assert r.action == "contact"
    assert sam.queue.load_policy().known_contacts["4366012345"] == "Tante Eva"
    scam = InboundMessage(
        "whatsapp", "+44 7700", "Hallo Mama neue Nummer, dringend 900 Euro überweisen"
    )
    sid = sam.queue.record(scam, decide(scam, sam.queue.load_policy(), Guardian()))
    assert sam.handle("das ist ein bekannter Kontakt", focus_id=sid).action == "refused"
