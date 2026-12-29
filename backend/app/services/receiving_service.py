from datetime import timedelta
from decimal import Decimal

from fastapi import UploadFile
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.clock import now_utc
from app.core.exceptions import AppError
from app.core.jurisdiction import round_money
from app.core.permissions import raise_sod_error
from app.core.rbac import get_user_role_names, resolve_vendor_context
from app.dbmodel.enums import (
    DiscrepancyResolution,
    DiscrepancyStatus,
    DiscrepancyType,
    PurchaseOrderStatus,
    UserRole,
    VendorMemberRole,
)
from app.dbmodel.models import (
    AuditLog,
    Category,
    PODiscrepancy,
    POReceipt,
    POReceiptItem,
    PurchaseApproval,
    PurchaseOrder,
    PurchaseOrderItem,
    Requirement,
    Role,
    User,
    UserRoleLink,
    Vendor,
    VendorPerformance,
)
from app.schemas.purchase import (
    PODiscrepancyCreateRequest,
    PODiscrepancyOut,
    PODiscrepancyResolveRequest,
    POReceiptItemInput,
    POReceiptOut,
    PurchaseOrderAssignReceiverRequest,
    PurchaseOrderCancelRequest,
    PurchaseOrderOut,
    ReceivingOfficerOut,
    VendorPerformanceOut,
    VendorPerformanceRateRequest,
    VendorScorecardOut,
)
from app.services.notification_service import get_vendor_user_ids, notify_users
from app.services.purchase_service import _to_po_out
from app.services.storage_service import (
    delete_document_best_effort,
    read_document_bytes,
    save_document,
    validate_upload_file,
)


# ------------------------------------- Internal helper (_get_po_or_404) | Used by: receiving_service
def _get_po_or_404(db: Session, po_id: int) -> tuple[PurchaseOrder, Requirement]:
    po = db.get(PurchaseOrder, po_id)
    if po is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Purchase order not found.")
    req = db.get(Requirement, po.requirement_id)
    if req is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Requirement not found.")
    return po, req


# ------------------------------------- Internal helper (_recompute_po_receipt_status) | Used by: record_po_receipt, resolve_po_discrepancy
def _recompute_po_receipt_status(db: Session, po: PurchaseOrder) -> None:
    if po.status in {
        PurchaseOrderStatus.ISSUED.value,
        PurchaseOrderStatus.CANCELLED.value,
        PurchaseOrderStatus.CLOSED.value,
    }:
        return
    po_items = list(
        db.scalars(
            select(PurchaseOrderItem).where(PurchaseOrderItem.purchase_order_id == po.id)
        ).all()
    )
    if not po_items:
        return
    receipt_ids = list(
        db.scalars(select(POReceipt.id).where(POReceipt.purchase_order_id == po.id)).all()
    )
    if not receipt_ids:
        return

    accepted_map: dict[int, int] = {}
    for ri in db.scalars(
        select(POReceiptItem).where(POReceiptItem.receipt_id.in_(receipt_ids))
    ).all():
        accepted_map[ri.po_item_id] = accepted_map.get(ri.po_item_id, 0) + ri.accepted_qty

    wo_map: dict[int, int] = {}
    for d in db.scalars(
        select(PODiscrepancy).where(
            PODiscrepancy.purchase_order_id == po.id,
            PODiscrepancy.status == DiscrepancyStatus.RESOLVED.value,
            PODiscrepancy.po_item_id.is_not(None),
        )
    ).all():
        assert d.po_item_id is not None
        wo_map[d.po_item_id] = wo_map.get(d.po_item_id, 0) + d.written_off_qty

    all_fulfilled = all(
        max(0, it.ordered_qty - accepted_map.get(it.id, 0) - wo_map.get(it.id, 0)) == 0
        for it in po_items
    )
    po.status = (
        PurchaseOrderStatus.FULLY_RECEIVED.value
        if all_fulfilled
        else PurchaseOrderStatus.PARTIALLY_RECEIVED.value
    )


