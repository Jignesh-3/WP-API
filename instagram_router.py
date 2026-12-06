import hashlib
import hmac
import json
import logging
from typing import Any
from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Query, Request, status
from fastapi.responses import PlainTextResponse
from config import get_settings
from instagram_service import send_private_reply, should_trigger_reply

logger = logging.getLogger("instagram_webhook")
router = APIRouter(prefix="/webhooks/instagram", tags=["Instagram Webhooks"])

OWN_IG_ACCOUNT_ID = "17841435378978993"


def _verify_meta_signature(raw_body: bytes, signature_header: str | None, app_secret: str) -> None:
    """Validate X-Hub-Signature-256 sent by Meta using your App Secret."""
    if not app_secret:
        return  # Skip check only if META_APP_SECRET is not configured yet

    if not signature_header or not signature_header.startswith("sha256="):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or malformed X-Hub-Signature-256 header",
        )

    expected_sig = "sha256=" + hmac.new(
        app_secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()

    if not hmac.compare_digest(expected_sig, signature_header):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Meta webhook signature",
        )


@router.get("", response_class=PlainTextResponse)
async def verify_instagram_webhook(
    hub_mode: str = Query(..., alias="hub.mode"),
    hub_verify_token: str = Query(..., alias="hub.verify_token"),
    hub_challenge: str = Query(..., alias="hub.challenge"),
):
    """One-time verification handshake required when saving the Webhook URL in Meta Dashboard."""
    settings = get_settings()
    if hub_mode == "subscribe" and hub_verify_token == settings.INSTAGRAM_VERIFY_TOKEN:
        logger.info("Instagram webhook verified successfully.")
        return PlainTextResponse(content=hub_challenge, status_code=200)

    logger.warning("Failed Instagram webhook verification attempt.")
    raise HTTPException(status_code=403, detail="Invalid verify token")


@router.post("")
async def handle_instagram_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    x_hub_signature_256: str | None = Header(default=None, alias="X-Hub-Signature-256"),
):
    """Receives real-time Instagram comment events and triggers automated Private Reply DMs."""
    settings = get_settings()
    raw_body = await request.body()
    app_secret = (getattr(settings, "META_APP_SECRET", "") or "").strip()
    _verify_meta_signature(raw_body, x_hub_signature_256, app_secret)

    if not raw_body:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Empty request body",
        )

    try:
        payload: dict[str, Any] = json.loads(raw_body.decode("utf-8"))
    except json.JSONDecodeError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid JSON payload",
        )

    if payload.get("object") != "instagram":
        return {"status": "ignored", "reason": "not_instagram_object"}

    queued = 0
    for entry in payload.get("entry", []):
        ig_account_id = str(entry.get("id", ""))
        for change in entry.get("changes", []):
            if change.get("field") != "comments":
                continue

            value = change.get("value", {})
            comment_id = value.get("id")
            comment_text = value.get("text", "")
            sender = value.get("from", {})
            sender_id = str(sender.get("id", ""))
            sender_username = sender.get("username")

            # Prevent infinite loop: ignore comments posted by your own GYC Instagram account
            if not comment_id or sender_id in {ig_account_id, OWN_IG_ACCOUNT_ID}:
                continue

            if not should_trigger_reply(comment_text):
                logger.info(
                    "Skipped comment_id=%s (text=%r did not match trigger keywords)",
                    comment_id,
                    comment_text,
                )
                continue

            background_tasks.add_task(send_private_reply, comment_id, sender_username)
            queued += 1

    return {"status": "ok", "queued_replies": queued}