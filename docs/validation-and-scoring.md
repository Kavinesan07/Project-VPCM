# VPCM Phase 1 — Validation, Concurrency, Money & Scoring Rules

## 1. Input & Error Contract
- All request models use `ConfigDict(extra="forbid")` -> unknown JSON fields return `422 VALIDATION_ERROR`.
- Whitespace-only strings are treated as empty and rejected.
- Unified error envelope:
  ```json
  {
    "error": {
      "code": "VALIDATION_ERROR",
      "message": "Human readable summary.",
      "details": [{ "field": "tax_id", "message": "Specific error." }]
    }
  }
  ```

## 2. Vendor & Document Rules
- `registration_number`: `^RC-\d{6}$` (unique).
- `tax_id`: `^TX\d{9}$` (unique).
- `phone`: `^\+[1-9]\d{7,14}$`.
- `bank_account_number`: `^\d{8,20}$`; masked in API responses and `vendor_versions` snapshots (`****1234`).
- Allowed uploads: `.pdf`, `.png`, `.jpg`, `.jpeg` up to `5 MB`, verified by magic-bytes (`%PDF-`, PNG header, JPEG header) in `app/core/files.py`. Files are stored in Cloudinary when configured or private `UPLOAD_DIR` locally.

## 3. Optimistic Concurrency
- `vendors` and `requirements` carry an integer `version` column (`>= 1`).
- Every `PATCH` requires the client's current `version`. Any mismatch aborts with `409 STALE_VERSION`.

## 4. Money & Rounding
- All monetary columns use SQL Server `NUMERIC(14, 2)` and Python `Decimal`. `float` is never used for money or score calculations.
- Amounts must be `> 0`, `<= 9999999.99`, and at most 2 decimal places.
- Rounding uses `ROUND_HALF_UP` quantized to `0.01`.

## 5. Evaluation Scoring Formula
- Each requirement defines `2–5` criteria (`weight` 1–100 each, sum `= 100`), with **exactly one** `PRICE` criterion and `1–4` `MANUAL` criteria.
- **Automatic PRICE score (0–10):**
  $$\text{price\_score} = \text{round}\left(10 \times \frac{\text{lowest\_total\_price}}{\text{quotation\_total\_price}}, 2\right)$$
- **Manual criterion scores:** integer `0–10` with `10–500` character justification.
- **Weighted Total (0–100):**
  $$\text{weighted\_total} = \text{round}\left(\sum_{c} \frac{\text{score}_c}{10} \times \text{weight}_c, 2\right)$$
- Recommending a quotation with a score below the highest eligible quotation requires a `recommendation_reason` (`30–1000` characters).

## 6. Financial Approval & Purchase Order Sequence
- `amount <= 100,000.00` -> `required_approvals = 1`.
- `amount > 100,000.00` -> `required_approvals = 2` (two distinct approvers, each with `approval_limit >= amount`).
- PO numbers (`PO-YYYY-NNNNN`) are generated atomically from SQL Server sequence `dbo.po_number_seq`.