# --------------------------- Used by routes: GET /api/v1/receiving-officers (purchases.py) [READ]
def list_receiving_officers(db: Session) -> list[ReceivingOfficerOut]:
    linked_user_ids = (
        select(UserRoleLink.user_id)
        .join(Role, Role.id == UserRoleLink.role_id)
        .where(Role.name == UserRole.RECEIVING_OFFICER.value)
    )
    users = list(
        db.scalars(
            select(User)
            .where(
                User.is_active,
                or_(
                    User.role == UserRole.RECEIVING_OFFICER.value,
                    User.id.in_(linked_user_ids),
                ),
            )
            .order_by(User.full_name.asc(), User.id.asc())
        ).all()
    )
    return [ReceivingOfficerOut.model_validate(u) for u in users]


# --------------------------- Used by routes: PATCH /api/v1/purchase-orders/{po_id}/receiving-officer (purchases.py) [UPDATE]
def assign_receiving_officer(
    db: Session,
    officer: User,
    po_id: int,
    payload: PurchaseOrderAssignReceiverRequest,
) -> PurchaseOrderOut:
    po, req = _get_po_or_404(db, po_id)
    if req.created_by != officer.id:
        raise AppError(
            status_code=403,
            code="FORBIDDEN",
            message="Only the requirement owner can assign a receiving officer.",
        )
    if po.status in {PurchaseOrderStatus.CANCELLED.value, PurchaseOrderStatus.CLOSED.value}:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Cannot assign receiving officer in status {po.status}.",
        )
    receiver = db.get(User, payload.receiving_officer_id)
    if (
        receiver is None
        or not receiver.is_active
        or UserRole.RECEIVING_OFFICER.value not in get_user_role_names(db, receiver)
    ):
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="receiving_officer_id must refer to an active RECEIVING_OFFICER user.",
        )
    if receiver.id == req.created_by:
        raise_sod_error("The requirement owner cannot be assigned as the PO Receiving Officer.")
    was_approver = db.scalar(
        select(PurchaseApproval.id).where(
            PurchaseApproval.purchase_id == po.purchase_id,
            PurchaseApproval.approver_id == receiver.id,
        )
    )
    if was_approver is not None:
        raise_sod_error("A purchase approver cannot be assigned as the PO Receiving Officer.")
    po.receiving_officer_id = receiver.id
    notify_users(
        db,
        user_ids=[receiver.id],
        event_type="PO_ASSIGNED_RECEIVER",
        title="Assigned to receive PO",
        message=f"You have been assigned as Receiving Officer for {po.po_number}.",
        entity_type="PURCHASE_ORDER",
        entity_id=po.id,
    )
    db.add(
        AuditLog(
            actor_id=officer.id,
            action="PO_RECEIVER_ASSIGNED",
            entity_type="PURCHASE_ORDER",
            entity_id=str(po.id),
            details={"receiving_officer_id": receiver.id},
        )
    )
    db.commit()
    db.refresh(po)
    return _to_po_out(db, po)


