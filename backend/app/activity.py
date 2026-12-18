from datetime import datetime
from sqlalchemy.orm import Session
from .models import ActivityLog, User


def log_activity(
    db: Session,
    user: User | None,
    module: str,
    action: str,
    detail: str = "",
    username: str = "",
    role: str = "",
) -> None:
    try:
        row = ActivityLog(
            user_id=user.id if user else None,
            username=(user.username if user else username) or "system",
            role=(user.role if user else role) or "",
            module=module,
            action=action,
            detail=detail,
            created_at=datetime.now(),
        )
        db.add(row)
        db.commit()
    except Exception:
        db.rollback()
