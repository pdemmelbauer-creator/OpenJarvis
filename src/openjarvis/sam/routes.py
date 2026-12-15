"""FastAPI routes for Sam — mounted under ``/api/sam``."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from openjarvis.sam.autonomy import (
    ActionQueue,
    AutonomyLevel,
    InboundMessage,
    decide,
)
from openjarvis.sam.brain import NODE_KINDS, SecondBrain
from openjarvis.sam.commands import Commander
from openjarvis.sam.guardian import Guardian
from openjarvis.sam.voice import VoiceLines

PERSONA_PATH = Path(__file__).with_name("persona.md")


class CaptureBody(BaseModel):
    title: str
    body: str = ""
    kind: str = "note"
    tags: List[str] = Field(default_factory=list)
    importance: float = 0.5


class LinkBody(BaseModel):
    src: str
    dst: str
    relation: str = "related"


class ScanBody(BaseModel):
    text: str
    sender: str = ""
    known_contact: bool = False


class InboundBody(BaseModel):
    channel: str
    sender: str
    text: str
    sender_name: str = ""
    known_contact: bool = False
    thread_id: str = ""


class CommandBody(BaseModel):
    text: str
    focus_id: str = ""


class SpeakBody(BaseModel):
    text: str


class ResolveBody(BaseModel):
    approve: bool
    reply: Optional[str] = None


class PolicyBody(BaseModel):
    default_level: Optional[int] = None
    channel_levels: Optional[Dict[str, int]] = None
    contact_levels: Optional[Dict[str, int]] = None
    unknown_contact_cap: Optional[int] = None
    signature: Optional[str] = None


def _make_reply_fn(request: Request, brain: SecondBrain):
    """Use the running LLM engine (if any) to draft in Sam's voice."""
    engine = getattr(request.app.state, "engine", None)
    model = getattr(request.app.state, "model", "")
    if engine is None or not model:
        return None

    def _fn(msg: InboundMessage, intent: str) -> str:
        from openjarvis.core.types import Message, Role

        who = msg.sender_name or msg.sender
        memory = brain.context_for(f"{msg.sender_name} {msg.text}")
        system = (
            PERSONA_PATH.read_text(encoding="utf-8")
            + "\n\nTASK: Draft a short reply that Patrick would send himself, in his "
            "voice (first person, du-Form unless the sender is formal). Output only "
            f"the reply text. Detected intent: {intent}.\n{memory}"
        )
        res = engine.generate(
            [
                Message(role=Role.SYSTEM, content=system),
                Message(
                    role=Role.USER,
                    content=f"[{msg.channel}] {who}: {msg.text}",
                ),
            ],
            model=model,
            temperature=0.4,
            max_tokens=220,
        )
        return str(res.get("content", ""))

    return _fn


def _make_chat_fn(request: Request, brain: SecondBrain):
    """Free conversation with Sam, grounded in the second brain."""
    engine = getattr(request.app.state, "engine", None)
    model = getattr(request.app.state, "model", "")
    if engine is None or not model:
        return None

    def _fn(text: str) -> str:
        from openjarvis.core.types import Message, Role

        system = PERSONA_PATH.read_text(encoding="utf-8")
        memory = brain.context_for(text)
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


_TTS_CACHE: Dict[str, Any] = {}


def _get_tts(request: Request):
    """Server-side voice for Sam (Kokoro, Piper-compatible, OpenAI, Cartesia …).

    Configure in ``config.toml``::

        [sam]            # read via load_config() extras if present
        tts_backend = "kokoro"
        voice_id = "af_heart"

    Falls back to the digest TTS settings; returns ``None`` if nothing works,
    in which case the dashboard uses the browser voice.
    """
    custom = getattr(request.app.state, "sam_tts", None)
    if custom is not None:
        return custom
    if "backend" in _TTS_CACHE:
        return _TTS_CACHE["backend"]
    backend = None
    try:
        from openjarvis.core.config import load_config
        from openjarvis.core.registry import TTSRegistry

        cfg = load_config()
        key = getattr(getattr(cfg, "digest", None), "tts_backend", "") or "kokoro"
        voice = getattr(getattr(cfg, "digest", None), "voice_id", "") or ""
        if TTSRegistry.contains(key):
            backend = (TTSRegistry.get(key)(), voice)
    except Exception:
        backend = None
    _TTS_CACHE["backend"] = backend
    return backend