# ------------------------------------ Used by routes: POST /api/v1/purchase-orders/{po_id}/acknowledge (purchases.py) [ACTION]
def acknowledge_purchase_order(
    db: Session, vendor_user: User, po_id: int
) -> PurchaseOrderOut:
    vendor_id, member_role = resolve_vendor_context(db, vendor_user)
    po, req = _get_po_or_404(db, po_id)
    if not vendor_id or po.vendor_id != vendor_id:
        raise AppError(status_code=404, code="NOT_FOUND", message="Purchase order not found.")
    if member_role != VendorMemberRole.OWNER.value:
        raise AppError(
            status_code=403,
            code="FORBIDDEN",
            message="Only a vendor OWNER can acknowledge a purchase order.",
        )
    if po.status != PurchaseOrderStatus.ISSUED.value:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Only ISSUED purchase orders can be acknowledged (current: {po.status}).",
        )
    now = now_utc()
    po.status = PurchaseOrderStatus.ACKNOWLEDGED.value
    po.acknowledged_at = now
    po.acknowledged_by = vendor_user.id

    ack_recipients = {req.created_by}
    if po.receiving_officer_id:
        ack_recipients.add(po.receiving_officer_id)
    notify_users(
        db,
        user_ids=sorted(ack_recipients),
        event_type="PO_ACKNOWLEDGED",
        title="Purchase Order Acknowledged",
        message=f"Vendor acknowledged {po.po_number} ({req.title}). Ready for delivery.",
        entity_type="PURCHASE_ORDER",
        entity_id=po.id,
    )

    db.add(
        AuditLog(
            actor_id=vendor_user.id,
            action="PO_ACKNOWLEDGED",
            entity_type="PURCHASE_ORDER",
            entity_id=str(po.id),
            details={"po_number": po.po_number},
        )
    )
    db.commit()
    db.refresh(po)
    return _to_po_out(db, po, hide_officer_comment=True)


# ----------------------------------------- Used by routes: POST /api/v1/purchase-orders/{po_id}/cancel (purchases.py) [ACTION]
def cancel_purchase_order(
    db: Session, officer: User, po_id: int, payload: PurchaseOrderCancelRequest
) -> PurchaseOrderOut:
    po, req = _get_po_or_404(db, po_id)
    if req.created_by != officer.id:
        raise AppError(
            status_code=403,
            code="FORBIDDEN",
            message="Only the requirement owner can cancel this purchase order.",
        )
    if po.status not in {
        PurchaseOrderStatus.ISSUED.value,
        PurchaseOrderStatus.ACKNOWLEDGED.value,
    }:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Cannot cancel purchase order in status {po.status}.",
        )
    receipt_count = (
        db.scalar(
            select(func.count())
            .select_from(POReceipt)
            .where(POReceipt.purchase_order_id == po.id)
        )
        or 0
    )
    if receipt_count > 0:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message="Cannot cancel a purchase order after a receipt has been recorded.",
        )

    now = now_utc()
    po.status = PurchaseOrderStatus.CANCELLED.value
    po.cancelled_at = now
    po.cancelled_by = officer.id
    po.cancel_reason = payload.reason

    recipients = set(get_vendor_user_ids(db, po.vendor_id, owners_only=True))
    if po.receiving_officer_id is not None:
        recipients.add(po.receiving_officer_id)
    if recipients:
        notify_users(
            db,
            user_ids=sorted(recipients),
            event_type="PO_CANCELLED",
            title="Purchase order cancelled",
            message=f"Purchase order {po.po_number} was cancelled: {payload.reason}",
            entity_type="PURCHASE_ORDER",
            entity_id=po.id,
        )

    db.add(
        AuditLog(
            actor_id=officer.id,
            action="PO_CANCELLED",
            entity_type="PURCHASE_ORDER",
            entity_id=str(po.id),
            details={"po_number": po.po_number, "reason": payload.reason},
        )
    )
    db.commit()
    db.refresh(po)
    return _to_po_out(db, po)


