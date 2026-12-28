from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.database import get_db
from app.dbmodel.models import User
from app.schemas.common import ORMResponseModel
from app.services import notification_service

router = APIRouter(tags=["Notifications"])


# ------------------------------------------------------- Route Schema (NotificationOut) || Used by: get_notifications, mark_read
class NotificationOut(ORMResponseModel):
    id: int
    event_type: str
    title: str
    message: str
    entity_type: str | None = None
    entity_id: str | None = None
    is_read: bool
    read_at: datetime | None = None
    created_at: datetime


# -------------------------------------------------------------------- Route Schema (UnreadCountOut) | Used by: get_unread_count
class UnreadCountOut(BaseModel):
    unread_count: int


# ----------------------------------- [READ] Route: GET /api/v1/notifications || Service: notification_service.list_notifications
@router.get("/notifications", response_model=list[NotificationOut])
def get_notifications(
    unread: bool = False,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[NotificationOut]:
    rows = notification_service.list_notifications(db, current_user.id, unread_only=unread)
    return [NotificationOut.model_validate(n) for n in rows]


# ------------------------ [READ] Route: GET /api/v1/notifications/unread-count || Service: notification_service.get_unread_count
@router.get("/notifications/unread-count", response_model=UnreadCountOut)
def get_unread_count(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UnreadCountOut:
    return UnreadCountOut(
        unread_count=notification_service.get_unread_count(db, current_user.id)
    )


# ------------------------ [ACTION] Route: POST /api/v1/notifications/{notification_id}/read || Service: notification_service.mark_notification_read
@router.post("/notifications/{notification_id}/read", response_model=NotificationOut)
def mark_read(
    notification_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> NotificationOut:
    note = notification_service.mark_notification_read(db, current_user.id, notification_id)
    return NotificationOut.model_validate(note)


# ------------------------ [ACTION] Route: POST /api/v1/notifications/read-all || Service: notification_service.mark_all_notifications_read
@router.post("/notifications/read-all")
def mark_all_read(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, int]:
    updated = notification_service.mark_all_notifications_read(db, current_user.id)
    return {"updated": updated}
