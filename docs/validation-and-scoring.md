# VPCM Phase 2 — Validation, Concurrency, Money, Scoring & Compliance Rules

## 1. Input Contract & Password Policy
- Every request schema inherits `StrictRequestModel` (`ConfigDict(extra="forbid")`), rejecting unknown JSON keys with HTTP `422 VALIDATION_ERROR`.
- Passwords (`accept-invite`, `change-password`, internal creation) require `12–72` characters, non-whitespace, must not equal email, and must not appear in `COMMON_PASSWORDS`.
- Account lockout triggers after 10 failed logins in 15 minutes (`429 ACCOUNT_LOCKED`). SlowAPI enforces per-endpoint rate limits returning `429 RATE_LIMITED` with `Retry-After`.

## 2. Sensitive Data & Document Security
- `bank_account_number` is encrypted at rest using Fernet (`FIELD_ENCRYPTION_KEY`) and exposed masked (`****1234`) everywhere except audited `GET /api/v1/vendors/{id}/bank-details?reason=...` (`vendor.bank.view` permission / `SENIOR_FINANCE_APPROVER`).
- Uploaded files (`.pdf`, `.png`, `.jpg`, `.jpeg`, `<= 5 MB`) undergo magic-byte verification and optional Cloudinary or private local storage (`UPLOAD_DIR`).

## 3. Optimistic Locking, Revisions & Audit Immutability
- `vendors` and `requirements` enforce optimistic concurrency via integer `version` (`409 STALE_VERSION` on mismatch) and store full immutable JSON snapshots per change.
- `quotations` enforce one non-superseded active draft/submission per invitation via MSSQL filtered unique index `uq_quotations_active_invitation` (`WHERE status <> 'SUPERSEDED'`).
- `audit_logs`, `vendor_versions`, `requirement_versions`, and `quotation_versions` are protected against `UPDATE`/`DELETE` via MSSQL `trg_*_immutable` triggers.

## 4. Money & Multi-Line Arithmetic
- All money values use MSSQL `NUMERIC(14, 2)` and Python `Decimal` rounded with `ROUND_HALF_UP` to `0.01`.
- Requirement / quotation line totals equal `round_money(unit_price * quantity)` and sum to quotation `total_price`.

## 5. Evaluation Panel Scoring & Tie-Break Rules
- **PRICE score (0–10):** `round(10 * lowest_total_price / quotation_total_price, 2)`
- **MANUAL criterion score (0–10):** Average of non-conflicted evaluator scores on that criterion (`ROUND_HALF_UP` to 2 decimals).
- **Weighted Total (0–100):** Sum across criteria of `(score / 10) * weight`.
- **Tie-Break Order:** (1) higher `weighted_total`, (2) lower `total_price`, (3) earlier `submitted_at`.

## 6. Tiered Approval Policy & Concurrency
Stored in versioned `approval_policies` rows (editable by Admin for future purchases):
1. `<= 100,000.00`: `1` Approver
2. `> 100,000.00` and `<= 500,000.00`: `2` distinct Approvers
3. `> 500,000.00`: `2` distinct Approvers including at least one `SENIOR_FINANCE_APPROVER` (`409 SENIOR_APPROVAL_REQUIRED` otherwise)

`approve_purchase` and `reject_purchase` acquire row-level locks (`with_for_update()`) and enforce `(purchase_id, approval_round, approver_id)` uniqueness.

## 7. Receiving Tolerance, Discrepancies & Performance
- Category `over_delivery_tolerance_pct` (`0–5%`): max accepted = `floor(ordered_qty * (1 + tolerance / 100))` (`422 OVER_RECEIPT` if exceeded).
- Line balance: `accepted_qty + rejected_qty + damaged_qty == received_qty`.
- Open discrepancies (`REPLACEMENT_EXPECTED`, `WRITTEN_OFF`, `CREDIT_AGREED`) block PO closure (`409 OPEN_DISCREPANCIES`).
- On `CLOSED`:
  - `on_time`: final receipt completing PO has `received_on <= delivery_target`
  - `quality_rate`: `(total_accepted / total_received) * 100` (2 decimals)
  - `officer_rating`: `1–5` stars + `10–500` char comment (hidden from vendor scorecard).