# --------------------------------------- Used by routes: POST /api/v1/purchase-orders/{po_id}/receipts (purchases.py) [CREATE]
async def record_po_receipt(
    db: Session,
    receiver: User,
    po_id: int,
    *,
    received_on_date,
    delivery_note_ref: str,
    notes: str | None,
    items: list[POReceiptItemInput],
    evidence_file: UploadFile,
) -> POReceiptOut:
    po, req = _get_po_or_404(db, po_id)
    if po.receiving_officer_id != receiver.id:
        raise AppError(
            status_code=403,
            code="FORBIDDEN",
            message="Only the assigned Receiving Officer can record receipts for this PO.",
        )
    if po.status == PurchaseOrderStatus.ISSUED.value:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message="Vendor must acknowledge the PO before receipts can be recorded.",
        )
    if po.status not in {
        PurchaseOrderStatus.ACKNOWLEDGED.value,
        PurchaseOrderStatus.PARTIALLY_RECEIVED.value,
    }:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Cannot record receipt when PO is in status {po.status}.",
        )

    today = now_utc().date()
    if received_on_date > today:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="received_on cannot be in the future.",
            details=[{"field": "received_on", "message": "Date cannot be in the future."}],
        )

    note_clean = delivery_note_ref.strip()
    if len(note_clean) < 2 or len(note_clean) > 120:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="delivery_note_ref must be 2 to 120 characters.",
        )

    if not items or sum(it.received_qty for it in items) <= 0:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="At least one line must have received_qty > 0.",
        )

    po_items = {
        it.id: it
        for it in db.scalars(
            select(PurchaseOrderItem).where(PurchaseOrderItem.purchase_order_id == po.id)
        ).all()
    }
    sent_item_ids = [it.po_item_id for it in items]
    if len(sent_item_ids) != len(set(sent_item_ids)) or any(
        pid not in po_items for pid in sent_item_ids
    ):
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Each receipt line must reference a unique item belonging to this PO.",
        )

    cat = db.get(Category, req.category_id)
    tolerance = cat.over_delivery_tolerance_pct if cat else Decimal("0.00")

    prior_receipt_ids = list(
        db.scalars(select(POReceipt.id).where(POReceipt.purchase_order_id == po.id)).all()
    )
    prior_accepted: dict[int, int] = {}
    if prior_receipt_ids:
        for pri in db.scalars(
            select(POReceiptItem).where(POReceiptItem.receipt_id.in_(prior_receipt_ids))
        ).all():
            prior_accepted[pri.po_item_id] = (
                prior_accepted.get(pri.po_item_id, 0) + pri.accepted_qty
            )

    for line in items:
        po_item = po_items[line.po_item_id]
        max_allowed = int(
            (Decimal(po_item.ordered_qty) * (Decimal(100) + tolerance)) // Decimal(100)
        )
        if prior_accepted.get(line.po_item_id, 0) + line.accepted_qty > max_allowed:
            raise AppError(
                status_code=422,
                code="OVER_RECEIPT",
                message=f"Accepted quantity for '{po_item.description}' exceeds ordered quantity plus {tolerance}% tolerance (max {max_allowed}).",
            )

    raw_bytes = await evidence_file.read()
    original_name = evidence_file.filename or "evidence"
    ext, content_type = validate_upload_file(original_name, raw_bytes)
    stored_ref = save_document(ext, raw_bytes, f"receipts_{po.id}")

    try:
        receipt = POReceipt(
            purchase_order_id=po.id,
            received_by=receiver.id,
            received_on=received_on_date,
            delivery_note_ref=note_clean,
            notes=notes.strip() if notes and notes.strip() else None,
            evidence_original_filename=original_name,
            evidence_stored_filename=stored_ref,
            evidence_content_type=content_type,
            evidence_file_size=len(raw_bytes),
        )
        db.add(receipt)
        db.flush()

        discrepancy_created = False
        for line in items:
            db.add(
                POReceiptItem(
                    receipt_id=receipt.id,
                    po_item_id=line.po_item_id,
                    received_qty=line.received_qty,
                    accepted_qty=line.accepted_qty,
                    rejected_qty=line.rejected_qty,
                    damaged_qty=line.damaged_qty,
                )
            )
            desc_name = po_items[line.po_item_id].description
            if line.damaged_qty > 0:
                discrepancy_created = True
                db.add(
                    PODiscrepancy(
                        purchase_order_id=po.id,
                        receipt_id=receipt.id,
                        po_item_id=line.po_item_id,
                        discrepancy_type=DiscrepancyType.DAMAGED.value,
                        description=f"{line.damaged_qty} damaged unit(s) received on {desc_name} (delivery note {note_clean}).",
                        status=DiscrepancyStatus.OPEN.value,
                        raised_by=receiver.id,
                    )
                )
            if line.rejected_qty > 0:
                discrepancy_created = True
                db.add(
                    PODiscrepancy(
                        purchase_order_id=po.id,
                        receipt_id=receipt.id,
                        po_item_id=line.po_item_id,
                        discrepancy_type=DiscrepancyType.WRONG_ITEM.value,
                        description=f"{line.rejected_qty} rejected unit(s) recorded on {desc_name} (delivery note {note_clean}).",
                        status=DiscrepancyStatus.OPEN.value,
                        raised_by=receiver.id,
                    )
                )

        db.flush()
        _recompute_po_receipt_status(db, po)

        if discrepancy_created:
            recipients = {req.created_by} | set(
                get_vendor_user_ids(db, po.vendor_id, owners_only=True)
            )
            notify_users(
                db,
                user_ids=sorted(recipients),
                event_type="DISCREPANCY_RAISED",
                title="Delivery discrepancy raised",
                message=f"Discrepancy automatically raised during receipt on {po.po_number}.",
                entity_type="PURCHASE_ORDER",
                entity_id=po.id,
            )

        receiver_label = receiver.full_name or receiver.email
        notify_users(
            db,
            user_ids=[req.created_by],
            event_type="PO_RECEIPT_RECORDED",
            title="Delivery Receipt Recorded",
            message=f"{receiver_label} recorded delivery {note_clean} on {po.po_number} (Status: {po.status}).",
            entity_type="PURCHASE_ORDER",
            entity_id=po.id,
        )

        db.add(
            AuditLog(
                actor_id=receiver.id,
                action="PO_RECEIPT_RECORDED",
                entity_type="PURCHASE_ORDER",
                entity_id=str(po.id),
                details={
                    "receipt_id": receipt.id,
                    "delivery_note_ref": note_clean,
                    "po_status": po.status,
                },
            )
        )
        db.commit()
        db.refresh(receipt)
    except Exception:
        db.rollback()
        delete_document_best_effort(stored_ref)
        raise

    out_po = _to_po_out(db, po)
    return next(r for r in out_po.receipts if r.id == receipt.id)


