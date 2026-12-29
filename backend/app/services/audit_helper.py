from typing import Any

from sqlalchemy.orm import Session

from app.core.request_context import get_request_context
from app.dbmodel.models import AuditLog


# ------------------------ Service helper | Used by: services/admin_service.py, services/auth_service.py, services/compliance_service.py
def write_audit(
    db: Session,
    *,
    actor_id: int | None,
    action: str,
    entity_type: str,
    entity_id: str | int | None = None,
    details: dict[str, Any] | None = None,
) -> AuditLog:
    ctx = get_request_context()
    entry = AuditLog(
        actor_id=actor_id,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        details=details,
        request_id=ctx["request_id"],
        ip_address=ctx["ip_address"],
        user_agent=ctx["user_agent"],
    )
    db.add(entry)
    return entry
