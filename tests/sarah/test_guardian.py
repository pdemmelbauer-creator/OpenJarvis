# ruff: noqa: E501  (long regex patterns / spoken lines are clearer unwrapped)
import pytest

from openjarvis.sarah.guardian import Guardian

g = Guardian(trusted_domains=["example.org"])


@pytest.mark.parametrize(
    "text,sender,min_level",
    [
        (
            "Hallo Mama, das ist meine neue Nummer. Kannst du mir kurz Geld überweisen? Dringend!",
            "+43 660 1234567",
            "critical",
        ),
        (
            "Ihr Konto wurde gesperrt. Bestätigen Sie Ihre Daten: https://paypal-secure-login.xyz/verify",
            "",
            "critical",
        ),
        (
            "Ihr Paket konnte nicht zugestellt werden. Zustellgebühr 1,99 €: bit.ly/3abc",
            "",
            "caution",
        ),
    ],
)
def test_scams_detected(text, sender, min_level):
    order = ["safe", "caution", "danger", "critical"]
    r = g.assess(text, sender=sender)
    assert order.index(r.level) >= order.index(min_level), r.to_dict()


def test_display_name_spoof():
    r = g.assess(
        "Bitte Rechnung prüfen", sender='"PayPal Service" <noreply@paypa1-help.com>'
    )
    assert any(s.id == "display_spoof" for s in r.signals)


def test_benign_messages_are_safe():
    for text in [
        "Treffen wir uns morgen um 18 Uhr?",
        "Danke dir, passt!",
        "Schau mal: https://www.paypal.com/at/home",
        "Doku: https://docs.example.org/x",
    ]:
        r = g.assess(text, known_contact=True)
        assert r.level == "safe", (text, r.to_dict())
        assert not r.blocks_autonomy