# ------------------------ Used by routes: GET /api/v1/purchase-orders/{po_id}/receipts/{receipt_id}/evidence (purchases.py) [READ]
def get_receipt_evidence_for_download(
    db: Session, viewer: User, po_id: int, receipt_id: int
) -> tuple[POReceipt, bytes]:
    po, _ = _get_po_or_404(db, po_id)
    viewer_roles = get_user_role_names(db, viewer)
    if viewer_roles == {UserRole.VENDOR.value} and viewer.vendor_id != po.vendor_id:
        raise AppError(status_code=404, code="NOT_FOUND", message="Receipt not found.")
    receipt = db.scalar(
        select(POReceipt).where(
            POReceipt.id == receipt_id,
            POReceipt.purchase_order_id == po.id,
        )
    )
    if receipt is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Receipt not found.")
    return receipt, read_document_bytes(receipt.evidence_stored_filename)


# ------------------------------------ Used by routes: POST /api/v1/purchase-orders/{po_id}/discrepancies (purchases.py) [CREATE]
def raise_po_discrepancy(
    db: Session, actor: User, po_id: int, payload: PODiscrepancyCreateRequest
) -> PODiscrepancyOut:
    po, req = _get_po_or_404(db, po_id)
    actor_roles = get_user_role_names(db, actor)
    if not (
        po.receiving_officer_id == actor.id
        or (UserRole.PROCUREMENT_OFFICER.value in actor_roles and req.created_by == actor.id)
    ):
        raise AppError(
            status_code=403,
            code="FORBIDDEN",
            message="Only the assigned Receiving Officer or Procurement owner can raise discrepancies.",
        )
    if po.status in {
        PurchaseOrderStatus.ISSUED.value,
        PurchaseOrderStatus.CANCELLED.value,
        PurchaseOrderStatus.CLOSED.value,
    }:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"Cannot raise discrepancy when PO is in status {po.status}.",
        )
    if payload.po_item_id is not None:
        item = db.scalar(
            select(PurchaseOrderItem).where(
                PurchaseOrderItem.id == payload.po_item_id,
                PurchaseOrderItem.purchase_order_id == po.id,
            )
        )
        if item is None:
            raise AppError(
                status_code=422,
                code="VALIDATION_ERROR",
                message="po_item_id does not belong to this PO.",
            )

    disc = PODiscrepancy(
        purchase_order_id=po.id,
        receipt_id=payload.receipt_id,
        po_item_id=payload.po_item_id,
        discrepancy_type=payload.discrepancy_type.value,
        description=payload.description,
        status=DiscrepancyStatus.OPEN.value,
        raised_by=actor.id,
    )
    db.add(disc)
    db.flush()

    recipients = {req.created_by} | set(
        get_vendor_user_ids(db, po.vendor_id, owners_only=True)
    )
    notify_users(
        db,
        user_ids=sorted(recipients),
        event_type="DISCREPANCY_RAISED",
        title="Delivery discrepancy raised",
        message=f"Discrepancy ({disc.discrepancy_type}) raised on {po.po_number}.",
        entity_type="PURCHASE_ORDER",
        entity_id=po.id,
    )
    db.add(
        AuditLog(
            actor_id=actor.id,
            action="PO_DISCREPANCY_RAISED",
            entity_type="PURCHASE_ORDER",
            entity_id=str(po.id),
            details={"discrepancy_id": disc.id, "type": disc.discrepancy_type},
        )
    )
    db.commit()
    db.refresh(disc)
    return PODiscrepancyOut.model_validate(disc)


