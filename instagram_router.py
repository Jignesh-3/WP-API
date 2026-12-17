import hashlib
import hmac
import json
import logging
import os
from typing import Any, Optional

import httpx
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    Header,
    HTTPException,
    Query,
    Request,
    status,
)
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config import get_settings
from database import get_db
from dm_matcher import find_matching_rule
from instagram_service import send_private_reply, should_trigger_reply
from models import AutoDMRule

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


def _verify_admin_key(x_admin_key: str | None) -> None:
    expected = (os.getenv("ADMIN_API_KEY") or "").strip()
    if not expected or x_admin_key != expected:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-Admin-Key header",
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
    db: AsyncSession = Depends(get_db),
):
    """Receives real-time Instagram comment events and triggers per-Reel automated Private Reply DMs."""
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
            media_id = str(value.get("media", {}).get("id", "")) or None
            sender = value.get("from", {})
            sender_id = str(sender.get("id", ""))
            sender_username = sender.get("username")

            # Prevent infinite loop: ignore comments posted by your own GYC Instagram account
            if not comment_id or sender_id in {ig_account_id, OWN_IG_ACCOUNT_ID}:
                continue

            # 1. Check DB rules (exact Reel media_id + keyword first, then global keyword)
            rule = await find_matching_rule(db, media_id=media_id or "", comment_text=comment_text)
            if rule:
                logger.info(
                    "Matched rule_id=%s for media_id=%s comment_id=%s",
                    rule.id,
                    media_id,
                    comment_id,
                )
                background_tasks.add_task(
                send_private_reply,
                comment_id=comment_id,
                username=sender_username,
                reply_message=rule.reply_message,
                cta_url=rule.cta_url,
                button_title=getattr(rule, "button_title", None),
                second_cta_url=getattr(rule, "second_cta_url", None),
                second_button_title=getattr(rule, "second_button_title", None),
                )
                queued += 1
                continue

            # 2. Optional fallback to old .env keyword behavior (delete this block once all rules are in DB)
            if not should_trigger_reply(comment_text):
                logger.info(
                    "Skipped comment_id=%s media_id=%s (text=%r did not match any rule or fallback keyword)",
                    comment_id,
                    media_id,
                    comment_text,
                )
                continue

            background_tasks.add_task(send_private_reply, comment_id, sender_username)
            queued += 1

    return {"status": "ok", "queued_replies": queued}


# --- Admin Endpoints for Managing Per-Reel Rules ---

class RuleCreate(BaseModel):
    media_id: Optional[str] = None  # Leave null for a global keyword rule
    keyword: str
    reply_message: str
    cta_url: Optional[str] = None
    button_title: Optional[str] = None  # Max 20 chars for Meta button template
    second_cta_url: Optional[str] = None
    second_button_title: Optional[str] = None  # Max 20 chars


@router.post("/rules")
async def create_rule(
    payload: RuleCreate,
    db: AsyncSession = Depends(get_db),
    x_admin_key: str | None = Header(default=None, alias="X-Admin-Key"),
):
    """Create a new per-Reel or global keyword auto-DM rule."""
    _verify_admin_key(x_admin_key)

    rule = AutoDMRule(
        media_id=payload.media_id.strip() if payload.media_id else None,
        keyword=payload.keyword.lower().strip(),
        reply_message=payload.reply_message.strip(),
        cta_url=payload.cta_url.strip() if payload.cta_url else None,
        button_title=payload.button_title.strip()[:20] if payload.button_title else None,
        second_cta_url=payload.second_cta_url.strip() if payload.second_cta_url else None,
        second_button_title=payload.second_button_title.strip()[:20] if payload.second_button_title else None,
    )
    db.add(rule)
    await db.commit()
    await db.refresh(rule)
    return {"status": "created", "rule_id": rule.id}


@router.get("/rules")
async def list_rules(
    db: AsyncSession = Depends(get_db),
    x_admin_key: str | None = Header(default=None, alias="X-Admin-Key"),
):
    """List all configured auto-DM rules."""
    _verify_admin_key(x_admin_key)
    result = await db.execute(select(AutoDMRule).order_by(AutoDMRule.id.desc()))
    rules = result.scalars().all()
    return [
        {
            "id": r.id,
            "media_id": r.media_id,
            "keyword": r.keyword,
            "reply_message": r.reply_message,
            "cta_url": r.cta_url,
            "button_title": getattr(r, "button_title", None),
            "is_active": r.is_active,
            "second_cta_url": getattr(r, "second_cta_url", None),
            "second_button_title": getattr(r, "second_button_title", None),
        }
        for r in rules
    ]


@router.get("/rules/media")
async def list_recent_media(
    x_admin_key: str | None = Header(default=None, alias="X-Admin-Key"),
):
    """Fetch your recent Instagram Reels/Posts and their exact media_ids from Meta."""
    _verify_admin_key(x_admin_key)

    settings = get_settings()
    token = (settings.INSTAGRAM_ACCESS_TOKEN or "").strip().strip('"').strip("'")
    url = f"{settings.INSTAGRAM_GRAPH_HOST}/{settings.META_API_VERSION}/{OWN_IG_ACCOUNT_ID}/media"
    params = {
        "fields": "id,caption,media_type,permalink,timestamp",
        "limit": 15,
        "access_token": token,
    }

    async with httpx.AsyncClient(timeout=15.0) as client:
        response = await client.get(url, params=params)

    if response.status_code != 200:
        raise HTTPException(status_code=response.status_code, detail=response.text)

    return response.json()

class RuleUpdate(BaseModel):
    keyword: Optional[str] = None
    reply_message: Optional[str] = None
    cta_url: Optional[str] = None
    button_title: Optional[str] = None
    is_active: Optional[bool] = None


@router.patch("/rules/{rule_id}")
async def update_rule(
    rule_id: int,
    payload: RuleUpdate,
    db: Session = Depends(get_db),
    x_admin_key: str | None = Header(default=None, alias="X-Admin-Key"),
):
    """Edit the message, link, keyword, or active status of an existing Reel rule."""
    _verify_admin_key(x_admin_key)

    rule = db.query(AutoDMRule).filter(AutoDMRule.id == rule_id).first()
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")

    if payload.keyword is not None:
        rule.keyword = payload.keyword.lower().strip()
    if payload.reply_message is not None:
        rule.reply_message = payload.reply_message.strip()
    if payload.cta_url is not None:
        rule.cta_url = payload.cta_url.strip()
    if payload.button_title is not None:
        rule.button_title = payload.button_title.strip()[:20]
    if payload.is_active is not None:
        rule.is_active = payload.is_active

    db.commit()
    db.refresh(rule)
    return {"status": "updated", "rule_id": rule.id}