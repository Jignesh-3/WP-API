from contextlib import asynccontextmanager
import logging
import os
import secrets
from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from config import Settings, get_settings
from database import AsyncSessionLocal, Base, engine, get_db
from instagram_router import router as instagram_router

from models import CampaignNotificationLog, Creator
from schemas import (
    CampaignLaunchRequest,
    CampaignLaunchResponse,
    CreatorRecipient,
)
from whatsapp_service import dispatch_campaign_notifications

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)

IS_PROD = os.getenv("ENV", "development").lower() == "production"


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Creates `campaign_notification_logs` if it doesn't exist yet
    # Does not alter your existing `creators` table
    async with engine.begin() as conn:
        await conn.run_sync(
            lambda sync_conn: Base.metadata.create_all(
                sync_conn, tables=[CampaignNotificationLog.__table__]
            )
        )
    yield
    await engine.dispose()


app = FastAPI(
    title="Creator Campaign WhatsApp Notifier",
    version="1.0.0",
    lifespan=lifespan,
    docs_url=None if IS_PROD else "/docs",
    redoc_url=None if IS_PROD else "/redoc",
    openapi_url=None if IS_PROD else "/openapi.json",
)

app.include_router(instagram_router)


def verify_internal_api_key(
    x_api_key: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> None:
    expected_key = (settings.INTERNAL_API_KEY or "").strip()
    if not expected_key:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Server API key is not configured",
        )
    if not x_api_key or not secrets.compare_digest(x_api_key.strip(), expected_key):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-API-Key header",
        )


@app.post(
    "/api/v1/campaigns/notify",
    response_model=CampaignLaunchResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(verify_internal_api_key)],
)
async def trigger_campaign_notifications(
    payload: CampaignLaunchRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> CampaignLaunchResponse:
    """
    Called when you click 'Launch Campaign' on your website.
    Fetches all active creators, serializes them into plain Pydantic models,
    and queues the WhatsApp broadcast in FastAPI BackgroundTasks.
    """
    test_numbers = [
        "919967875598",
        "919867043805",  # Replace with 2nd Meta-verified sandbox number
        "919702041975",  # Replace with 3rd Meta-verified sandbox number
    ]

    stmt = select(Creator.id, Creator.name, Creator.phone_number).where(
        # Creator.is_active.is_(True),
        Creator.phone_number.in_(test_numbers),
    )
    result = await db.execute(stmt)
    rows = result.all()

    # Serialize immediately while DB session is open
    recipients = [
        CreatorRecipient(
            creator_id=row.id,
            name=row.name,
            raw_phone=row.phone_number,
        )
        for row in rows
    ]

    background_tasks.add_task(
        dispatch_campaign_notifications,
        campaign=payload,
        recipients=recipients,
        session_factory=AsyncSessionLocal,
        settings=settings,
    )

    return CampaignLaunchResponse(
        status="QUEUED",
        campaign_id=payload.campaign_id,
        queued_creators=len(recipients),
        message=f"WhatsApp notifications queued for {len(recipients)} eligible creators.",
    )