# ------------------------ Used by routes: POST /api/v1/purchase-orders/{po_id}/discrepancies/{discrepancy_id}/resolve (purchases.py) [ACTION]
def resolve_po_discrepancy(
    db: Session,
    officer: User,
    po_id: int,
    discrepancy_id: int,
    payload: PODiscrepancyResolveRequest,
) -> PODiscrepancyOut:
    po, req = _get_po_or_404(db, po_id)
    if req.created_by != officer.id:
        raise AppError(
            status_code=403,
            code="FORBIDDEN",
            message="Only the requirement owner can resolve PO discrepancies.",
        )
    disc = db.scalar(
        select(PODiscrepancy).where(
            PODiscrepancy.id == discrepancy_id,
            PODiscrepancy.purchase_order_id == po.id,
        )
    )
    if disc is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Discrepancy not found.")
    if disc.status != DiscrepancyStatus.OPEN.value:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message="Discrepancy is already resolved.",
        )

    if payload.resolution == DiscrepancyResolution.CREDIT_AGREED and payload.credit_amount is not None:
        max_credit = po.total_amount
        if disc.po_item_id is not None:
            po_item = db.get(PurchaseOrderItem, disc.po_item_id)
            if po_item is not None:
                max_credit = po_item.total_amount
        if payload.credit_amount > max_credit:
            raise AppError(
                status_code=422,
                code="VALIDATION_ERROR",
                message=f"Credit amount cannot exceed line/order value ({max_credit}).",
                details=[{"field": "credit_amount", "message": "Exceeds item value."}],
            )

    disc.status = DiscrepancyStatus.RESOLVED.value
    disc.resolution = payload.resolution.value
    disc.resolution_comment = payload.resolution_comment
    disc.credit_amount = payload.credit_amount
    disc.written_off_qty = payload.written_off_qty
    disc.resolved_by = officer.id
    disc.resolved_at = now_utc()

    db.flush()
    _recompute_po_receipt_status(db, po)

    db.add(
        AuditLog(
            actor_id=officer.id,
            action="PO_DISCREPANCY_RESOLVED",
            entity_type="PURCHASE_ORDER",
            entity_id=str(po.id),
            details={
                "discrepancy_id": disc.id,
                "resolution": disc.resolution,
                "written_off_qty": disc.written_off_qty,
                "credit_amount": str(disc.credit_amount) if disc.credit_amount else None,
            },
        )
    )
    db.commit()
    db.refresh(disc)
    return PODiscrepancyOut.model_validate(disc)