def _dispatch(request: Request, item: Dict[str, Any]) -> bool:
    """Send an approved reply through the existing channel bridge, if wired."""
    custom = getattr(request.app.state, "sam_dispatch", None)
    if callable(custom):
        return bool(custom(item))
    bridge = getattr(request.app.state, "channel_bridge", None)
    if bridge is None:
        return False
    try:
        return bool(
            bridge.send(
                item["channel"],
                item["reply"],
                conversation_id=item["thread_id"] or item["sender"],
            )
        )
    except Exception:
        return False


def create_sam_router(*, brain_db: str = "", core_db: str = "") -> APIRouter:
    router = APIRouter(prefix="/api/sam", tags=["sam"])
    brain = SecondBrain(brain_db)
    queue = ActionQueue(core_db)
    voice = VoiceLines()
    router.brain = brain  # type: ignore[attr-defined]  (handy for tests)
    router.queue = queue  # type: ignore[attr-defined]

    def guardian() -> Guardian:
        pol = queue.load_policy()
        return Guardian(trusted_senders=list(pol.contact_levels))

    # ------------------------------------------------------------- status
    @router.get("/status")
    async def status():
        q = queue.stats()
        recent = queue.list(limit=200)
        threats = [a for a in recent if a["status"] == "quarantined"]
        pending = q.get("pending", 0)
        day_ago = time.time() - 86400
        mood = "alert" if any(t["created_at"] > day_ago for t in threats) else "calm"
        if pending and mood == "calm":
            mood = "attentive"
        return {
            "name": "Sam",
            "mood": mood,
            "greeting": voice.greeting(),
            "brain": brain.stats(),
            "queue": q,
            "threats_blocked": len(threats),
            "policy": queue.load_policy().to_dict(),
            "levels": {lvl.name: int(lvl) for lvl in AutonomyLevel},
        }

    @router.get("/voice/{event}")
    async def voice_line(event: str, lang: str = "de"):
        return {"event": event, "text": voice.line(event, lang)}

    # -------------------------------------------------------------- voice
    @router.post("/command")
    async def command(body: CommandBody, request: Request):
        """Single entry point for everything Patrick says."""
        cmd = Commander(
            brain,
            queue,
            voice,
            chat_fn=_make_chat_fn(request, brain),
            dispatch_fn=lambda item: _dispatch(request, item),
        )
        return cmd.handle(body.text, body.focus_id).to_dict()

    @router.post("/speak")
    async def speak(body: SpeakBody, request: Request):
        """Synthesize Sam's voice server-side; 503 → client uses browser voice."""
        tts = _get_tts(request)
        if tts is None:
            raise HTTPException(503, "no TTS backend available")
        backend, voice_id = tts if isinstance(tts, tuple) else (tts, "")
        try:
            kwargs = {"voice_id": voice_id} if voice_id else {}
            result = backend.synthesize(body.text[:800], **kwargs)
        except Exception as exc:
            raise HTTPException(503, f"TTS failed: {exc}") from exc
        if not result.audio:
            raise HTTPException(503, "TTS returned no audio")
        mime = {"mp3": "audio/mpeg", "wav": "audio/wav", "ogg": "audio/ogg"}.get(
            result.format, "application/octet-stream"
        )
        return Response(content=result.audio, media_type=mime)

    @router.get("/events")
    async def events(since: float = 0.0):
        """New things Sam should announce on its own (polled by the dashboard)."""
        items = [a for a in queue.list(limit=50) if a["created_at"] > since]
        items.sort(key=lambda a: a["created_at"])
        return {"items": items, "now": time.time()}

    @router.get("/persona")
    async def persona():
        return {"prompt": PERSONA_PATH.read_text(encoding="utf-8")}

    # -------------------------------------------------------------- brain
    @router.post("/brain/capture")
    async def capture(body: CaptureBody):
        if body.kind not in NODE_KINDS:
            raise HTTPException(400, f"kind must be one of {NODE_KINDS}")
        try:
            node = brain.capture(
                body.title,
                body.body,
                kind=body.kind,
                tags=body.tags,
                importance=body.importance,
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        queue.log("memory", f"Captured '{node.title}'", {"node": node.id})
        return {"node": node.to_dict(), "comment": voice.line("memory_saved")}

    @router.get("/brain/search")
    async def search(q: str, limit: int = 10):
        return {"results": brain.search(q, limit=limit)}

    @router.get("/brain/recent")
    async def recent(limit: int = 20):
        return {"nodes": [n.to_dict() for n in brain.recent(limit)]}

    @router.get("/brain/graph")
    async def graph(limit: int = 200):
        return brain.graph(limit)

    @router.get("/brain/node/{node_id}")
    async def node(node_id: str):
        n = brain.get(node_id)
        if n is None:
            raise HTTPException(404, "node not found")
        return {"node": n.to_dict(), "neighbors": brain.neighbors(node_id)}

    @router.delete("/brain/node/{node_id}")
    async def delete_node(node_id: str):
        if not brain.delete(node_id):
            raise HTTPException(404, "node not found")
        return {"deleted": node_id}

    @router.post("/brain/link")
    async def link(body: LinkBody):
        try:
            brain.link(body.src, body.dst, body.relation)
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        return {"ok": True}

    # ----------------------------------------------------------- guardian
    @router.post("/guardian/scan")
    async def scan(body: ScanBody):
        report = guardian().assess(
            body.text, sender=body.sender, known_contact=body.known_contact
        )
        out = report.to_dict()
        if report.blocks_autonomy:
            out["comment"] = voice.line("threat_detected")
        return out

    # ---------------------------------------------------------- autonomy
    @router.post("/inbound")
    async def inbound(body: InboundBody, request: Request):
        """Entry point for every incoming message (WhatsApp, e-mail, …)."""
        msg = InboundMessage(**body.model_dump())
        decision = decide(
            msg,
            queue.load_policy(),
            guardian(),
            reply_fn=_make_reply_fn(request, brain),
        )
        queue.record(msg, decision)
        sent = False
        if decision.action == "auto_reply":
            sent = _dispatch(request, {**body.model_dump(), "reply": decision.reply})
        event = {
            "quarantine": "threat_detected",
            "draft": "draft_ready",
            "auto_reply": "auto_handled",
        }.get(decision.action, "idle")
        return {**decision.to_dict(), "dispatched": sent, "comment": voice.line(event)}

    @router.get("/queue")
    async def list_queue(status: Optional[str] = None, limit: int = 50):
        return {"items": queue.list(status, limit)}

    @router.post("/queue/{qid}/resolve")
    async def resolve(qid: str, body: ResolveBody, request: Request):
        try:
            item = queue.resolve(qid, body.approve, body.reply)
        except KeyError as exc:
            raise HTTPException(404, "unknown action") from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        dispatched = False
        if body.approve:
            dispatched = _dispatch(request, item)
            if dispatched:
                queue.mark_sent(qid)
                item = queue.get(qid) or item
        return {"item": item, "dispatched": dispatched}

    @router.get("/policy")
    async def get_policy():
        return queue.load_policy().to_dict()

    @router.put("/policy")
    async def put_policy(body: PolicyBody):
        pol = queue.load_policy()
        old = pol.default_level
        for key, value in body.model_dump(exclude_none=True).items():
            setattr(pol, key, value)
        for lvl in [
            pol.default_level,
            pol.unknown_contact_cap,
            *pol.channel_levels.values(),
            *pol.contact_levels.values(),
        ]:
            if not 0 <= int(lvl) <= 4:
                raise HTTPException(400, "autonomy levels must be between 0 and 4")
        queue.save_policy(pol)
        queue.log("policy", "Autonomy policy updated", pol.to_dict())
        event = (
            "autonomy_raised"
            if pol.default_level > old
            else "autonomy_lowered"
            if pol.default_level < old
            else "idle"
        )
        return {"policy": pol.to_dict(), "comment": voice.line(event)}

    @router.get("/audit")
    async def audit(limit: int = 50):
        return {"entries": queue.audit(limit)}

    return router
