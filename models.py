from datetime import datetime
from sqlalchemy import Boolean, DateTime, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column
from database import Base


class Creator(Base):
    """
    Maps to your existing `creators` table.
    Adjust column names here if your schema uses different identifiers.
    """

    __tablename__ = "influencers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    phone_number: Mapped[str] = mapped_column(String(30), nullable=False)
    # is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class CampaignNotificationLog(Base):
    """
    Audit & delivery tracking table for every WhatsApp dispatch attempt.
    """

    __tablename__ = "campaign_notification_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    campaign_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    creator_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    phone_number: Mapped[str] = mapped_column(String(20), nullable=False)
    wamid: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False)  # SENT | FAILED
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )