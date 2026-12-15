# ruff: noqa: E501  (long docstrings / env descriptions)
"""SamCore — the single pipeline every incoming message goes through.

    channel adapter ─► SamCore.process() ─► Guardian ─► autonomy decision
                                               │
                         queue / audit ◄───────┴──► dispatch (auto-replies)

Shared by the HTTP routes, the WhatsApp adapters and the voice commands.
"""

from __future__ import annotations

import logging
import os
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from openjarvis.sam.autonomy import (
    ActionQueue,
    Decision,
    InboundMessage,
    decide,
    normalize_number,
)
from openjarvis.sam.brain import SecondBrain
from openjarvis.sam.guardian import Guardian
from openjarvis.sam.voice import VoiceLines

logger = logging.getLogger(__name__)

PERSONA_PATH = Path(__file__).with_name("persona.md")

SAM_VOICE_INSTRUCTIONS = (
    "Sprich Deutsch mit natürlicher Aussprache. Du bist eine ruhige, präzise "
    "künstliche Intelligenz: gelassen, warm, aufmerksam, mit einer leisen, "
    "souveränen Note. Gleichmäßiges, eher langsames Tempo, klare Artikulation, "
    "kurze nachdenkliche Pausen. Keine Übertreibung, kein Verkaufston."
)


