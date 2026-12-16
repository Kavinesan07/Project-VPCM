# VPCM Phase 1 — Role & Permission Matrix

Every protected endpoint reads `role`, `vendor_id`, and `is_active` from SQL Server on each request using the `sub` user ID in the JWT access token.

| Endpoint | Public | Vendor | Verification Officer | Procurement Officer | Approver | Admin |
|---|---|---|---|---|---|---|
| `POST /api/v1/auth/register-vendor` | Yes | — | — | — | — | — |
| `POST /api/v1/auth/login` | Yes | Yes | Yes | Yes | Yes | Yes |
| `GET /api/v1/me` | — | Yes | Yes | Yes | Yes | Yes |
| `GET/PATCH /api/v1/vendors/me`, `POST /submit`, `POST /documents` | — | Own | — | — | — | — |
| `GET /api/v1/vendors` | — | — | All | `APPROVED` only | — | All |
| `GET /api/v1/vendors/{id}`, `/versions` | — | Own (`versions`: Own) | Yes | `APPROVED` only (no versions) | — | Yes |
| `POST /vendors/{id}/start-verification` | — | — | Yes | — | — | — |
| `POST /vendors/{id}/documents/{doc_id}/decision`, `/return`, `/approve`, `/reject` | — | — | Assigned Verifier | — | — | — |
| `GET /api/v1/documents/{doc_id}/download` | — | Own | Yes | — | — | Yes |
| `GET /api/v1/categories` | — | Active | Active | Active | Active | Active / All (`include_inactive=true`) |
| `POST /api/v1/categories`, `PATCH /categories/{id}` | — | — | — | — | — | Yes |
| `POST /api/v1/requirements`, `PATCH /requirements/{id}`, transitions, invitations | — | — | — | Owner | — | — |
| `GET /api/v1/requirements`, `GET /requirements/{id}` | — | Invited & non-DRAFT | — | Yes | Yes | Yes |
| `GET /api/v1/requirements/{id}/quotations`, `PUT .../scores`, `POST .../recommend` | — | — | — | Owner (sealed until close) | — | — |
| `GET /api/v1/invitations`, `POST /invitations/{id}/quotation`, `GET/PATCH/POST /quotations/{id}...` | — | Own invitation/quote | — | — | — | — |
| `GET /api/v1/quotations/{id}/file/download` | — | Own | — | Owner (after close) | Yes (after close) | Yes (after close) |
| `GET /api/v1/purchases` | — | — | — | Yes | Pending & `amount <= limit` | Yes |
| `POST /api/v1/purchases/{id}/approve`, `/reject` | — | — | — | — | Within `approval_limit`, not recommender, once per purchase | — |
| `POST /api/v1/purchases/{id}/purchase-order` | — | — | — | Requirement Owner (`APPROVED` only) | — | — |
| `GET /api/v1/purchase-orders`, `/{id}` | — | Own POs | — | Yes | Yes | Yes |
| `GET/POST/PATCH /api/v1/admin/users`, `GET /api/v1/audit-logs` | — | — | — | — | — | Yes |
| `GET /api/v1/dashboard` | — | Role Counts | Role Counts | Role Counts | Role Counts | Role Counts |
