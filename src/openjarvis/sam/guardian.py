# ruff: noqa: E501  (long regex patterns / spoken lines are clearer unwrapped)
"""Guardian — the protector module.

Scores inbound messages (WhatsApp, SMS, e-mail, …) for scam, phishing and
social-engineering signals *before* any autonomous action is taken.  Pure
heuristics, no network calls: fast, explainable and private.  German and
English patterns are covered, including the classic DACH scams
("Hallo Mama, das ist meine neue Nummer", fake parcel notices, bank
"Sicherheitsupdates", IBAN-change fraud).
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

_URL_RE = re.compile(r"(?i)\b((?:https?://|www\.)[^\s<>\"')\]]+)")

# (signal id, weight, regex, human explanation)
_PATTERNS: List[tuple] = [
    (
        "new_number",
        35,
        r"(neue (handy)?nummer|mein (handy|telefon) ist (kaputt|ins wasser)|"
        r"hallo (mama|papa|mami|papi)|hi (mum|mom|dad),? (this is|it'?s) my new number)",
        "Klassische 'Neue Nummer'-Familienbetrugsmasche",
    ),
    (
        "urgency",
        15,
        r"(dringend|sofort|umgehend|innerhalb (von )?\d+ ?(stunden|h)|letzte (mahnung|warnung)|"
        r"urgent|immediately|within \d+ hours|final (notice|warning)|act now)",
        "Künstlicher Zeitdruck",
    ),
    (
        "account_threat",
        20,
        r"(konto (wird|wurde) (gesperrt|eingeschränkt|deaktiviert)|ihr konto ist gesperrt|"
        r"account (has been |will be )?(suspended|locked|limited|disabled)|unusual (sign-?in|activity))",
        "Droht mit Kontosperre, um eine Reaktion zu erzwingen",
    ),
    (
        "credentials",
        30,
        r"(passwort|kennwort|\bpin\b|\btan\b|zugangsdaten|anmeldedaten|bestätigen sie ihre (daten|identität)|"
        r"verify your (account|identity)|confirm your (password|details)|login details|"
        r"verifizierungscode|bestätigungscode|2fa|one[- ]time code|sms[- ]code)",
        "Fordert Zugangsdaten oder Einmal-Codes an",
    ),
    (
        "payment",
        25,
        r"(gutschein ?(karte|code)|paysafe|google ?play ?karte|itunes ?karte|gift ?card|"
        r"western union|moneygram|bitcoin|krypto|crypto ?wallet|überweis(e|ung) (bitte|heute|sofort)|"
        r"kannst du (mir )?(kurz )?(geld|was) überweisen|send (me )?money|wire transfer|"
        r"\d+ ?(€|euro|eur)\b.{0,30}(überweis|schick|senden)|(geld|betrag).{0,30}überweis)",
        "Fordert Geld oder nicht rückverfolgbare Zahlung",
    ),
    (
        "iban_change",
        35,
        r"(neue (bank ?verbindung|iban|kontonummer)|geänderte bankverbindung|"
        r"(bank|account) details have changed|new (iban|bank account))",
        "Geänderte Bankverbindung (Rechnungs-/CEO-Betrug)",
    ),
    (
        "prize",
        25,
        r"(sie haben gewonnen|gewinner|gewinnspiel|you('ve| have) won|lottery|congratulations,? you)",
        "Gewinnversprechen, zu schön um wahr zu sein",
    ),
    (
        "parcel",
        15,
        r"(paket (konnte nicht|wird zurück)|zustellgebühr|zollgebühr|sendungsverfolgung|"
        r"parcel (could not|is on hold)|delivery fee|customs fee)",
        "Gefälschte Paket- bzw. Zustellgebühr-Nachricht",
    ),
    (
        "secrecy",
        15,
        r"(sag (es )?niemand|nicht weitersagen|keep this (between us|confidential)|don'?t tell anyone)",
        "Verlangt Geheimhaltung",
    ),
    (
        "remote_access",
        30,
        r"(anydesk|teamviewer|quicksupport|fernwartung|remote access|install (this|the) app)",
        "Drängt zu Fernwartungs-Software",
    ),
]

_SHORTENERS = {
    "bit.ly",
    "tinyurl.com",
    "t.co",
    "goo.gl",
    "ow.ly",
    "is.gd",
    "buff.ly",
    "cutt.ly",
    "rebrand.ly",
    "shorturl.at",
    "rb.gy",
    "t.ly",
    "s.id",
    "tiny.cc",
}
_RISKY_TLDS = {
    "zip",
    "mov",
    "top",
    "xyz",
    "click",
    "country",
    "kim",
    "work",
    "gq",
    "tk",
    "ml",
    "cf",
    "ga",
    "rest",
    "cam",
    "monster",
    "icu",
    "buzz",
}
# brand keyword -> official registrable domains
_BRANDS: Dict[str, set] = {
    "paypal": {"paypal.com", "paypal.de", "paypal.at", "paypal.me"},
    "amazon": {"amazon.com", "amazon.de", "amazon.at", "amazon.co.uk", "amzn.to"},
    "apple": {"apple.com", "icloud.com"},
    "microsoft": {"microsoft.com", "live.com", "outlook.com", "office.com"},
    "google": {"google.com", "google.at", "google.de", "gmail.com", "goo.gl"},
    "netflix": {"netflix.com"},
    "dhl": {"dhl.com", "dhl.de", "dhl.at"},
    "post": {"post.at", "deutschepost.de", "post.ch"},
    "sparkasse": {"sparkasse.at", "sparkasse.de"},
    "raiffeisen": {"raiffeisen.at", "raiffeisen.ch"},
    "erstebank": {"erstebank.at", "sparkasse.at"},
    "george": {"george.sparkasse.at"},
    "bawag": {"bawag.at", "bawagpsk.com"},
    "volksbank": {"volksbank.at", "volksbank.de"},
    "n26": {"n26.com"},
    "whatsapp": {"whatsapp.com", "wa.me"},
    "finanzonline": {"bmf.gv.at"},
}


@dataclass
class Signal:
    id: str
    weight: int
    detail: str


@dataclass
class ThreatReport:
    score: int
    level: str  # safe | caution | danger | critical
    signals: List[Signal] = field(default_factory=list)
    urls: List[str] = field(default_factory=list)
    recommendation: str = ""

    @property
    def blocks_autonomy(self) -> bool:
        return self.level in ("danger", "critical")

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["blocks_autonomy"] = self.blocks_autonomy
        return d


def _registrable(host: str) -> str:
    parts = host.lower().strip(".").split(".")
    if len(parts) >= 3 and parts[-2] in {"co", "com", "or", "gv", "ac"}:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def _analyse_url(url: str) -> List[Signal]:
    raw = url if "://" in url else f"http://{url}"
    try:
        host = (urlparse(raw).hostname or "").lower()
    except ValueError:
        return [Signal("bad_url", 20, f"Fehlerhafter Link: {url}")]
    if not host:
        return []
    sigs: List[Signal] = []
    reg = _registrable(host)
    if re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", host):
        sigs.append(
            Signal("ip_url", 30, f"Link zeigt auf eine nackte IP-Adresse ({host})")
        )
    if host.startswith("xn--") or ".xn--" in host:
        sigs.append(
            Signal("punycode", 30, f"Internationalisierte Doppelgänger-Domain ({host})")
        )
    if reg in _SHORTENERS:
        sigs.append(Signal("shortener", 15, f"Kurzlink verschleiert das Ziel ({reg})"))
    if host.rsplit(".", 1)[-1] in _RISKY_TLDS:
        sigs.append(
            Signal("risky_tld", 15, f"Häufig missbrauchte Top-Level-Domain ({host})")
        )
    for brand, official in _BRANDS.items():
        if brand in host and reg not in official and host not in official:
            sigs.append(
                Signal(
                    "brand_lookalike",
                    40,
                    f"Nutzt den Namen '{brand}', ist aber keine offizielle {brand}-Domain ({host})",
                )
            )
            break
    if host.count("-") >= 3 or len(host) > 45:
        sigs.append(
            Signal(
                "odd_domain",
                10,
                f"Ungewöhnlich lange oder zerstückelte Domain ({host})",
            )
        )
    return sigs


class Guardian:
    """Stateless threat scorer. Optionally knows trusted contacts/domains."""

    def __init__(
        self,
        trusted_senders: Optional[List[str]] = None,
        trusted_domains: Optional[List[str]] = None,
    ) -> None:
        self.trusted_senders = {s.lower() for s in (trusted_senders or [])}
        self.trusted_domains = {d.lower() for d in (trusted_domains or [])}
        self._compiled = [
            (sid, w, re.compile(p, re.IGNORECASE), why) for sid, w, p, why in _PATTERNS
        ]

    def assess(
        self,
        text: str,
        *,
        sender: str = "",
        known_contact: bool = False,
        channel: str = "",
    ) -> ThreatReport:
        text = text or ""
        signals: List[Signal] = []

        for sid, weight, rx, why in self._compiled:
            if rx.search(text):
                signals.append(Signal(sid, weight, why))

        urls = [u.rstrip(".,;:!?") for u in _URL_RE.findall(text)]
        for url in urls:
            host = _registrable(
                urlparse(url if "://" in url else f"http://{url}").hostname or ""
            )
            if host in self.trusted_domains:
                continue
            signals.extend(_analyse_url(url))

        # Display-name spoofing in e-mail: "PayPal <service@paypa1-secure.com>"
        m = re.match(r"\s*\"?([^<\"]+)\"?\s*<[^@]+@([^>]+)>", sender or "")
        if m:
            display, domain = m.group(1).lower(), _registrable(m.group(2))
            for brand, official in _BRANDS.items():
                if brand in display.replace(" ", "") and domain not in official:
                    signals.append(
                        Signal(
                            "display_spoof",
                            40,
                            f"Absendername gibt sich als '{brand}' aus, sendet aber von {domain}",
                        )
                    )
                    break

        ids = {s.id for s in signals}
        score = sum(s.weight for s in signals)
        # Combinations are far more telling than single words.
        if "new_number" in ids and "payment" in ids:
            score += 30
            signals.append(
                Signal(
                    "combo_family_scam",
                    30,
                    "Neue Nummer + Geldforderung = Lehrbuch-Familienbetrug",
                )
            )
        if ids & {"credentials", "account_threat"} and ids & {
            "brand_lookalike",
            "display_spoof",
            "shortener",
            "punycode",
            "ip_url",
        }:
            score += 25
            signals.append(
                Signal(
                    "combo_phishing",
                    25,
                    "Kontodruck kombiniert mit getarntem Link",
                )
            )

        sender_key = (sender or "").lower()
        trusted = known_contact or (sender_key and sender_key in self.trusted_senders)
        if trusted and "new_number" not in ids:
            score = int(score * 0.6)  # known people get benefit of the doubt
        elif not trusted and signals:
            score += 10
            signals.append(
                Signal("unknown_sender", 10, "Absender ist kein bekannter Kontakt")
            )

        score = max(0, min(100, score))
        if score >= 75:
            level = "critical"
        elif score >= 45:
            level = "danger"
        elif score >= 20:
            level = "caution"
        else:
            level = "safe"

        return ThreatReport(
            score=score,
            level=level,
            signals=signals,
            urls=urls,
            recommendation=self._recommend(level, ids),
        )

    @staticmethod
    def _recommend(level: str, ids: set) -> str:
        if level == "safe":
            return "Keine Bedrohungsmerkmale. Normale Behandlung."
        if "new_number" in ids:
            return (
                "Ruf die Person auf ihrer ALTEN, bekannten Nummer an, bevor du irgendetwas "
                "tust. Kein Geld, keine Codes."
            )
        if ids & {"iban_change"}:
            return "Bankänderung telefonisch über eine dir bekannte Nummer prüfen. Nicht zahlen."
        if ids & {"credentials", "account_threat"}:
            return (
                "Nicht klicken. Öffne den Dienst über die App oder ein Lesezeichen "
                "und prüfe dort."
            )
        if ids & {"remote_access"}:
            return "Niemals auf Zuruf Fernwartungs-Software installieren. Auflegen bzw. ignorieren."
        if level == "caution":
            return "Leicht verdächtig. Ich handle hier nicht selbstständig – sieh es dir bei Gelegenheit an."
        return "Als feindlich behandeln. Ich habe es von jeder autonomen Aktion ausgeschlossen."
