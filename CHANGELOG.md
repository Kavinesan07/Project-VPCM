# Changelog

## v2.0.0 — Phase 2 (Advanced Compliance, Delivery & Hardening)
- **RBAC & Separation of Duty:** Added 10 normalized roles (`roles`, `permissions`, `role_permissions`, `user_roles`) and server-side SoD enforcement across onboarding, evaluation panels, approvals, receiving, and admin actions.
- **Two-Step Onboarding & Ongoing Compliance:** Added Verification Officer recommendation + Compliance Manager final decision, vendor team invites (`OWNER` / `STAFF`), document expiry tracking + `compliance_check` daily job (`ACTIVE` <-> `RESTRICTED` / `SUSPENDED`), and dual-verified Profile/Bank change requests.
- **Line Items, Revisions & Panel Evaluation:** Added `requirement_items`, `quotation_items`, pre-deadline `POST /quotations/{id}/revise` (`SUPERSEDED` history + filtered unique index), 2–3 evaluator panels, conflict-of-interest declarations, score averaging, tie-breaking, and version comparison (`/versions/compare`).
- **Tiered Approval Policy & Delivery Lifecycle:** Added versioned 3-band `approval_policies` (with Senior Finance band & `.with_for_update()` locking), PO acknowledgement/cancellation, multi-line receipts with over-delivery tolerance, automatic/manual discrepancies + resolutions, PO closure, `VendorPerformance`, and 12-month scorecards.
- **Security, Audit, API v2 & Notifications:** Added Fernet bank encryption at rest, audited unmasked bank view, in-memory access tokens + rotating SHA-256 refresh cookies + CSRF, email verification & lockout, SlowAPI rate limits, `X-Request-ID`, MSSQL immutability triggers, Auditor CSV export with formula escaping, `/api/v2/vendors/{id}`, `/api/v2/auth/register-vendor`, and in-app notification bell.

## v1.0.0 — Phase 1 (Core Onboarding & Procurement)
- Delivered MSSQL schema & Alembic setup, vendor registration & onboarding drafts, document uploads (local / Cloudinary), verification officer workflow, requirements & sealed quotations, weighted scoring & purchase recommendations, 1-or-2 approver workflow, immutable PO issuance (`dbo.po_number_seq`), and React + Bootstrap UI.