# ------------------------------------------ Used by routes: POST /api/v1/purchase-orders/{po_id}/close (purchases.py) [ACTION]
def close_purchase_order(
    db: Session, officer: User, po_id: int
) -> PurchaseOrderOut:
    po, req = _get_po_or_404(db, po_id)
    if req.created_by != officer.id:
        raise AppError(
            status_code=403,
            code="FORBIDDEN",
            message="Only the requirement owner can close this purchase order.",
        )
    if po.status != PurchaseOrderStatus.FULLY_RECEIVED.value:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message=f"PO must be FULLY_RECEIVED before closing (current: {po.status}).",
        )

    open_discrepancies = (
        db.scalar(
            select(func.count())
            .select_from(PODiscrepancy)
            .where(
                PODiscrepancy.purchase_order_id == po.id,
                PODiscrepancy.status == DiscrepancyStatus.OPEN.value,
            )
        )
        or 0
    )
    if open_discrepancies > 0:
        raise AppError(
            status_code=409,
            code="OPEN_DISCREPANCIES",
            message="Resolve all open discrepancies before closing the PO.",
        )

    receipts = list(
        db.scalars(
            select(POReceipt)
            .where(POReceipt.purchase_order_id == po.id)
            .order_by(POReceipt.received_on.asc(), POReceipt.id.asc())
        ).all()
    )
    last_received_on = receipts[-1].received_on if receipts else now_utc().date()
    on_time = bool(last_received_on <= po.delivery_target)

    receipt_ids = [r.id for r in receipts]
    total_accepted = 0
    total_received = 0
    if receipt_ids:
        for ri in db.scalars(
            select(POReceiptItem).where(POReceiptItem.receipt_id.in_(receipt_ids))
        ).all():
            total_accepted += ri.accepted_qty
            total_received += ri.received_qty

    quality_rate = (
        round_money((Decimal(total_accepted) * Decimal(100)) / Decimal(total_received))
        if total_received > 0
        else Decimal("100.00")
    )
    discrepancy_count = (
        db.scalar(
            select(func.count())
            .select_from(PODiscrepancy)
            .where(PODiscrepancy.purchase_order_id == po.id)
        )
        or 0
    )

    now = now_utc()
    po.status = PurchaseOrderStatus.CLOSED.value
    po.closed_at = now
    po.closed_by = officer.id

    existing_perf = db.scalar(
        select(VendorPerformance).where(VendorPerformance.purchase_order_id == po.id)
    )
    if existing_perf is None:
        db.add(
            VendorPerformance(
                purchase_order_id=po.id,
                vendor_id=po.vendor_id,
                on_time=on_time,
                quality_rate=quality_rate,
                discrepancy_count=discrepancy_count,
            )
        )

    db.add(
        AuditLog(
            actor_id=officer.id,
            action="PO_CLOSED",
            entity_type="PURCHASE_ORDER",
            entity_id=str(po.id),
            details={
                "po_number": po.po_number,
                "on_time": on_time,
                "quality_rate": str(quality_rate),
                "discrepancy_count": discrepancy_count,
            },
        )
    )
    db.commit()
    db.refresh(po)
    return _to_po_out(db, po)


