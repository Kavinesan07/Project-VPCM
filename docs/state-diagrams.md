# VPCM Phase 2 — State Diagrams

All workflow state transitions are validated server-side in the service layer. Invalid transitions return HTTP `409 INVALID_TRANSITION`.

## 1. Vendor Onboarding & Compliance State Machine

```mermaid
stateDiagram-v2
    [*] --> DRAFT : POST /auth/register-vendor (v1 or v2)
    DRAFT --> SUBMITTED : POST /vendors/me/submit (OWNER only; email verified in v2)
    SUBMITTED --> UNDER_VERIFICATION : POST /vendors/{id}/start-verification
    UNDER_VERIFICATION --> NEEDS_CORRECTION : POST /vendors/{id}/return
    UNDER_VERIFICATION --> REJECTED : POST /vendors/{id}/reject (verifier early reject)
    UNDER_VERIFICATION --> PENDING_COMPLIANCE_DECISION : POST /vendors/{id}/recommend (APPROVE / REJECT)
    NEEDS_CORRECTION --> SUBMITTED : POST /vendors/me/submit
    PENDING_COMPLIANCE_DECISION --> UNDER_VERIFICATION : POST /vendors/{id}/final-decision (RETURN_TO_VERIFIER)
    PENDING_COMPLIANCE_DECISION --> ACTIVE : POST /vendors/{id}/final-decision (APPROVE, different user)
    PENDING_COMPLIANCE_DECISION --> REJECTED : POST /vendors/{id}/final-decision (REJECT, different user)
    ACTIVE --> RESTRICTED : Daily compliance_check job (document expired)
    RESTRICTED --> ACTIVE : Renewal document verified (automatic reinstatement)
    ACTIVE --> SUSPENDED : POST /vendors/{id}/suspend (Compliance Manager)
    RESTRICTED --> SUSPENDED : POST /vendors/{id}/suspend (Compliance Manager)
    SUSPENDED --> ACTIVE : POST /vendors/{id}/reinstate (Compliance Manager + valid docs)
```

- Only `ACTIVE` (or legacy `APPROVED`) vendors may be invited or create/revise/submit quotations.
- `APPROVED` Phase 1 vendors are migrated to `ACTIVE` by Alembic revision `827df0771850`.
- Profile changes (`PROFILE` / `BANK`) use `vendor_change_requests`; `BANK` changes require both Verification Officer approval and Compliance Manager approval before taking effect.

## 2. Requirement, Evaluation & Approval Lifecycle

```mermaid
stateDiagram-v2
    [*] --> DRAFT : POST /requirements (1-20 items + 2-5 criteria)
    DRAFT --> PUBLISHED : POST /requirements/{id}/publish (>=2 invited ACTIVE vendors, valid deadline)
    PUBLISHED --> UNDER_EVALUATION : POST /requirements/{id}/close-quotations (>=1 submitted quote)
    UNDER_EVALUATION --> PENDING_APPROVAL : POST /requirements/{id}/recommend (all panel evaluators submitted, >=2 non-conflicted per quote)
    PENDING_APPROVAL --> UNDER_EVALUATION : POST /purchases/{id}/reject -> POST /purchases/{id}/new-round
    PENDING_APPROVAL --> APPROVED : POST /purchases/{id}/approve (Band 1/2/3 + Senior Finance if > 500k)
    APPROVED --> ORDERED : POST /purchases/{id}/purchase-order (vendor ACTIVE + Receiving Officer assigned)
    DRAFT --> CANCELLED : POST /requirements/{id}/cancel
    PUBLISHED --> CANCELLED : POST /requirements/{id}/cancel
    UNDER_EVALUATION --> CANCELLED : POST /requirements/{id}/cancel
```

## 3. Quotation Revision State Machine

- `DRAFT -> SUBMITTED`: `POST /quotations/{id}/submit` (Vendor `OWNER` only; locked upon submission).
- `SUBMITTED -> SUPERSEDED`: `POST /quotations/{id}/revise` while requirement is `PUBLISHED` and before deadline; creates next `DRAFT` revision (`uq_quotations_active_invitation` enforces a single non-superseded row per invitation).

## 4. Purchase Order & Delivery Lifecycle

```mermaid
stateDiagram-v2
    [*] --> ISSUED : POST /purchases/{id}/purchase-order
    ISSUED --> ACKNOWLEDGED : POST /purchase-orders/{id}/acknowledge (Vendor OWNER; overdue flag > 5 days)
    ISSUED --> CANCELLED : POST /purchase-orders/{id}/cancel (Procurement Owner; 0 receipts)
    ACKNOWLEDGED --> CANCELLED : POST /purchase-orders/{id}/cancel (Procurement Owner; 0 receipts)
    ACKNOWLEDGED --> PARTIALLY_RECEIVED : POST /purchase-orders/{id}/receipts (outstanding > 0)
    ACKNOWLEDGED --> FULLY_RECEIVED : POST /purchase-orders/{id}/receipts (all items outstanding = 0)
    PARTIALLY_RECEIVED --> PARTIALLY_RECEIVED : Additional receipt or discrepancy write-off
    PARTIALLY_RECEIVED --> FULLY_RECEIVED : Final receipt or discrepancy write-off completes items
    FULLY_RECEIVED --> CLOSED : POST /purchase-orders/{id}/close (no open discrepancies; computes VendorPerformance)
```



short note for roles 


VENDOR -> Registers, verifies email, submits company/bank KYC + 3 documents.

  
VERIFICATION_OFFICER -> Verifies documents & recommends approval/correction.

  
COMPLIANCE_MANAGER -> Gives final ACTIVE approval (also approves bank/profile change requests).

  
PROCUREMENT_OFFICER -> Creates requirement + weighted criteria, invites ACTIVE vendors, optionally sets panel, publishes.

  
VENDOR -> Submits sealed quotation (+ optional proof file) before deadline.

  
EVALUATOR (min 2 if panel assigned) -> Officer closes quotations -> evaluators file Conflict of Interest & score 0–10 (or Officer scores directly if panel is empty).

  
PROCUREMENT_OFFICER -> Recommends highest weighted_total bid.

  
APPROVER / SENIOR_FINANCE_APPROVER -> Approves within spend tier (<=100k: 1 approver, 100k–500k: 2 approvers, >500k: 2 approvers + Senior Finance).

  
PROCUREMENT_OFFICER -> VENDOR -> Officer issues immutable PO-YYYY-NNNNN & assigns Receiver; Vendor acknowledges PO.

  
RECEIVING_OFFICER -> PROCUREMENT_OFFICER -> Logs delivery receipts & discrepancies; Officer resolves issues, closes PO & rates vendor (with ADMIN managing setup/jobs and AUDITOR monitoring read-only audit_logs + CSV export).