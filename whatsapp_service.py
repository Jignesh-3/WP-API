import asyncio
import logging
import re
from typing import Any
import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from config import Settings
from models import CampaignNotificationLog
from schemas import CampaignLaunchRequest, CreatorRecipient

logger = logging.getLogger("whatsapp_notifier")


def sanitize_indian_phone(raw_phone: str | None) -> str | None:
    """
    Strips '+', spaces, dashes, and parentheses.
    - 10 digits -> prepends '91' (e.g., '9876543210' -> '919876543210')
    - 11 digits starting with '0' -> replaces leading '0' with '91'
    - 12 digits starting with '91' -> valid as-is
    - Anything else -> returns None (malformed)
    """
    if not raw_phone:
        return None

    cleaned = re.sub(r"[\s\-\+\(\)]", "", raw_phone.strip())

    if not cleaned.isdigit():
        return None

    if len(cleaned) == 10 and cleaned[0] in {"6", "7", "8", "9"}:
        return f"91{cleaned}"

    if len(cleaned) == 11 and cleaned.startswith("0") and cleaned[1] in {"6", "7", "8", "9"}:
        return f"91{cleaned[1:]}"

    if len(cleaned) == 12 and cleaned.startswith("91") and cleaned[2] in {"6", "7", "8", "9"}:
        return cleaned

    return None


def build_template_payload(
    recipient_phone: str,
    creator_name: str,
    campaign: CampaignLaunchRequest,
    template_name: str,
    language_code: str,
) -> dict[str, Any]:
    """
    Constructs the Meta Graph API v21.0 template message payload.
    Omits components automatically when testing with Meta's built-in hello_world template.
    """
    if template_name == "hello_world":
        return {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": recipient_phone,
            "type": "template",
            "template": {
                "name": "hello_world",
                "language": {"code": "en_US"},
            },
        }

    safe_name = creator_name.strip() or "Creator"

    return {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": recipient_phone,
        "type": "template",
        "template": {
            "name": template_name,
            "language": {"code": language_code},
            "components": [
                {
                    "type": "body",
                    "parameters": [
                        {"type": "text", "text": safe_name},
                        {"type": "text", "text": campaign.campaign_title},
                        {"type": "text", "text": campaign.budget},
                        {"type": "text", "text": campaign.deadline},
                    ],
                },
                {
                    "type": "button",
                    "sub_type": "url",
                    "index": "0",
                    "parameters": [
                        {"type": "text", "text": campaign.campaign_slug.lstrip("/")}
                    ],
                },
            ],
        },
    }


async def _send_single_with_retry(
    client: httpx.AsyncClient,
    semaphore: asyncio.Semaphore,
    recipient: CreatorRecipient,
    campaign: CampaignLaunchRequest,
    settings: Settings,
) -> CampaignNotificationLog:
    sanitized_phone = sanitize_indian_phone(recipient.raw_phone)

    if not sanitized_phone:
        logger.warning(
            "Skipping creator_id=%s due to malformed phone=%r",
            recipient.creator_id,
            recipient.raw_phone,
        )
        return CampaignNotificationLog(
            campaign_id=campaign.campaign_id,
            creator_id=recipient.creator_id,
            phone_number=(recipient.raw_phone or "")[:20],
            wamid=None,
            status="FAILED",
            error_message=f"Malformed phone number: {recipient.raw_phone}",
        )

    payload = build_template_payload(
        recipient_phone=sanitized_phone,
        creator_name=recipient.name,
        campaign=campaign,
        template_name=settings.WHATSAPP_TEMPLATE_NAME,
        language_code=settings.WHATSAPP_TEMPLATE_LANG,
    )

    headers = {
        "Authorization": f"Bearer {settings.META_ACCESS_TOKEN}",
        "Content-Type": "application/json",
    }

    last_error = "Unknown error"

    async with semaphore:
        for attempt in range(settings.MAX_RETRIES + 1):
            try:
                response = await client.post(
                    settings.meta_messages_url,
                    json=payload,
                    headers=headers,
                )

                if response.status_code in (200, 201):
                    data = response.json()
                    messages = data.get("messages", [])
                    wamid = messages[0].get("id") if messages else None
                    return CampaignNotificationLog(
                        campaign_id=campaign.campaign_id,
                        creator_id=recipient.creator_id,
                        phone_number=sanitized_phone,
                        wamid=wamid,
                        status="SENT",
                        error_message=None,
                    )

                # Retry on 429 (Rate Limit) or 5xx (Meta Upstream Server Error)
                if response.status_code == 429 or response.status_code >= 500:
                    last_error = f"HTTP {response.status_code}: {response.text[:500]}"
                    if attempt < settings.MAX_RETRIES:
                        backoff = 2**attempt  # 1s, 2s
                        await asyncio.sleep(backoff)
                        continue

                # Non-retryable 4xx error (e.g., invalid template, unsubscribed user)
                last_error = f"HTTP {response.status_code}: {response.text[:500]}"
                break

            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                last_error = f"{type(exc).__name__}: {str(exc)}"
                if attempt < settings.MAX_RETRIES:
                    backoff = 2**attempt
                    await asyncio.sleep(backoff)
                    continue
                break

    logger.error(
        "Failed WhatsApp delivery for creator_id=%s phone=%s: %s",
        recipient.creator_id,
        sanitized_phone,
        last_error,
    )
    return CampaignNotificationLog(
        campaign_id=campaign.campaign_id,
        creator_id=recipient.creator_id,
        phone_number=sanitized_phone,
        wamid=None,
        status="FAILED",
        error_message=last_error,
    )


async def dispatch_campaign_notifications(
    campaign: CampaignLaunchRequest,
    recipients: list[CreatorRecipient],
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    """
    Background worker entrypoint:
    1. Throttles outbound HTTP calls via asyncio.Semaphore.
    2. Reuses a single pooled httpx.AsyncClient across all creators.
    3. Bulk-inserts delivery results into campaign_notification_logs using a fresh DB session.
    """
    if not recipients:
        logger.info("No eligible creators found for campaign_id=%s", campaign.campaign_id)
        return

    semaphore = asyncio.Semaphore(settings.MAX_CONCURRENT_REQUESTS)
    limits = httpx.Limits(
        max_connections=settings.MAX_CONCURRENT_REQUESTS + 5,
        max_keepalive_connections=settings.MAX_CONCURRENT_REQUESTS,
    )

    async with httpx.AsyncClient(
        timeout=settings.HTTP_TIMEOUT_SECONDS,
        limits=limits,
    ) as client:
        tasks = [
            _send_single_with_retry(
                client=client,
                semaphore=semaphore,
                recipient=recipient,
                campaign=campaign,
                settings=settings,
            )
            for recipient in recipients
        ]
        log_entries: list[CampaignNotificationLog] = await asyncio.gather(*tasks)

    # Persist all audit logs using a dedicated background session
    async with session_factory() as db:
        try:
            db.add_all(log_entries)
            await db.commit()
            sent_count = sum(1 for entry in log_entries if entry.status == "SENT")
            failed_count = len(log_entries) - sent_count
            logger.info(
                "Campaign %s notification batch complete: SENT=%d, FAILED=%d",
                campaign.campaign_id,
                sent_count,
                failed_count,
            )
        except Exception:
            await db.rollback()
            logger.exception(
                "Failed to persist campaign_notification_logs for campaign_id=%s",
                campaign.campaign_id,
            )