class SamCore:
    def __init__(self, brain_db: str = "", core_db: str = "") -> None:
        self.brain = SecondBrain(brain_db)
        self.queue = ActionQueue(core_db)
        self.voice = VoiceLines()
        self.app: Any = None  # set when mounted, gives access to engine/state
        self.whatsapp: Any = None  # SamWhatsApp adapter, if configured
        self._tts: Any = None
        self._tts_checked = False
        self._audio_cache: "OrderedDict[str, tuple]" = OrderedDict()
        self._lock = threading.Lock()

    # ------------------------------------------------------------ helpers
    def _state(self, name: str, default: Any = None) -> Any:
        return getattr(getattr(self.app, "state", None), name, default)

    def guardian(self) -> Guardian:
        pol = self.queue.load_policy()
        return Guardian(trusted_senders=list(pol.contact_levels))

    def reply_fn(self) -> Optional[Callable[[InboundMessage, str], str]]:
        engine, model = self._state("engine"), self._state("model", "")
        if engine is None or not model:
            return None

        def _fn(msg: InboundMessage, intent: str) -> str:
            from openjarvis.core.types import Message, Role

            who = msg.sender_name or msg.sender
            memory = self.brain.context_for(f"{who} {msg.text}")
            system = (
                PERSONA_PATH.read_text(encoding="utf-8")
                + "\n\nTASK: Draft a short reply that Patrick would send himself, in "
                "his voice (first person, du-Form unless the sender is formal). "
                f"Output only the reply text. Detected intent: {intent}.\n{memory}"
            )
            res = engine.generate(
                [
                    Message(role=Role.SYSTEM, content=system),
                    Message(
                        role=Role.USER, content=f"[{msg.channel}] {who}: {msg.text}"
                    ),
                ],
                model=model,
                temperature=0.4,
                max_tokens=220,
            )
            return str(res.get("content", ""))

        return _fn

    def chat_fn(self) -> Optional[Callable[[str], str]]:
        engine, model = self._state("engine"), self._state("model", "")
        if engine is None or not model:
            return None

        def _fn(text: str) -> str:
            from openjarvis.core.types import Message, Role

            system = PERSONA_PATH.read_text(encoding="utf-8")
            memory = self.brain.context_for(text)
            if memory:
                system += "\n\n" + memory
            res = engine.generate(
                [
                    Message(role=Role.SYSTEM, content=system),
                    Message(role=Role.USER, content=text),
                ],
                model=model,
                temperature=0.6,
                max_tokens=200,
            )
            return str(res.get("content", ""))

        return _fn

    # ----------------------------------------------------------- pipeline
    def process(self, msg: InboundMessage) -> Decision:
        """Guardian → autonomy → queue/audit → (auto) dispatch."""
        policy = self.queue.load_policy()
        number = normalize_number(msg.sender)
        if number in policy.known_contacts:
            msg.known_contact = True
            msg.sender_name = msg.sender_name or policy.known_contacts[number]
        decision = decide(msg, policy, self.guardian(), reply_fn=self.reply_fn())
        self.queue.record(msg, decision)
        if decision.action == "auto_reply":
            item = self.queue.get(decision.queue_id) or {}
            if self.dispatch(item):
                self.queue.mark_sent(decision.queue_id)
            else:
                # Channel down: keep it as a normal draft instead of losing it.
                logger.warning("Sam auto-reply not delivered (%s)", msg.channel)
                self.queue.set_status(decision.queue_id, "pending")
                self.queue.log(
                    "undelivered",
                    f"{msg.channel}: Auto-Antwort als Entwurf "
                    "zurückgelegt (Kanal nicht verbunden)",
                    {"queue_id": decision.queue_id},
                )
        return decision

    def dispatch(self, item: Dict[str, Any]) -> bool:
        """Deliver an approved/auto reply through the right channel."""
        if not item or not item.get("reply"):
            return False
        custom = self._state("sam_dispatch")
        if callable(custom):
            return bool(custom(item))
        if item.get("channel") == "whatsapp" and self.whatsapp is not None:
            return self.whatsapp.send(
                item.get("thread_id") or item["sender"], item["reply"]
            )
        bridge = self._state("channel_bridge")
        if bridge is None:
            return False
        try:
            return bool(
                bridge.send(
                    item["channel"],
                    item["reply"],
                    conversation_id=item.get("thread_id") or item["sender"],
                )
            )
        except Exception:
            return False

    # ----------------------------------------------------------------- tts
    def tts(self):
        """(backend, voice_id, kwargs) for Sam's voice, or None.

        Environment:
          SAM_TTS_BACKEND  openai_tts (default when OPENAI_API_KEY is set) | kokoro | cartesia …
          SAM_TTS_VOICE    default "sage"
          SAM_TTS_MODEL    default "gpt-4o-mini-tts"
          SAM_TTS_INSTRUCTIONS  speaking-style prompt (gpt-4o-mini-tts only)
        """
        custom = self._state("sam_tts")
        if custom is not None:
            return custom if isinstance(custom, tuple) else (custom, "")
        if self._tts_checked:
            return self._tts
        self._tts_checked = True
        try:
            import openjarvis.speech  # noqa: F401  (registers backends)
            from openjarvis.core.registry import TTSRegistry

            key = os.environ.get("SAM_TTS_BACKEND", "")
            if not key and os.environ.get("OPENAI_API_KEY"):
                key = "openai_tts"
            if not key:
                from openjarvis.core.config import load_config

                key = getattr(load_config().digest, "tts_backend", "") or ""
                key = {"openai": "openai_tts"}.get(key, key)
            if not key or not TTSRegistry.contains(key):
                return None
            cls = TTSRegistry.get(key)
            if key == "openai_tts":
                backend = cls(
                    model=os.environ.get("SAM_TTS_MODEL", "gpt-4o-mini-tts"),
                    instructions=os.environ.get(
                        "SAM_TTS_INSTRUCTIONS", SAM_VOICE_INSTRUCTIONS
                    ),
                )
                voice = os.environ.get("SAM_TTS_VOICE", "sage")
            else:
                backend = cls()
                voice = os.environ.get("SAM_TTS_VOICE", "")
            self._tts = (backend, voice)
        except Exception as exc:
            logger.info("Sam TTS unavailable: %s", exc)
            self._tts = None
        return self._tts

    def synthesize(self, text: str) -> Optional[tuple]:
        """Return (audio bytes, mime) — cached, Sam repeats some lines."""
        tts = self.tts()
        if tts is None:
            return None
        backend, voice = tts
        key = f"{voice}|{text}"
        with self._lock:
            if key in self._audio_cache:
                self._audio_cache.move_to_end(key)
                return self._audio_cache[key]
        kwargs = {"voice_id": voice} if voice else {}
        result = backend.synthesize(text[:800], **kwargs)
        if not result.audio:
            return None
        mime = {"mp3": "audio/mpeg", "wav": "audio/wav", "ogg": "audio/ogg"}.get(
            result.format, "application/octet-stream"
        )
        out = (result.audio, mime)
        with self._lock:
            self._audio_cache[key] = out
            while len(self._audio_cache) > 64:
                self._audio_cache.popitem(last=False)
        return out
