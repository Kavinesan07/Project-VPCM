# VPCM Phase 2 — Role, Permission & Separation-of-Duty Matrix

Every authenticated request resolves the user's active status and effective RBAC roles/permissions (`roles`, `permissions`, `role_permissions`, `user_roles`) from SQL Server. Multi-role staff assignments and vendor-side `vendor_members` (`OWNER` vs `STAFF`) are supported.

## 1. Role Capabilities Summary

| Role | Primary Responsibilities |
|---|---|
| `VENDOR` (`OWNER` / `STAFF`) | Onboarding draft/docs/change requests (`STAFF` cannot edit bank details, submit, acknowledge POs, submit/revise quotes, or manage members) |
| `VERIFICATION_OFFICER` | Inspects submitted vendors, verifies/rejects KYC docs, approves/rejects profile change requests, recommends compliance decisions |
| `COMPLIANCE_MANAGER` | Issues final onboarding decision (`APPROVE` / `REJECT` / `RETURN_TO_VERIFIER`), approves bank changes, suspends/reinstates vendors |
| `PROCUREMENT_OFFICER` | Creates/publishes requirements & multi-line items, assigns evaluation panels, invites active vendors, recommends purchases, issues/cancels/closes/rates POs, resolves discrepancies |
| `EVALUATOR` | Submits mandatory conflict declarations, views non-conflicted quotations, scores manual criteria, locks submission |
| `APPROVER` | Approves/rejects recommended purchases within configured `approval_limit` |
| `SENIOR_FINANCE_APPROVER` | Co-approves high-value purchases (`> 500,000.00`), audits unmasked vendor bank account numbers (`BANK_DETAILS_VIEWED`) |
| `RECEIVING_OFFICER` | Records multi-line PO receipts with evidence uploads and raises manual discrepancies on assigned POs |
| `AUDITOR` | Read-only oversight across all entities (including `SUPERSEDED` quotations and conflict declarations), audit log search + CSV export |
| `ADMIN` | Manages internal users, role assignments, approval limits, categories & tolerances, approval policies, manual compliance job runs, and audit logs (`audit.read`, `audit.export`) |

## 2. Separation-of-Duty (SoD) Rules Enforced Server-Side (`403 SEPARATION_OF_DUTY` / `403 FORBIDDEN`)

1. **Onboarding Dual Control:** A vendor's Verification Officer (`verifier_id` / `compliance_recommended_by`) cannot execute `POST /vendors/{id}/final-decision` as Compliance Manager.
2. **Requirement Panel Independence:** A requirement owner (`created_by`) cannot sit on that requirement's evaluation panel (`requirement_evaluators`).
3. **Evaluator Approval Independence:** Neither a requirement owner nor an assigned evaluator may approve/reject a purchase arising from that requirement.
4. **Receiving Independence:** A PO's `receiving_officer_id` cannot be its requirement owner or any approver on the underlying purchase.
5. **Admin Self-Protection:** An Admin cannot deactivate themselves, modify their own roles, or alter their own `approval_limit`.
6. **Vendor Conflict Isolation:** An evaluator must submit a conflict declaration before viewing quotations (`403 DECLARATION_REQUIRED`), cannot view or score declared conflicted vendors (`404`), and requires >= 2 non-conflicted evaluators per quotation before recommendation (`409 INSUFFICIENT_EVALUATORS`).

## 3. Core Endpoints Overview

| Area | Endpoints | Allowed Roles |
|---|---|---|
| Auth & Session | `POST /api/v1/auth/login`, `/refresh`, `/logout`, `/verify-email`, `/accept-invite`, `/change-password`, `POST /api/v2/auth/register-vendor` | Public / Token / Authenticated |
| Vendor Compliance | `/vendors/me/*`, `/vendors/{id}/recommend`, `/final-decision`, `/suspend`, `/reinstate`, `/change-requests/*`, `/bank-details`, `/versions/compare`, `/scorecard`, `GET /api/v2/vendors/{id}` | Vendor Owner/Staff, Verifier, Compliance Manager, Senior Finance (`bank-details`), Auditor |
| Procurement & Panel | `/requirements/*`, `/items/*`, `/evaluators`, `/conflict-declarations`, `/evaluations/submit`, `/evaluations/summary`, `/quotations/*`, `/revise` | Procurement Owner, Evaluator, Vendor Owner/Staff, Auditor |
| Approvals, PO & Receiving | `/purchases/*`, `/new-round`, `/purchase-orders/*`, `/acknowledge`, `/cancel`, `/receipts`, `/evidence`, `/discrepancies/*`, `/close`, `/performance/rate` | Approver, Senior Finance Approver, Procurement Owner, Receiving Officer, Vendor Owner, Auditor |
| Admin, Audit & Bell | `/admin/users/*`, `/admin/approval-policy`, `/admin/jobs/compliance-check`, `/audit-logs`, `/audit-logs/export`, `/notifications/*` | Admin, Auditor (Audit Logs + CSV), All Authenticated (Notifications) |
