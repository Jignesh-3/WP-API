import logging
import httpx
from config import get_settings

logger = logging.getLogger("instagram_dm")


def should_trigger_reply(comment_text: str) -> bool:
    """Check if the comment matches configured keywords (or reply to all if empty)."""
    settings = get_settings()
    raw_keywords = settings.INSTAGRAM_TRIGGER_KEYWORDS.strip()
    if not raw_keywords:
        return True

    keywords = [kw.strip().lower() for kw in raw_keywords.split(",") if kw.strip()]
    normalized_text = comment_text.lower()
    return any(kw in normalized_text for kw in keywords)


async def send_private_reply(comment_id: str, username: str | None = None) -> dict:
    """Send an automated Instagram DM to a user via their comment_id (Private Replies API)."""
    settings = get_settings()
    if not settings.INSTAGRAM_ACCESS_TOKEN:
        logger.error("INSTAGRAM_ACCESS_TOKEN is missing in .env; skipping DM.")
        return {"status": "skipped", "reason": "missing_token"}

    url = f"{settings.INSTAGRAM_GRAPH_HOST}/{settings.META_API_VERSION}/17841435378978993/messages"
    headers = {
        "Authorization": f"Bearer {settings.INSTAGRAM_ACCESS_TOKEN}",
        "Content-Type": "application/json",
    }
    payload = {
    "recipient": {"comment_id": comment_id},
    "message": {
        "attachment": {
            "type": "template",
            "payload": {
                "template_type": "button",
                "text": "Hey! 👋 Thanks for commenting. Tap below to check out GetYouCollab and apply to brand campaigns:",
                "buttons": [
                    {
                        "type": "web_url",
                        "url": "https://gyc-crm.onrender.com",
                        "title": "Visit GetYouCollab",
                    }
                ],
            },
        }
    },
}

    async with httpx.AsyncClient(timeout=15.0) as client:
        response = await client.post(url, headers=headers, json=payload)

    if response.status_code == 200:
        data = response.json()
        logger.info(
            "Sent Instagram Private Reply for comment_id=%s user=%s message_id=%s",
            comment_id,
            username or "unknown",
            data.get("message_id"),
        )
        return {"status": "sent", "data": data}

    logger.error(
        "Failed Instagram Private Reply for comment_id=%s: HTTP %s: %s",
        comment_id,
        response.status_code,
        response.text,
    )
    return {
        "status": "failed",
        "http_status": response.status_code,
        "error": response.text,
    }