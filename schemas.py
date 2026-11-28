from pydantic import BaseModel, Field


class CampaignLaunchRequest(BaseModel):
    campaign_id: int = Field(..., gt=0, description="Primary key of the launched campaign")
    campaign_title: str = Field(..., min_length=1, max_length=200)
    budget: str = Field(..., min_length=1, max_length=100, examples=["₹15,000"])
    deadline: str = Field(..., min_length=1, max_length=100, examples=["30 Nov 2026"])
    campaign_slug: str = Field(
        ...,
        min_length=1,
        max_length=200,
        description="Dynamic URL path suffix appended to your Meta template's base URL",
        examples=["summer-skincare-collab-2026"],
    )


class CreatorRecipient(BaseModel):
    """
    Plain serialized schema passed into BackgroundTasks so no SQLAlchemy
    ORM instances or closed DB sessions are touched in background workers.
    """
    creator_id: str
    name: str
    raw_phone: str


class CampaignLaunchResponse(BaseModel):
    status: str
    campaign_id: int
    queued_creators: int
    message: str