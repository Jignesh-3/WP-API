import logging
from typing import Any
from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from config import get_settings
from instagram_service import send_private_reply, should_trigger_reply

logger = logging.getLogger("instagram_webhook")
router = APIRouter(prefix="/webhooks/instagram", tags=["Instagram Webhooks"])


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
async def handle_instagram_webhook(request: Request, background_tasks: BackgroundTasks):
    """Receives real-time Instagram comment events and triggers automated Private Reply DMs."""
    payload: dict[str, Any] = await request.json()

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
            if not comment_id or (ig_account_id and sender_id == ig_account_id):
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