# VPCM Phase 1 — State Diagrams

All transitions are enforced server-side in service-layer transition tables. Any invalid transition returns `409 INVALID_TRANSITION`.

## 1. Vendor Onboarding State Machine

```mermaid
stateDiagram-v2
    [*] --> DRAFT : POST /auth/register-vendor
    DRAFT --> SUBMITTED : POST /vendors/me/submit
    SUBMITTED --> UNDER_VERIFICATION : POST /vendors/{id}/start-verification
    UNDER_VERIFICATION --> NEEDS_CORRECTION : POST /vendors/{id}/return
    UNDER_VERIFICATION --> APPROVED : POST /vendors/{id}/approve
    UNDER_VERIFICATION --> REJECTED : POST /vendors/{id}/reject
    NEEDS_CORRECTION --> SUBMITTED : POST /vendors/me/submit (returns to same verifier)
    APPROVED --> [*]
    REJECTED --> [*]
```

- `PATCH /vendors/me` (with optimistic `version` check) is allowed only in `DRAFT` and `NEEDS_CORRECTION`.
- Submitting requires all mandatory profile fields, `declaration_accepted=true`, and current `REGISTRATION_CERTIFICATE`, `TAX_CERTIFICATE`, and `BANK_PROOF` uploads.
- Approving requires all 3 current documents to be `VERIFIED`.

## 2. Requirement & Procurement Lifecycle

```mermaid
stateDiagram-v2
    [*] --> DRAFT : POST /requirements
    DRAFT --> PUBLISHED : POST /requirements/{id}/publish (>=2 invited APPROVED vendors, valid deadline >= +24h)
    PUBLISHED --> UNDER_EVALUATION : POST /requirements/{id}/close-quotations (server time >= deadline, >=1 submitted quote)
    UNDER_EVALUATION --> PENDING_APPROVAL : POST /requirements/{id}/recommend (all submitted quotes scored)
    PENDING_APPROVAL --> UNDER_EVALUATION : POST /purchases/{id}/reject (rejected quote cannot be re-recommended)
    PENDING_APPROVAL --> APPROVED : POST /purchases/{id}/approve (1 approval <= 100k; 2 approvals > 100k)
    APPROVED --> ORDERED : POST /purchases/{id}/purchase-order
    DRAFT --> CANCELLED : POST /requirements/{id}/cancel
    PUBLISHED --> CANCELLED : POST /requirements/{id}/cancel
    UNDER_EVALUATION --> CANCELLED : POST /requirements/{id}/cancel
```

## 3. Quotation & Purchase States

- **Quotation:** `DRAFT -> SUBMITTED` (locked once submitted; deadline enforced by server clock).
- **Purchase:** `PENDING_APPROVAL -> APPROVED` (once `approvals_received >= required_approvals`) or `PENDING_APPROVAL -> REJECTED` (single rejection ends round).
