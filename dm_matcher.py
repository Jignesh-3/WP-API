from typing import Optional
from sqlalchemy.orm import Session
from models import AutoDMRule

def find_matching_rule(db: Session, media_id: str, comment_text: str) -> Optional[AutoDMRule]:
    if not comment_text:
        return None

    text_lower = comment_text.lower().strip()

    # 1. Check rules tied specifically to this Reel
    reel_rules = (
        db.query(AutoDMRule)
        .filter(AutoDMRule.is_active == True, AutoDMRule.media_id == media_id)
        .all()
    )
    for rule in reel_rules:
        if rule.keyword.lower() in text_lower:
            return rule

    # 2. Fallback: check global keyword rules (apply to any Reel)
    global_rules = (
        db.query(AutoDMRule)
        .filter(AutoDMRule.is_active == True, AutoDMRule.media_id.is_(None))
        .all()
    )
    for rule in global_rules:
        if rule.keyword.lower() in text_lower:
            return rule

    return None