"""WhatsApp for Sam — two ways in, one pipeline.

``SAM_WHATSAPP_MODE=linked``  (Patrick's *own* number)
    Sam joins as a linked device (like WhatsApp Web) through the bundled
    Baileys bridge. Sees and answers the chats Patrick actually has.
    Unofficial: WhatsApp may restrict accounts that automate. Sam therefore
    never mass-messages, only replies inside existing chats, and starts in
    draft mode.

``SAM_WHATSAPP_MODE=cloud``  (separate business number)
    Official WhatsApp Cloud API. Robust and ToS-compliant, but people must
    write to *that* number. Needs a public HTTPS webhook:
    ``/webhooks/sam/whatsapp``.

Both feed :meth:`SamCore.process`, so the Guardian and the autonomy rules
apply to every message, whichever mode is used.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import threading
import time
from typing import Any, Dict, List, Optional

from openjarvis.sam.autonomy import InboundMessage, normalize_number

logger = logging.getLogger(__name__)

_MEDIA_PLACEHOLDER = {
    "image": "[Bild]",
    "video": "[Video]",
    "audio": "[Sprachnachricht]",
    "voice": "[Sprachnachricht]",
    "document": "[Dokument]",
    "sticker": "[Sticker]",
    "location": "[Standort]",
    "contacts": "[Kontakt]",
}


def parse_cloud_webhook(payload: Dict[str, Any]) -> List[InboundMessage]:
    """Extract inbound messages from a WhatsApp Cloud API webhook body."""
    out: List[InboundMessage] = []
    for entry in payload.get("entry", []) or []:
        for change in entry.get("changes", []) or []:
            value = change.get("value", {}) or {}
            names = {
                c.get("wa_id", ""): (c.get("profile", {}) or {}).get("name", "")
                for c in value.get("contacts", []) or []
            }
            for m in value.get("messages", []) or []:
                mtype = m.get("type", "")
                if mtype == "text":
                    text = (m.get("text") or {}).get("body", "")
                elif mtype == "button":
                    text = (m.get("button") or {}).get("text", "")
                elif mtype == "interactive":
                    inter = m.get("interactive") or {}
                    reply = inter.get("button_reply") or inter.get("list_reply") or {}
                    text = reply.get("title", "")
                else:
                    text = _MEDIA_PLACEHOLDER.get(mtype, f"[{mtype}]")
                    caption = (
                        (m.get(mtype) or {}).get("caption")
                        if isinstance(m.get(mtype), dict)
                        else ""
                    )
                    if caption:
                        text = f"{text} {caption}"
                sender = m.get("from", "")
                out.append(
                    InboundMessage(
                        channel="whatsapp",
                        sender=sender,
                        text=text,
                        sender_name=names.get(sender, ""),
                        thread_id=sender,
                        message_id=m.get("id", ""),
                    )
                )
    return out


def verify_signature(app_secret: str, body: bytes, header: str) -> bool:
    if not app_secret:
        return True
    expected = (
        "sha256=" + hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    )
    return hmac.compare_digest(expected, header or "")


class SamWhatsApp:
    """Adapter owned by :class:`SamCore`."""

    def __init__(self, core: Any, mode: str) -> None:
        self.core = core
        self.mode = mode
        self.token = os.environ.get("WHATSAPP_ACCESS_TOKEN", "")
        self.phone_number_id = os.environ.get("WHATSAPP_PHONE_NUMBER_ID", "")
        self.verify_token = os.environ.get("WHATSAPP_VERIFY_TOKEN", "")
        self.app_secret = os.environ.get("WHATSAPP_APP_SECRET", "")
        self._linked: Any = None
        self._recent_own: Dict[tuple, float] = {}  # (jid, text) Sam just sent
        self._lock = threading.Lock()

    # -------------------------------------------------------------- status
    def status(self) -> Dict[str, Any]:
        if self.mode == "cloud":
            ok = bool(self.token and self.phone_number_id)
            return {
                "mode": "cloud",
                "connected": ok,
                "detail": ""
                if ok
                else "WHATSAPP_ACCESS_TOKEN / _PHONE_NUMBER_ID fehlen",
            }
        ch = self._linked
        state = (
            getattr(getattr(ch, "_status", None), "value", "disconnected")
            if ch
            else "off"
        )
        return {
            "mode": "linked",
            "connected": state == "connected",
            "state": state,
            "qr": getattr(ch, "_last_qr", "") if ch and state != "connected" else "",
        }

    # ------------------------------------------------------------- inbound
    def handle(self, msg: InboundMessage) -> None:
        if not msg.text.strip():
            return
        if self.core.queue.seen(msg.message_id):
            return
        try:
            self.core.process(msg)
        except Exception:
            logger.exception("Sam failed to process WhatsApp message")

    def handle_cloud_payload(self, payload: Dict[str, Any]) -> int:
        msgs = parse_cloud_webhook(payload)
        for m in msgs:
            self.handle(m)
        return len(msgs)

    def handle_own_message(self, jid: str, text: str) -> None:
        """Patrick typed in a chat himself → his pending drafts there are obsolete."""
        with self._lock:
            sent_at = self._recent_own.pop((jid, text.strip()), 0)
        if time.time() - sent_at < 120:
            return  # that was Sam's own send echoing back
        self.core.queue.supersede(jid)

    # ------------------------------------------------------------- outbound
    def send(self, to: str, text: str) -> bool:
        if self.mode == "cloud":
            return self._send_cloud(to, text)
        if self._linked is None:
            return False
        jid = to if "@" in to else f"{normalize_number(to)}@s.whatsapp.net"
        with self._lock:
            now = time.time()
            self._recent_own = {
                k: v for k, v in self._recent_own.items() if now - v < 120
            }
            self._recent_own[(jid, text.strip())] = now
        return bool(self._linked.send(jid, text))

    def _send_cloud(self, to: str, text: str) -> bool:
        if not (self.token and self.phone_number_id):
            return False
        try:
            import httpx

            resp = httpx.post(
                f"https://graph.facebook.com/v21.0/{self.phone_number_id}/messages",
                headers={"Authorization": f"Bearer {self.token}"},
                json={
                    "messaging_product": "whatsapp",
                    "to": normalize_number(to),
                    "type": "text",
                    "text": {"body": text},
                },
                timeout=15.0,
            )
            if resp.status_code >= 300:
                logger.warning(
                    "WhatsApp Cloud send failed: %s %s",
                    resp.status_code,
                    resp.text[:200],
                )
            return resp.status_code < 300
        except Exception:
            logger.warning("WhatsApp Cloud send failed", exc_info=True)
            return False

    # ----------------------------------------------------------- lifecycle
    def start(self) -> None:
        if self.mode != "linked":
            return
        from openjarvis.channels.whatsapp_baileys import WhatsAppBaileysChannel

        adapter = self

        class _SamLinkedChannel(WhatsAppBaileysChannel):
            def _handle_bridge_event(self, event: Dict[str, Any]) -> None:
                etype = event.get("type", "")
                if etype == "message":
                    jid = event.get("jid", "")
                    adapter.handle(
                        InboundMessage(
                            channel="whatsapp",
                            sender=event.get("sender") or jid,
                            text=event.get("text", ""),
                            sender_name=event.get("push_name", ""),
                            thread_id=jid,
                            message_id=event.get("message_id", ""),
                            is_group=bool(event.get("is_group"))
                            or jid.endswith("@g.us"),
                        )
                    )
                    return
                if etype == "own_message":
                    adapter.handle_own_message(
                        event.get("jid", ""), event.get("text", "")
                    )
                    return
                super()._handle_bridge_event(event)

        auth_dir = os.environ.get("SAM_WHATSAPP_AUTH_DIR", "")
        self._linked = _SamLinkedChannel(auth_dir=auth_dir, assistant_name="Sam")
        threading.Thread(target=self._linked.connect, daemon=True).start()

    def stop(self) -> None:
        if self._linked is not None:
            self._linked.disconnect()


def start_whatsapp(core: Any) -> Optional[SamWhatsApp]:
    mode = os.environ.get("SAM_WHATSAPP_MODE", "").strip().lower()
    if mode in ("", "off", "none"):
        return None
    if mode not in ("linked", "cloud"):
        logger.warning("Unknown SAM_WHATSAPP_MODE=%r (use 'linked' or 'cloud')", mode)
        return None
    wa = SamWhatsApp(core, mode)
    core.whatsapp = wa
    wa.start()
    logger.info("Sam WhatsApp active (%s)", mode)
    return wa
