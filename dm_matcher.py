from typing import Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from models import AutoDMRule


async def find_matching_rule(
    db: AsyncSession, media_id: str, comment_text: str
) -> Optional[AutoDMRule]:
    if not comment_text:
        return None

    text_lower = comment_text.lower().strip()

    # 1. Check rules tied specifically to this Reel/Post
    reel_result = await db.execute(
        select(AutoDMRule).where(
            AutoDMRule.is_active == True,
            AutoDMRule.media_id == media_id,
        )
    )
    for rule in reel_result.scalars().all():
        if rule.keyword.lower() in text_lower:
            return rule

    # 2. Fallback: check global keyword rules (media_id IS NULL)
    global_result = await db.execute(
        select(AutoDMRule).where(
            AutoDMRule.is_active == True,
            AutoDMRule.media_id.is_(None),
        )
    )
    for rule in global_result.scalars().all():
        if rule.keyword.lower() in text_lower:
            return rule

    return None