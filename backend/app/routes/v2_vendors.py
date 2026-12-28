from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select, true
from sqlalchemy.orm import Session

from app.core.permissions import require_roles
from app.database import get_db
from app.dbmodel.base import utc_now
from app.dbmodel.enums import DocumentType, UserRole, VendorStatus
from app.dbmodel.models import User, Vendor, VendorDocument, VendorPerformance
from app.services import vendor_service

router = APIRouter(tags=["v2"])


# ------------------------------------------------------- Route Schema (V2VendorStatusOut) | Used by: V2VendorOut, get_vendor_v2
class V2VendorStatusOut(BaseModel):
    code: str
    label: str
    since: datetime


# ------------------------------------------------------- Route Schema (V2DocumentOut) | Used by: V2ComplianceOut, get_vendor_v2
class V2DocumentOut(BaseModel):
    type: str
    status: str | None = None
    expires_on: date | None = None
    expired: bool = False


# --------------------------------------------------------- Route Schema (V2ComplianceOut) | Used by: V2VendorOut, get_vendor_v2
class V2ComplianceOut(BaseModel):
    is_eligible: bool
    documents: list[V2DocumentOut]
    next_expiry: date | None = None
    issues: list[str]


# -------------------------------------------------------- Route Schema (V2PerformanceOut) | Used by: V2VendorOut, get_vendor_v2
class V2PerformanceOut(BaseModel):
    on_time_pct: str | None = None
    avg_quality_pct: str | None = None
    avg_rating: str | None = None
    orders_12m: int = 0


# -------------------------------------------------------------------------- Route Schema (V2VendorOut) | Used by: get_vendor_v2
class V2VendorOut(BaseModel):
    id: str
    legal_name: str
    status: V2VendorStatusOut
    compliance: V2ComplianceOut
    performance: V2PerformanceOut
    bank: dict[str, Any]
    links: dict[str, str]


# ------------------------------------ [READ] Route: GET /api/v2/vendors/{vendor_id} | Service: vendor_service.get_vendor_detail
@router.get("/vendors/{vendor_id}", response_model=V2VendorOut)
def get_vendor_v2(
    vendor_id: int,
    current_user: User = Depends(
        require_roles(
            UserRole.VENDOR,
            UserRole.VERIFICATION_OFFICER,
            UserRole.COMPLIANCE_MANAGER,
            UserRole.PROCUREMENT_OFFICER,
            UserRole.AUDITOR,
            UserRole.ADMIN,
        )
    ),
    db: Session = Depends(get_db),
) -> V2VendorOut:
    # Share exact v1 authorization & detail lookup
    v1 = vendor_service.get_vendor_detail(db, current_user, vendor_id)
    vendor = db.get(Vendor, vendor_id)
    assert vendor is not None

    today = utc_now().date()
    docs_raw = list(
        db.scalars(
            select(VendorDocument).where(
                VendorDocument.vendor_id == vendor_id,
                VendorDocument.is_current == true(),
            )
        ).all()
    )

    v2_docs: list[V2DocumentOut] = []
    issues: list[str] = []
    future_expiries: list[date] = []
    present_types = {d.document_type for d in docs_raw}

    for doc_type in DocumentType:
        if doc_type.value not in present_types:
            issues.append(f"{doc_type.value}_MISSING")

    for d in docs_raw:
        is_expired = bool(d.expires_on is not None and d.expires_on <= today)
        if is_expired:
            issues.append(f"{d.document_type}_EXPIRED")
        elif d.expires_on is not None:
            future_expiries.append(d.expires_on)
        if d.decision == "REJECTED":
            issues.append(f"{d.document_type}_REJECTED")
        v2_docs.append(
            V2DocumentOut(
                type=d.document_type,
                status=d.decision or "PENDING",
                expires_on=d.expires_on,
                expired=is_expired,
            )
        )

    cutoff_12m = utc_now() - timedelta(days=365)
    perf_rows = list(
        db.scalars(
            select(VendorPerformance).where(
                VendorPerformance.vendor_id == vendor_id,
                VendorPerformance.created_at >= cutoff_12m,
            )
        ).all()
    )
    orders_12m = len(perf_rows)
    if orders_12m > 0:
        on_time_count = sum(1 for p in perf_rows if p.on_time)
        on_time_pct = f"{(Decimal(on_time_count) * Decimal(100) / Decimal(orders_12m)):.2f}"
        avg_quality = f"{(sum(p.quality_rate for p in perf_rows) / Decimal(orders_12m)):.2f}"
        rated = [p.officer_rating for p in perf_rows if p.officer_rating is not None]
        avg_rating = (
            f"{(Decimal(sum(rated)) / Decimal(len(rated))):.2f}" if rated else None
        )
    else:
        on_time_pct = None
        avg_quality = None
        avg_rating = None

    since_dt = vendor.status_changed_at or vendor.compliance_decided_at or vendor.verified_at or vendor.updated_at
    label = vendor.status.replace("_", " ").title()
    is_eligible = vendor.status in (VendorStatus.ACTIVE.value, VendorStatus.APPROVED.value) and not any(
        d.expired for d in v2_docs
    )

    return V2VendorOut(
        id=str(v1.id),
        legal_name=v1.legal_name,
        status=V2VendorStatusOut(code=v1.status, label=label, since=since_dt),
        compliance=V2ComplianceOut(
            is_eligible=is_eligible,
            documents=v2_docs,
            next_expiry=min(future_expiries) if future_expiries else None,
            issues=sorted(set(issues)),
        ),
        performance=V2PerformanceOut(
            on_time_pct=on_time_pct,
            avg_quality_pct=avg_quality,
            avg_rating=avg_rating,
            orders_12m=orders_12m,
        ),
        bank={"account_masked": v1.bank_account_number},
        links={
            "self": f"/api/v2/vendors/{v1.id}",
            "versions": f"/api/v1/vendors/{v1.id}/versions",
        },
    )