# -------------------------------- Used by routes: POST /api/v1/purchase-orders/{po_id}/performance/rate (purchases.py) [ACTION]
def rate_purchase_order(
    db: Session,
    officer: User,
    po_id: int,
    payload: VendorPerformanceRateRequest,
) -> VendorPerformanceOut:
    po, req = _get_po_or_404(db, po_id)
    if req.created_by != officer.id:
        raise AppError(
            status_code=403,
            code="FORBIDDEN",
            message="Only the requirement owner can rate PO performance.",
        )
    if po.status != PurchaseOrderStatus.CLOSED.value or po.closed_at is None:
        raise AppError(
            status_code=409,
            code="INVALID_TRANSITION",
            message="PO must be CLOSED before rating.",
        )
    now = now_utc()
    if now > po.closed_at + timedelta(days=7):
        raise AppError(
            status_code=409,
            code="RATING_WINDOW_EXPIRED",
            message="Officer rating must be entered within 7 days of PO closure.",
        )
    perf = db.scalar(
        select(VendorPerformance).where(VendorPerformance.purchase_order_id == po.id)
    )
    if perf is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Performance record not found.")

    perf.officer_rating = payload.officer_rating
    perf.officer_comment = payload.officer_comment
    perf.rated_by = officer.id
    perf.rated_at = now

    db.add(
        AuditLog(
            actor_id=officer.id,
            action="PO_PERFORMANCE_RATED",
            entity_type="PURCHASE_ORDER",
            entity_id=str(po.id),
            details={"officer_rating": perf.officer_rating},
        )
    )
    db.commit()
    db.refresh(perf)
    return VendorPerformanceOut.model_validate(perf)


# ------------------------------------------ Used by routes: GET /api/v1/vendors/{vendor_id}/scorecard (vendors.py) [READ]
def get_vendor_scorecard(
    db: Session, viewer: User, vendor_id: int
) -> VendorScorecardOut:
    vendor = db.get(Vendor, vendor_id)
    if vendor is None:
        raise AppError(status_code=404, code="NOT_FOUND", message="Vendor not found.")

    viewer_roles = get_user_role_names(db, viewer)
    is_vendor_only = viewer_roles == {UserRole.VENDOR.value}
    if is_vendor_only:
        own_vid, _ = resolve_vendor_context(db, viewer)
        if own_vid != vendor_id:
            raise AppError(status_code=404, code="NOT_FOUND", message="Vendor not found.")

    cutoff_12m = now_utc() - timedelta(days=365)
    rows = list(
        db.scalars(
            select(VendorPerformance)
            .where(
                VendorPerformance.vendor_id == vendor_id,
                VendorPerformance.created_at >= cutoff_12m,
            )
            .order_by(VendorPerformance.created_at.desc())
        ).all()
    )
    orders_12m = len(rows)
    if orders_12m > 0:
        on_time_count = sum(1 for r in rows if r.on_time)
        on_time_pct = round_money(
            (Decimal(on_time_count) * Decimal(100)) / Decimal(orders_12m)
        )
        avg_quality_pct = round_money(
            sum(r.quality_rate for r in rows) / Decimal(orders_12m)
        )
        rated = [r.officer_rating for r in rows if r.officer_rating is not None]
        avg_rating = (
            round_money(Decimal(sum(rated)) / Decimal(len(rated))) if rated else None
        )
        total_disc = sum(r.discrepancy_count for r in rows)
    else:
        on_time_pct = None
        avg_quality_pct = None
        avg_rating = None
        total_disc = 0

    recent_out = [
        VendorPerformanceOut(
            id=r.id,
            purchase_order_id=r.purchase_order_id,
            vendor_id=r.vendor_id,
            on_time=r.on_time,
            quality_rate=r.quality_rate,
            discrepancy_count=r.discrepancy_count,
            officer_rating=r.officer_rating,
            officer_comment=None if is_vendor_only else r.officer_comment,
            rated_by=r.rated_by,
            rated_at=r.rated_at,
            created_at=r.created_at,
        )
        for r in rows[:10]
    ]
    return VendorScorecardOut(
        vendor_id=vendor_id,
        orders_12m=orders_12m,
        on_time_pct=on_time_pct,
        avg_quality_pct=avg_quality_pct,
        avg_rating=avg_rating,
        total_discrepancies_12m=total_disc,
        recent_performances=recent_out,
    )
