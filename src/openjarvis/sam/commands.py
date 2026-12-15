# ruff: noqa: E501  (spoken sentences and regexes read better unwrapped)
"""Voice command engine — turns a spoken German sentence into an action.

The dashboard has no buttons: everything Patrick wants happens by voice.
This module is deliberately rule-based (fast, offline, testable); anything
it does not recognise falls through to the LLM in Sam's persona, if an engine
is running.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, Optional

from openjarvis.sam.autonomy import ActionQueue, normalize_number
from openjarvis.sam.brain import SecondBrain
from openjarvis.sam.guardian import Guardian
from openjarvis.sam.voice import VoiceLines

WAKE_RE = re.compile(
    r"^\s*(hey |hallo |ok(ay)? )?(sam|samm|sem|säm|sämm)\b[\s,.:!-]*", re.I
)

_NUMBERS = {
    "null": 0,
    "eins": 1,
    "einer": 1,
    "zwei": 2,
    "drei": 3,
    "vier": 4,
    "beobachten": 0,
    "melden": 1,
    "entwurf": 2,
    "entwürfe": 2,
    "assistenz": 3,
    "autonom": 4,
    "voll": 4,
}
_CHANNELS = {
    "whatsapp": "whatsapp",
    "whats app": "whatsapp",
    "e-mail": "email",
    "email": "email",
    "mail": "email",
    "mails": "email",
    "sms": "sms",
    "imessage": "sms",
    "telegram": "telegram",
    "standard": None,
    "allgemein": None,
    "überall": None,
    "alles": None,
}
_LEVEL_DE = {
    "safe": "unbedenklich",
    "caution": "Vorsicht",
    "danger": "gefährlich",
    "critical": "kritisch",
}
LEVEL_NAMES = ["Beobachten", "Melden", "Entwurf", "Assistenz", "Autonom"]


@dataclass
class CommandResult:
    speech: str
    action: str
    focus_id: str = ""
    data: Dict[str, Any] = field(default_factory=dict)
    expects_reply: bool = False  # keep the mic open without wake word

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def strip_wake_word(text: str) -> str:
    return WAKE_RE.sub("", text or "", count=1).strip()


def _short(text: str, n: int = 160) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1].rsplit(" ", 1)[0] + " …"


class Commander:
    def __init__(
        self,
        brain: SecondBrain,
        queue: ActionQueue,
        voice: Optional[VoiceLines] = None,
        chat_fn: Optional[Callable[[str], str]] = None,
        dispatch_fn: Optional[Callable[[Dict[str, Any]], bool]] = None,
    ) -> None:
        self.brain = brain
        self.queue = queue
        self.voice = voice or VoiceLines()
        self.chat_fn = chat_fn
        self.dispatch_fn = dispatch_fn

    # ---------------------------------------------------------------- entry
    def handle(self, utterance: str, focus_id: str = "") -> CommandResult:
        text = strip_wake_word(utterance)
        low = text.lower().strip(" .!?")
        if not low:
            return CommandResult("Ich höre.", "listen", focus_id, expects_reply=True)

        for matcher in (
            self._stop,
            self._approve,
            self._reject,
            self._edit,
            self._contact,
            self._remember,
            self._recall,
            self._autonomy,
            self._scan,
            self._queue,
            self._status,
        ):
            res = matcher(text, low, focus_id)
            if res is not None:
                return res
        return self._chat(text, focus_id)

    # ------------------------------------------------------------- helpers
    def _confirmed(self, focus_id: str):
        """Item Patrick has actually heard — or an announcement of one first."""
        item = self._focused(focus_id)
        if item is None:
            return None, CommandResult("Es liegt nichts zur Freigabe bereit.", "noop")
        if item["id"] != focus_id:
            return None, self._announce(item, prefix="Zuerst zur Kontrolle: ")
        return item, None

    def _focused(self, focus_id: str) -> Optional[Dict[str, Any]]:
        if focus_id:
            item = self.queue.get(focus_id)
            if item and item["status"] == "pending":
                return item
        pending = self.queue.list("pending", limit=200)
        return pending[-1] if pending else None  # oldest first

    def _announce(self, item: Dict[str, Any], prefix: str = "") -> CommandResult:
        who = item["sender_name"] or item["sender"]
        speech = (
            f"{prefix}{who} über {item['channel']}: {_short(item['inbound'])} "
            f"Mein Entwurf: {_short(item['reply'])} Senden, ändern oder verwerfen?"
        ).strip()
        return CommandResult(
            speech, "announce", item["id"], {"item": item}, expects_reply=True
        )

    def _next_after(self, speech: str) -> CommandResult:
        nxt = self._focused("")
        if nxt is None:
            return CommandResult(f"{speech} {self.voice.line('queue_empty')}", "done")
        return self._announce(nxt, prefix=f"{speech} Nächste: ")

    # ------------------------------------------------------------ matchers
    def _stop(self, text, low, focus_id):
        if re.fullmatch(
            r"(stopp?|ruhe|still|sei still|danke,? das war'?s|pause|halt)", low
        ):
            return CommandResult("", "stop")
        return None

    def _approve(self, text, low, focus_id):
        if not re.fullmatch(
            r"(ja,? )?(senden|schick(e|'s)?( (es|sie|ab|das))?( ab)?|abschicken|freigeben|"
            r"passt,? (senden|schicken)|ja,? (bitte|mach|schick)( das)?|genehmigt|raus damit)",
            low,
        ):
            return None
        item, early = self._confirmed(focus_id)
        if early is not None:
            return early
        return self._finish(item, approve=True)

    def _reject(self, text, low, focus_id):
        if not re.fullmatch(
            r"(nein,? )?(verwerfen|verwirf( das| es)?|löschen|lösch( das| es)?|nicht senden|"
            r"ignorieren|ignorier( das| es)?|weg damit|nein)",
            low,
        ):
            return None
        item, early = self._confirmed(focus_id)
        if early is not None:
            return early
        self.queue.resolve(item["id"], approve=False)
        return self._next_after("Verworfen.")

    def _edit(self, text, low, focus_id):
        m = re.match(
            r"(?:antworte(?: ihm| ihr)?(?: stattdessen| lieber)?|"
            r"schreib(?:e)? (?:ihm|ihr|zurück)(?: stattdessen| lieber)?|"
            r"ändere (?:es |das |den entwurf )?(?:auf|zu))[:,]?\s+(.+)",
            text,
            re.I,
        )
        if not m:
            return None
        if self._focused(focus_id) is None:
            return None  # not about a draft → treat as normal chat
        item, early = self._confirmed(focus_id)
        if early is not None:
            return early
        return self._finish(item, approve=True, reply=m.group(1).strip())

    def _finish(
        self, item, approve: bool, reply: Optional[str] = None
    ) -> CommandResult:
        resolved = self.queue.resolve(item["id"], approve, reply)
        sent = False
        if self.dispatch_fn is not None:
            try:
                sent = bool(self.dispatch_fn(resolved))
            except Exception:
                sent = False
        if sent:
            self.queue.mark_sent(item["id"])
            return self._next_after("Gesendet.")
        return self._next_after(
            "Freigegeben. Der Kanal ist noch nicht verbunden, die Antwort liegt bereit."
        )

    def _contact(self, text, low, focus_id):
        m = re.match(
            r"(?:(?:speicher(?:e)?|merk dir|notier(?:e)?) (?:den|diesen|die|diese) "
            r"(?:kontakt|nummer|person) als|das ist ein bekannter kontakt,? (?:namens )?|"
            r"(?:den|diesen) kontakt kenne ich,? (?:das ist )?)\s*(.*)",
            text,
            re.I,
        )
        if not m and not re.fullmatch(
            r"(das ist ein bekannter kontakt|den kenne ich|"
            r"die kenne ich|kenne ich)",
            low,
        ):
            return None
        item = self.queue.get(focus_id) if focus_id else None
        if item is None:
            recent = [a for a in self.queue.list(limit=10) if a["channel"] != "voice"]
            item = recent[0] if recent else None
        if item is None:
            return CommandResult("Ich weiß nicht, welchen Kontakt du meinst.", "noop")
        if (item.get("threat") or {}).get("level") in ("danger", "critical"):
            return CommandResult(
                "Diese Nummer habe ich als Betrug eingestuft. Ich speichere sie nicht als "
                "bekannten Kontakt. Wenn du sicher bist, ruf die Person zuerst über die "
                "alte Nummer an.",
                "refused",
            )
        name = (
            (m.group(1) if m else "").strip(" .")
            or item["sender_name"]
            or item["sender"]
        )
        pol = self.queue.load_policy()
        number = normalize_number(item["sender"])
        pol.known_contacts = {**pol.known_contacts, number: name}
        self.queue.save_policy(pol)
        self.queue.log("contact", f"Bekannter Kontakt: {name}", {"number": number})
        return CommandResult(
            f"{name} ist jetzt ein bekannter Kontakt. Für diese Person gelten ab sofort "
            "deine normalen Autonomiestufen.",
            "contact",
            data={"number": number, "name": name},
        )

    def _remember(self, text, low, focus_id):
        m = re.match(
            r"(?:merk(?:e)? dir|notier(?:e)?|speicher(?:e)?|vergiss nicht)"
            r"(?: bitte)?(?:,? dass)?[:,]?\s+(.+)",
            text,
            re.I,
        )
        if not m:
            return None
        content = m.group(1).strip(" .")
        kind = (
            "task"
            if re.search(
                r"\b(muss|soll|nicht vergessen|erledigen|bis)\b", content, re.I
            )
            else "note"
        )
        title = _short(content, 48).rstrip(" …")
        node = self.brain.capture(title, content, kind=kind, source="voice")
        self.queue.log(
            "memory", f"Per Sprache gespeichert: '{node.title}'", {"node": node.id}
        )
        return CommandResult(
            self.voice.line("memory_saved"), "remember", data={"node": node.to_dict()}
        )

    def _recall(self, text, low, focus_id):
        m = re.match(
            r"(?:was weißt du (?:über|von|zu)|erinnere mich an|"
            r"was hab(?:e)? ich (?:über|zu) |such(?:e)? (?:nach )?)\s*(.+)",
            text,
            re.I,
        )
        if not m:
            return None
        topic = m.group(1).strip(" ?.")
        hits = self.brain.search(topic, limit=3)
        if not hits:
            return CommandResult(
                f"Zu {topic} habe ich nichts. Erzähl mir davon, dann merke ich es mir.",
                "recall",
                expects_reply=True,
            )
        top = hits[0]
        speech = f"{top['title']}: {_short(top['body'] or 'ohne Details', 200)}"
        if len(hits) > 1:
            speech += " Verwandt: " + ", ".join(h["title"] for h in hits[1:]) + "."
        return CommandResult(speech, "recall", data={"results": hits})

    def _autonomy(self, text, low, focus_id):
        if "autonomie" not in low and "stufe" not in low:
            return None
        m = re.search(r"\b(auf|stufe)\s+(\d|\w+)", low)
        if not m:
            pol = self.queue.load_policy()
            return CommandResult(
                f"Standard ist Stufe {pol.default_level}, {LEVEL_NAMES[pol.default_level]}.",
                "autonomy_info",
            )
        raw = m.group(2)
        level = int(raw) if raw.isdigit() else _NUMBERS.get(raw)
        if level is None or not 0 <= level <= 4:
            return CommandResult("Stufen gehen von null bis vier.", "error")
        channel = None
        for word, ch in _CHANNELS.items():
            if word in low:
                channel = ch
                break
        pol = self.queue.load_policy()
        old = (
            pol.channel_levels.get(channel, pol.default_level)
            if channel
            else pol.default_level
        )
        if channel:
            pol.channel_levels = {**pol.channel_levels, channel: level}
        else:
            pol.default_level = level
        self.queue.save_policy(pol)
        self.queue.log(
            "policy", f"Autonomie {channel or 'Standard'} → {level} (Sprache)"
        )
        event = (
            "autonomy_raised"
            if level > old
            else "autonomy_lowered"
            if level < old
            else "idle"
        )
        where = {
            "email": "E-Mail",
            "whatsapp": "WhatsApp",
            "sms": "SMS",
            "telegram": "Telegram",
        }.get(channel or "", "Standard")
        return CommandResult(
            f"{where} auf Stufe {level}, {LEVEL_NAMES[level]}. {self.voice.line(event)}",
            "autonomy",
            data={"policy": pol.to_dict()},
        )

    def _scan(self, text, low, focus_id):
        m = re.match(
            r"(?:prüf(?:e)?|check(?:e)?|ist (?:das|diese nachricht) (?:sicher|echt))"
            r"(?: (?:die|diese) nachricht)?[:,]?\s*(.*)",
            text,
            re.I,
        )
        if not m:
            return None
        target = m.group(1).strip()
        if not target:
            item = self._focused(focus_id)
            if item is None:
                return CommandResult(
                    "Was soll ich prüfen? Lies mir die Nachricht vor.",
                    "scan",
                    expects_reply=True,
                )
            target = item["inbound"]
        report = Guardian().assess(target)
        if report.level == "safe":
            speech = "Unauffällig. Keine Betrugsmerkmale."
        else:
            reasons = "; ".join(s.detail for s in report.signals[:2])
            level = _LEVEL_DE.get(report.level, report.level)
            speech = (
                f"Stufe {level}, {report.score} Punkte. {reasons}. "
                f"{report.recommendation}"
            )
        return CommandResult(speech, "scan", data={"report": report.to_dict()})

    def _queue(self, text, low, focus_id):
        consent = not focus_id and re.fullmatch(
            r"(ja|gerne|ok(ay)?|bitte|mach( das)?|leg los)", low
        )
        if not consent and not re.search(
            r"(was gibt'?s neues|neuigkeiten|freigaben|nachrichten|posteingang|"
            r"lies (mir )?vor|was liegt an|nächste)",
            low,
        ):
            return None
        pending = self.queue.list("pending", limit=200)
        if not pending:
            return CommandResult(self.voice.line("queue_empty"), "queue")
        prefix = f"{len(pending)} offen. " if len(pending) > 1 else ""
        return self._announce(pending[-1], prefix=prefix)

    def _status(self, text, low, focus_id):
        if not re.search(
            r"(lagebericht|status|wie ist die lage|wie sieht'?s aus|bericht|"
            r"zusammenfassung|überblick)",
            low,
        ):
            return None
        st = self.queue.stats()
        b = self.brain.stats()
        threats = st.get("quarantined", 0)
        pend = st.get("pending", 0)
        speech = (
            f"{b['nodes']} Erinnerungen, {b['edges']} Verbindungen. "
            f"{pend} offene Freigaben, {threats} Bedrohungen abgewehrt."
        )
        if pend:
            speech += " Soll ich vorlesen?"
        return CommandResult(speech, "status", expects_reply=bool(pend))

    def _chat(self, text, focus_id):
        if self.chat_fn is not None:
            try:
                answer = (self.chat_fn(text) or "").strip()
                if answer:
                    return CommandResult(answer, "chat", focus_id, expects_reply=True)
            except Exception:
                pass
        return CommandResult(
            "Das habe ich nicht eindeutig verstanden. Sag zum Beispiel: Lagebericht, "
            "merk dir, was weißt du über, oder lies vor.",
            "unknown",
            focus_id,
            expects_reply=True,
        )
