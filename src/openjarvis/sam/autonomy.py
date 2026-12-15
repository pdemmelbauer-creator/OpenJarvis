"""Autonomy core — decides what Sam may do on its own.

The design principle is *earned trust*: every channel and every contact has
an autonomy level, and hard safety rules sit above all levels.  Nothing is
sent in your name without either (a) your explicit approval in the action
queue or (b) a level you deliberately granted for that channel/contact.
Every decision is written to an audit log.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from enum import IntEnum
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from openjarvis.sam.guardian import Guardian, ThreatReport


class AutonomyLevel(IntEnum):
    OBSERVE = 0  # read & log only
    NOTIFY = 1  # tell Patrick when something matters
    DRAFT = 2  # prepare replies, Patrick approves (default)
    ASSIST = 3  # auto-send routine replies, draft the rest
    AUTONOMOUS = 4  # auto-send everything except sensitive/blocked


@dataclass
class InboundMessage:
    channel: str  # whatsapp | email | sms | telegram | ...
    sender: str  # phone number / address / handle
    text: str
    sender_name: str = ""
    known_contact: bool = False
    thread_id: str = ""
    received_at: float = field(default_factory=time.time)
    is_group: bool = False
    message_id: str = ""


@dataclass
class Decision:
    action: str  # log | notify | draft | auto_reply | quarantine
    intent: str
    level: int
    reason: str
    threat: Dict[str, Any]
    reply: str = ""
    queue_id: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def normalize_number(sender: str) -> str:
    """'+43 660 123' / '43660123@s.whatsapp.net' -> '43660123'."""
    base = (sender or "").split("@", 1)[0].split(":", 1)[0]
    digits = re.sub(r"\D", "", base)
    return digits.lstrip("0") if digits.startswith("00") else digits


# --------------------------------------------------------------------- intent
_INTENTS = [
    (
        "sensitive",
        r"(arzt|diagnose|befund|krank|anwalt|klage|vertrag|kündigung|gericht|"
        r"polizei|steuer|finanzamt|gehalt|kredit|schulden|lawyer|contract|"
        r"diagnos|termination|salary|loan|invoice|rechnung|mahnung)",
    ),
    (
        "money",
        r"(geld|überweis|bezahl|zahlung|€|eur\b|euro|paypal|iban|money|pay(ment)?)",
    ),
    (
        "scheduling",
        r"(termin|treffen|morgen|heute abend|uhr\b|wann hast du zeit|kalender|"
        r"verschieben|meeting|call\b|appointment|reschedule|available)",
    ),
    ("question", r"\?\s*$"),
    (
        "routine",
        r"^(ok(ay)?|danke|vielen dank|super|passt|alles klar|top|👍|gut|thx|thanks|"
        r"cool|perfekt|bis (dann|später|morgen)|gute nacht|guten morgen)[!. ]*$",
    ),
    ("newsletter", r"(newsletter|unsubscribe|abmelden|angebot|rabatt|% off|sale\b)"),
]
_INTENT_RX = [
    (name, re.compile(p, re.IGNORECASE | re.MULTILINE)) for name, p in _INTENTS
]


def classify_intent(text: str) -> str:
    t = (text or "").strip()
    for name, rx in _INTENT_RX:
        if rx.search(t):
            return name
    return "conversation"


# Intents that may be auto-sent at ASSIST level.
_ROUTINE_INTENTS = {"routine"}
# Intents that are never auto-sent, regardless of level.
_NEVER_AUTO = {"sensitive", "money"}

_TEMPLATES = {
    "routine": "👍",
    "scheduling": (
        "Danke für die Nachricht! Ich schaue mir den Termin an und melde mich "
        "gleich mit einer Bestätigung."
    ),
    "question": "Danke für die Frage – ich melde mich in Kürze ausführlich dazu.",
    "conversation": "Danke dir! Ich melde mich bald ausführlicher.",
    "money": "Danke, ich kümmere mich darum und melde mich.",
    "sensitive": "Danke für die Nachricht. Ich melde mich persönlich dazu.",
}


@dataclass
class AutonomyPolicy:
    default_level: int = AutonomyLevel.DRAFT
    channel_levels: Dict[str, int] = field(default_factory=dict)
    contact_levels: Dict[str, int] = field(default_factory=dict)
    unknown_contact_cap: int = AutonomyLevel.NOTIFY
    quiet_hours: List[int] = field(default_factory=lambda: [23, 7])
    signature: str = ""
    # number (digits only) -> display name; these count as known contacts
    known_contacts: Dict[str, str] = field(default_factory=dict)
    group_cap: int = AutonomyLevel.OBSERVE

    def is_known(self, sender: str) -> bool:
        return normalize_number(sender) in self.known_contacts

    def level_for(self, msg: InboundMessage) -> int:
        level = self.contact_levels.get(msg.sender.lower())
        if level is None:
            level = self.channel_levels.get(msg.channel, self.default_level)
        known = msg.known_contact or self.is_known(msg.sender)
        if not known and msg.sender.lower() not in self.contact_levels:
            level = min(level, self.unknown_contact_cap)
        if msg.is_group:
            level = min(level, self.group_cap)
        return int(level)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AutonomyPolicy":
        known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**known)


def decide(
    msg: InboundMessage,
    policy: AutonomyPolicy,
    guardian: Guardian,
    reply_fn: Optional[Callable[[InboundMessage, str], str]] = None,
) -> Decision:
    """Pure decision function — no side effects."""
    threat: ThreatReport = guardian.assess(
        msg.text,
        sender=msg.sender,
        known_contact=msg.known_contact,
        channel=msg.channel,
    )
    intent = classify_intent(msg.text)
    level = policy.level_for(msg)

    if threat.blocks_autonomy:
        return Decision(
            "quarantine",
            intent,
            level,
            f"Guardian: {threat.level} ({threat.score}). {threat.recommendation}",
            threat.to_dict(),
        )
    if intent == "newsletter":
        return Decision(
            "log",
            intent,
            level,
            "Newsletter/Werbung – still abgelegt.",
            threat.to_dict(),
        )
    if level <= AutonomyLevel.OBSERVE:
        return Decision(
            "log",
            intent,
            level,
            "Nur beobachten für diesen Kanal/Kontakt.",
            threat.to_dict(),
        )
    if level == AutonomyLevel.NOTIFY:
        return Decision(
            "notify",
            intent,
            level,
            "Nur melden: du entscheidest über die Antwort.",
            threat.to_dict(),
        )

    def _reply() -> str:
        text = ""
        if reply_fn is not None:
            try:
                text = (reply_fn(msg, intent) or "").strip()
            except Exception:  # LLM down → fall back to template
                text = ""
        text = text or _TEMPLATES.get(intent, _TEMPLATES["conversation"])
        if policy.signature and intent != "routine":
            text = f"{text}\n{policy.signature}"
        return text

    can_auto = (
        threat.level == "safe"
        and intent not in _NEVER_AUTO
        and (
            (level == AutonomyLevel.ASSIST and intent in _ROUTINE_INTENTS)
            or level >= AutonomyLevel.AUTONOMOUS
        )
    )
    if can_auto:
        return Decision(
            "auto_reply",
            intent,
            level,
            f"Stufe {level} erlaubt autonome Behandlung von '{intent}'.",
            threat.to_dict(),
            reply=_reply(),
        )
    reason = (
        f"'{intent}' wird nie ohne Freigabe gesendet."
        if intent in _NEVER_AUTO
        else f"Stufe {level}: Entwurf wartet auf deine Freigabe."
    )
    return Decision("draft", intent, level, reason, threat.to_dict(), reply=_reply())


# ---------------------------------------------------------------- persistence
def _default_path() -> str:
    path = Path.home() / ".openjarvis" / "sam_core.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    return str(path)


class ActionQueue:
    """Approval queue + immutable audit log + persisted policy."""

    def __init__(self, db_path: str = "") -> None:
        self._conn = sqlite3.connect(
            db_path or _default_path(), check_same_thread=False
        )
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock, self._conn:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS actions (
                    id TEXT PRIMARY KEY,
                    channel TEXT, sender TEXT, sender_name TEXT, thread_id TEXT,
                    inbound TEXT, reply TEXT, action TEXT, intent TEXT,
                    reason TEXT, threat TEXT, status TEXT,
                    created_at REAL, resolved_at REAL
                );
                CREATE TABLE IF NOT EXISTS audit (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL, kind TEXT, summary TEXT, data TEXT
                );
                CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
                CREATE TABLE IF NOT EXISTS seen (id TEXT PRIMARY KEY, ts REAL);
                """
            )

    # ---- audit
    def log(
        self, kind: str, summary: str, data: Optional[Dict[str, Any]] = None
    ) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO audit(ts, kind, summary, data) VALUES (?,?,?,?)",
                (
                    time.time(),
                    kind,
                    summary,
                    json.dumps(data or {}, ensure_ascii=False),
                ),
            )

    def audit(self, limit: int = 50) -> List[Dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [{**dict(r), "data": json.loads(r["data"] or "{}")} for r in rows]

    # ---- policy
    def load_policy(self) -> AutonomyPolicy:
        row = self._conn.execute(
            "SELECT value FROM settings WHERE key='policy'"
        ).fetchone()
        return AutonomyPolicy.from_dict(json.loads(row[0])) if row else AutonomyPolicy()

    def save_policy(self, policy: AutonomyPolicy) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO settings(key, value) VALUES ('policy', ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (json.dumps(policy.to_dict()),),
            )

    # ---- queue
    def record(self, msg: InboundMessage, decision: Decision) -> str:
        status = {
            "draft": "pending",
            "auto_reply": "sending",
            "quarantine": "quarantined",
            "notify": "notified",
            "log": "logged",
        }[decision.action]
        qid = uuid.uuid4().hex[:12]
        now = time.time()
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO actions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    qid,
                    msg.channel,
                    msg.sender,
                    msg.sender_name,
                    msg.thread_id,
                    msg.text,
                    decision.reply,
                    decision.action,
                    decision.intent,
                    decision.reason,
                    json.dumps(decision.threat, ensure_ascii=False),
                    status,
                    now,
                    now if status != "pending" else None,
                ),
            )
        decision.queue_id = qid
        self.log(
            decision.action,
            f"{msg.channel}/{msg.sender_name or msg.sender}: {decision.reason}",
            {"queue_id": qid, "intent": decision.intent},
        )
        return qid

    def _row(self, r: sqlite3.Row) -> Dict[str, Any]:
        d = dict(r)
        d["threat"] = json.loads(d.get("threat") or "{}")
        return d

    def list(
        self, status: Optional[str] = None, limit: int = 50
    ) -> List[Dict[str, Any]]:
        if status:
            rows = self._conn.execute(
                "SELECT * FROM actions WHERE status=? ORDER BY created_at DESC LIMIT ?",
                (status, limit),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM actions ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [self._row(r) for r in rows]

    def get(self, qid: str) -> Optional[Dict[str, Any]]:
        r = self._conn.execute("SELECT * FROM actions WHERE id=?", (qid,)).fetchone()
        return self._row(r) if r else None

    def resolve(
        self, qid: str, approve: bool, edited_reply: Optional[str] = None
    ) -> Dict[str, Any]:
        item = self.get(qid)
        if item is None:
            raise KeyError(qid)
        if item["status"] != "pending":
            raise ValueError(f"action {qid} is already {item['status']}")
        status = "approved" if approve else "rejected"
        reply = edited_reply if edited_reply is not None else item["reply"]
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE actions SET status=?, reply=?, resolved_at=? WHERE id=?",
                (status, reply, time.time(), qid),
            )
        self.log(
            status,
            f"{item['channel']}/{item['sender_name'] or item['sender']}",
            {"queue_id": qid},
        )
        return self.get(qid)  # type: ignore[return-value]

    def mark_sent(self, qid: str) -> None:
        self.set_status(qid, "sent")

    def set_status(self, qid: str, status: str) -> None:
        with self._lock, self._conn:
            self._conn.execute("UPDATE actions SET status=? WHERE id=?", (status, qid))

    def seen(self, message_id: str) -> bool:
        """Return True if this message id was already processed (webhook retries)."""
        if not message_id:
            return False
        with self._lock, self._conn:
            cur = self._conn.execute(
                "INSERT OR IGNORE INTO seen(id, ts) VALUES (?, ?)",
                (message_id, time.time()),
            )
            return cur.rowcount == 0

    def supersede(self, thread_id: str) -> int:
        """Patrick answered a chat himself: drop Sam's pending drafts for it."""
        with self._lock, self._conn:
            cur = self._conn.execute(
                "UPDATE actions SET status='superseded', resolved_at=? "
                "WHERE status='pending' AND thread_id=?",
                (time.time(), thread_id),
            )
        if cur.rowcount:
            self.log(
                "superseded",
                f"{cur.rowcount} Entwurf/Entwürfe – du hast selbst geantwortet",
                {"thread_id": thread_id},
            )
        return cur.rowcount

    def stats(self) -> Dict[str, int]:
        rows = self._conn.execute(
            "SELECT status, COUNT(*) FROM actions GROUP BY status"
        ).fetchall()
        return {r[0]: r[1] for r in rows}
