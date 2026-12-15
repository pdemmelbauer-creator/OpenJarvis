"""Public WhatsApp Cloud API webhook for Sam.

Mounted outside ``/api`` so Meta can reach it without the OpenJarvis API key;
authenticity comes from the verify token (GET) and the HMAC signature (POST).
"""

from __future__ import annotations

import hmac
import json
import threading
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse

from openjarvis.sam.whatsapp import verify_signature


def create_webhook_router(core: Any) -> APIRouter:
    router = APIRouter(prefix="/webhooks/sam", tags=["sam-webhooks"])

    @router.get("/whatsapp")
    async def verify(request: Request):
        p = request.query_params
        wa = core.whatsapp
        if (
            wa is not None
            and wa.verify_token
            and p.get("hub.mode") == "subscribe"
            and hmac.compare_digest(p.get("hub.verify_token", ""), wa.verify_token)
        ):
            return PlainTextResponse(p.get("hub.challenge", ""))
        raise HTTPException(403, "verification failed")

    @router.post("/whatsapp")
    async def incoming(request: Request):
        wa = core.whatsapp
        if wa is None or wa.mode != "cloud":
            raise HTTPException(404, "WhatsApp cloud mode not enabled")
        body = await request.body()
        signature = request.headers.get("X-Hub-Signature-256", "")
        if not verify_signature(wa.app_secret, body, signature):
            raise HTTPException(401, "bad signature")
        try:
            payload = json.loads(body or b"{}")
        except ValueError as exc:
            raise HTTPException(400, "invalid JSON") from exc
        # Answer Meta fast; Sam thinks in the background.
        threading.Thread(
            target=wa.handle_cloud_payload, args=(payload,), daemon=True
        ).start()
        return {"ok": True}

    return router
