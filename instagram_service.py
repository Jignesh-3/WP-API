import logging
import httpx
from config import get_settings

logger = logging.getLogger("instagram_dm")


def should_trigger_reply(comment_text: str) -> bool:
    """Fallback keyword check (used only if no DB rules match)."""
    settings = get_settings()
    raw_keywords = (settings.INSTAGRAM_TRIGGER_KEYWORDS or "").strip()
    if not raw_keywords:
        return True

    keywords = [kw.strip().lower() for kw in raw_keywords.split(",") if kw.strip()]
    normalized_text = comment_text.lower()
    return any(kw in normalized_text for kw in keywords)


async def send_private_reply(
    comment_id: str,
    username: str | None = None,
    reply_message: str | None = None,
    cta_url: str | None = None,
    button_title: str | None = None,
    second_cta_url: str | None = None,
    second_button_title: str | None = None,
) -> dict:
    settings = get_settings()
    token = (settings.INSTAGRAM_ACCESS_TOKEN or "").strip().strip('"').strip("'")
    if not token:
        logger.error("INSTAGRAM_ACCESS_TOKEN is missing in .env; skipping DM.")
        return {"status": "skipped", "reason": "missing_token"}

    final_url = (cta_url or getattr(settings, "INSTAGRAM_CTA_URL", "https://getyoucollab.com")).strip()
    final_button_title = (button_title or "Visit GetYouCollab").strip()[:20]

    buttons = [
        {
            "type": "web_url",
            "url": final_url,
            "title": final_button_title,
        }
    ]

    if second_cta_url and second_cta_url.strip():
        buttons.append(
            {
                "type": "web_url",
                "url": second_cta_url.strip(),
                "title": (second_button_title or "Learn More").strip()[:20],
            }
        )

    greeting = f"Hey @{username}! 👋" if username else "Hey! 👋"
    body_text = (
        f"{greeting} {reply_message}"
        if reply_message
        else f"{greeting} Thanks for commenting. Tap below to check out GetYouCollab:"
    )

    url = f"{settings.INSTAGRAM_GRAPH_HOST}/{settings.META_API_VERSION}/17841435378978993/messages"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    payload = {
        "recipient": {"comment_id": comment_id},
        "message": {
            "attachment": {
                "type": "template",
                "payload": {
                    "template_type": "button",
                    "text": body_text,
                    "buttons": buttons,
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