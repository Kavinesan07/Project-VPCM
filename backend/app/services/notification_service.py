from collections.abc import Iterable

from sqlalchemy import func, select, true, update
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.dbmodel.base import utc_now
from app.dbmodel.models import Notification, Role, User, UserRoleLink, VendorMember


# ------------------------------------------------------------------------ Internal helper (notify_user) | Used by: notify_users
def notify_user(
    db: Session,
    *,
    user_id: int,
    event_type: str,
    title: str,
    message: str,
    entity_type: str | None = None,
    entity_id: str | int | None = None,
) -> Notification:
    note = Notification(
        user_id=user_id,
        event_type=event_type,
        title=title[:150],
        message=message[:500],
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        is_read=False,
    )
    db.add(note)
    return note


# ------------------------ Service helper | Used by: services/compliance_service.py, services/requirement_service.py, services/vendor_service.py
def notify_users(
    db: Session,
    *,
    user_ids: Iterable[int],
    event_type: str,
    title: str,
    message: str,
    entity_type: str | None = None,
    entity_id: str | int | None = None,
) -> None:
    seen: set[int] = set()
    for uid in user_ids:
        if uid not in seen:
            seen.add(uid)
            notify_user(
                db,
                user_id=uid,
                event_type=event_type,
                title=title,
                message=message,
                entity_type=entity_type,
                entity_id=entity_id,
            )


# ----------------------------------------- Service helper | Used by: services/compliance_service.py, services/vendor_service.py
def get_active_user_ids_for_role(db: Session, role_name: str) -> list[int]:
    primary_ids = set(
        db.scalars(
            select(User.id).where(User.role == role_name, User.is_active == true())
        ).all()
    )
    linked_ids = set(
        db.scalars(
            select(UserRoleLink.user_id)
            .join(Role, Role.id == UserRoleLink.role_id)
            .join(User, User.id == UserRoleLink.user_id)
            .where(Role.name == role_name, User.is_active == true())
        ).all()
    )
    return sorted(primary_ids | linked_ids)


# ------------------------ Service helper | Used by: services/compliance_service.py, services/requirement_service.py, services/vendor_service.py
def get_vendor_user_ids(db: Session, vendor_id: int, *, owners_only: bool = False) -> list[int]:
    stmt = (
        select(VendorMember.user_id)
        .join(User, User.id == VendorMember.user_id)
        .where(
            VendorMember.vendor_id == vendor_id,
            VendorMember.is_active == true(),
            User.is_active == true(),
        )
    )
    if owners_only:
        stmt = stmt.where(VendorMember.member_role == "OWNER")
    ids = set(db.scalars(stmt).all())
    if not ids:
        # Fallback for Phase 1 accounts created without vendor_members
        fallback = db.scalars(
            select(User.id).where(User.vendor_id == vendor_id, User.is_active == true())
        ).all()
        ids.update(fallback)
    return sorted(ids)


# ---------------------------------------------------------- Used by routes: GET /api/v1/notifications (notifications.py) [READ]
def list_notifications(
    db: Session, user_id: int, *, unread_only: bool = False, limit: int = 50
) -> list[Notification]:
    stmt = select(Notification).where(Notification.user_id == user_id)
    if unread_only:
        stmt = stmt.where(Notification.is_read == False)
    stmt = stmt.order_by(Notification.created_at.desc(), Notification.id.desc()).limit(limit)
    return list(db.scalars(stmt).all())


# --------------------------------------------- Used by routes: GET /api/v1/notifications/unread-count (notifications.py) [READ]
def get_unread_count(db: Session, user_id: int) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(Notification)
            .where(Notification.user_id == user_id, Notification.is_read == False)
        )
        or 0
    )


# -------------------------------- Used by routes: POST /api/v1/notifications/{notification_id}/read (notifications.py) [ACTION]
def mark_notification_read(db: Session, user_id: int, notification_id: int) -> Notification:
    note = db.get(Notification, notification_id)
    if note is None or note.user_id != user_id:
        raise AppError(status_code=404, code="NOT_FOUND", message="Notification not found.")
    if not note.is_read:
        note.is_read = True
        note.read_at = utc_now()
        db.commit()
        db.refresh(note)
    return note


# ---------------------------------------------- Used by routes: POST /api/v1/notifications/read-all (notifications.py) [ACTION]
def mark_all_notifications_read(db: Session, user_id: int) -> int:
    now = utc_now()
    result = db.execute(
        update(Notification)
        .where(Notification.user_id == user_id, Notification.is_read == False)
        .values(is_read=True, read_at=now)
    )
    db.commit()
    return int(result.rowcount or 0)
