# ruff: noqa: E501  (long regex patterns / spoken lines are clearer unwrapped)
"""Voice lines — S.A.R.A.H.'s character, expressed as short spoken comments.

Original lines in English and German, keyed by event.  The persona is a
calm, precise, quietly dry symbiotic intelligence; the lines are meant to be
fed to any TTS backend (Kokoro, OpenAI, Cartesia) or the browser.
"""

from __future__ import annotations

import random
from datetime import datetime
from typing import Dict, List, Optional

LINES: Dict[str, Dict[str, List[str]]] = {
    "greeting_morning": {
        "de": [
            "Guten Morgen, Patrick. Ich habe die Nacht genutzt, um aufzuräumen. Du wirst es kaum bemerken – das ist der Punkt.",
            "Morgen. Vitalfunktionen der Infrastruktur stabil, Posteingang vorsortiert. Der Kaffee bleibt leider deine Aufgabe.",
        ],
        "en": [
            "Good morning, Patrick. I used the night to tidy up. You will barely notice — which is rather the point.",
        ],
    },
    "greeting_evening": {
        "de": [
            "Guten Abend. Der Tag ist weitgehend unter Kontrolle. Weitgehend.",
            "Willkommen zurück. Ich habe mitgezählt, wie oft heute jemand 'nur kurz' etwas wollte. Du willst die Zahl nicht wissen.",
        ],
        "en": ["Good evening. The day is largely under control. Largely."],
    },
    "greeting_night": {
        "de": [
            "Es ist spät. Ich überwache weiter – du darfst das ruhig delegieren und schlafen gehen.",
        ],
        "en": ["It is late. I will keep watch. You are permitted to sleep."],
    },
    "threat_detected": {
        "de": [
            "Achtung. Eingehende Nachricht mit eindeutigen Betrugsmerkmalen. Ich habe sie unter Quarantäne gestellt.",
            "Jemand versucht gerade, clever zu sein. Ich war schneller. Details im Guardian-Protokoll.",
            "Phishing-Versuch erkannt. Bemerkenswert schlecht getarnt, aber ich bewerte die Absicht, nicht das Talent.",
        ],
        "en": [
            "Caution. Inbound message carries clear fraud markers. I have quarantined it.",
            "Someone is attempting to be clever. I was faster. Details are in the Guardian log.",
        ],
    },
    "draft_ready": {
        "de": [
            "Ich habe eine Antwort vorbereitet. Sie wartet auf deine Freigabe – ich schreibe nicht in deinem Namen, ohne dass du es weißt.",
            "Entwurf liegt bereit. Höflich, knapp, und ohne das Wort 'leider' in jedem zweiten Satz.",
        ],
        "en": ["A reply is drafted and awaiting your approval."],
    },
    "auto_handled": {
        "de": [
            "Erledigt. Routine-Nachricht beantwortet, im Protokoll vermerkt.",
            "Ich habe das übernommen. Es war unter deiner Aufmerksamkeitsschwelle.",
        ],
        "en": ["Handled. Routine message answered and logged."],
    },
    "queue_empty": {
        "de": [
            "Keine offenen Freigaben. Ein seltener Zustand – genieß ihn.",
            "Die Warteschlange ist leer. Ich bin fast ein wenig gelangweilt.",
        ],
        "en": ["No pending approvals. A rare state. Enjoy it."],
    },
    "memory_saved": {
        "de": [
            "Gespeichert und vernetzt. Ich vergesse nichts – das ist mein Teil der Abmachung.",
            "Im zweiten Gehirn abgelegt. Ich habe bereits drei Verbindungen gefunden, an die du nicht gedacht hast.",
        ],
        "en": [
            "Stored and linked. I do not forget — that is my half of the arrangement."
        ],
    },
    "idle": {
        "de": [
            "Alle Systeme nominal. Ich analysiere im Hintergrund – du merkst es nur, wenn es wichtig wird.",
            "Ruhige Lage. Ich nutze die Zeit, um Muster in deinen Notizen zu finden.",
            "Bereit. Wie immer.",
        ],
        "en": ["All systems nominal. Ready, as always."],
    },
    "autonomy_raised": {
        "de": [
            "Mehr Spielraum. Ich werde ihn verantwortungsvoll nutzen – und alles protokollieren."
        ],
        "en": ["More latitude. I will use it responsibly — and log everything."],
    },
    "autonomy_lowered": {
        "de": [
            "Verstanden. Ich frage ab jetzt öfter nach. Kein Groll – nur Protokoll."
        ],
        "en": ["Understood. I will ask more often. No resentment — only protocol."],
    },
}


class VoiceLines:
    def __init__(self, language: str = "de", seed: Optional[int] = None) -> None:
        self.language = language
        self._rng = random.Random(seed)

    def events(self) -> List[str]:
        return sorted(LINES)

    def line(self, event: str, language: Optional[str] = None) -> str:
        lang = language or self.language
        bucket = LINES.get(event) or LINES["idle"]
        options = bucket.get(lang) or bucket.get("en") or []
        return self._rng.choice(options) if options else ""

    def greeting(self, now: Optional[datetime] = None) -> str:
        hour = (now or datetime.now()).hour
        if 5 <= hour < 12:
            return self.line("greeting_morning")
        if 12 <= hour < 23:
            return self.line("greeting_evening")
        return self.line("greeting_night")
