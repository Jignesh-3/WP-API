import asyncio
import time
from unittest.mock import MagicMock
import httpx
import pytest
import respx
from config import Settings
from schemas import CampaignLaunchRequest, CreatorRecipient
from whatsapp_service import (
    build_template_payload,
    dispatch_campaign_notifications,
    sanitize_indian_phone,
)


@pytest.fixture
def test_settings() -> Settings:
    return Settings(
        DATABASE_URL="mysql+aiomysql://user:pass@localhost:3306/test_db",
        META_API_VERSION="v21.0",
        META_PHONE_NUMBER_ID="999888777666",
        META_ACCESS_TOKEN="test_token_123",
        WHATSAPP_TEMPLATE_NAME="new_campaign_alert",
        WHATSAPP_TEMPLATE_LANG="en",
        MAX_CONCURRENT_REQUESTS=3,
        HTTP_TIMEOUT_SECONDS=5.0,
        MAX_RETRIES=2,
    )


@pytest.fixture
def sample_campaign() -> CampaignLaunchRequest:
    return CampaignLaunchRequest(
        campaign_id=42,
        campaign_title="Monsoon Fashion Drop",
        budget="₹25,000",
        deadline="15 Dec 2026",
        campaign_slug="monsoon-fashion-drop",
    )


def test_phone_sanitization():
    assert sanitize_indian_phone("9876543210") == "919876543210"
    assert sanitize_indian_phone("+91 98765-43210") == "919876543210"
    assert sanitize_indian_phone("09876543210") == "919876543210"
    assert sanitize_indian_phone("919876543210") == "919876543210"
    # Invalid / malformed cases
    assert sanitize_indian_phone("12345") is None
    assert sanitize_indian_phone("1234567890") is None  # Invalid Indian starting digit
    assert sanitize_indian_phone("abcdefghij") is None
    assert sanitize_indian_phone("") is None
    assert sanitize_indian_phone(None) is None


def test_payload_structure(sample_campaign: CampaignLaunchRequest):
    payload = build_template_payload(
        recipient_phone="919876543210",
        creator_name="Aarav",
        campaign=sample_campaign,
        template_name="new_campaign_alert",
        language_code="en",
    )

    assert payload["to"] == "919876543210"
    assert payload["template"]["name"] == "new_campaign_alert"

    body_params = payload["template"]["components"][0]["parameters"]
    assert [p["text"] for p in body_params] == [
        "Aarav",
        "Monsoon Fashion Drop",
        "₹25,000",
        "15 Dec 2026",
    ]

    button_comp = payload["template"]["components"][1]
    assert button_comp["sub_type"] == "url"
    assert button_comp["index"] == "0"
    assert button_comp["parameters"][0]["text"] == "monsoon-fashion-drop"


@pytest.mark.asyncio
@respx.mock
async def test_dispatch_concurrency_retries_and_logging(
    test_settings: Settings,
    sample_campaign: CampaignLaunchRequest,
):
    recipients = [
        CreatorRecipient(creator_id=1, name="Creator One", raw_phone="9876543210"),
        CreatorRecipient(creator_id=2, name="Creator Two", raw_phone="+91-98765-43211"),
        CreatorRecipient(creator_id=3, name="Bad Phone", raw_phone="123"),
        CreatorRecipient(creator_id=4, name="Creator Four", raw_phone="9876543212"),
    ]

    active_requests = 0
    max_observed_concurrency = 0
    call_counts: dict[str, int] = {}

    async def meta_handler(request: httpx.Request) -> httpx.Response:
        nonlocal active_requests, max_observed_concurrency
        active_requests += 1
        max_observed_concurrency = max(max_observed_concurrency, active_requests)

        try:
            await asyncio.sleep(0.05)  # Simulate network latency
            body = request.read().decode("utf-8")

            # Simulate transient 429 on first attempt for Creator Two
            if "919876543211" in body:
                call_counts["919876543211"] = call_counts.get("919876543211", 0) + 1
                if call_counts["919876543211"] == 1:
                    return httpx.Response(429, json={"error": {"message": "Rate limit"}})

            return httpx.Response(
                200,
                json={"messages": [{"id": "wamid.HBgMOTE5ODc2NTQzMjEwFQIAERgS"}]},
            )
        finally:
            active_requests -= 1

    respx.post(test_settings.meta_messages_url).mock(side_effect=meta_handler)

    # Mock async DB session factory to capture persisted log rows
    saved_logs = []

    class DummySession:
        def add_all(self, items):
            saved_logs.extend(items)

        async def commit(self):
            pass

        async def rollback(self):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            pass

    dummy_factory = MagicMock(return_value=DummySession())

    await dispatch_campaign_notifications(
        campaign=sample_campaign,
        recipients=recipients,
        session_factory=dummy_factory,
        settings=test_settings,
    )

    # Verify concurrency never exceeded semaphore cap (3)
    assert max_observed_concurrency <= test_settings.MAX_CONCURRENT_REQUESTS

    # Verify retry occurred for Creator Two
    assert call_counts["919876543211"] == 2

    # Verify 4 log records created (3 SENT, 1 FAILED for malformed phone)
    assert len(saved_logs) == 4
    by_creator = {log.creator_id: log for log in saved_logs}

    assert by_creator[1].status == "SENT"
    assert by_creator[1].wamid == "wamid.HBgMOTE5ODc2NTQzMjEwFQIAERgS"
    assert by_creator[2].status == "SENT"
    assert by_creator[3].status == "FAILED"
    assert "Malformed phone" in (by_creator[3].error_message or "")
    assert by_creator[4].status == "SENT"