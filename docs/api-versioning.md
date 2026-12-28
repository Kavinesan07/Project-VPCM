# VPCM API Versioning Policy

## Supported Versions

- **`/api/v1/*`** — Frozen backward-compatible v1 surface (Phase 1 + additive Phase 2 endpoints and optional fields).
- **`/api/v2/*`** — Reshaped v2 API surface sharing underlying domain services with v1 (string IDs, structured status & compliance objects, 12-month vendor performance scorecard, hypermedia links).
- Any unversioned `/api/v3/*` (or unknown version prefix) returns standard HTTP `404` JSON error format via the global exception handler.

## Breaking vs. Non-Breaking Changes

### Breaking Changes (Require a New Major Version)
- Removing or renaming an existing request or response field
- Changing a field's type or semantic meaning
- Adding a new required request field
- Changing HTTP status codes on existing success/error contracts
- Removing or renaming enum values

### Non-Breaking Changes (Allowed in Current Version)
- Adding new optional request fields with backward-compatible defaults
- Adding new response fields
- Adding new endpoints

## Snapshot Freeze & Service Sharing
- `docs/openapi-v1.json` captures the baseline v1 OpenAPI contract.
- `app/routes/v2_auth.py` and `app/routes/v2_vendors.py` mount separate v2 routers and Pydantic schemas while calling the same shared services (`auth_service`, `vendor_service`).

## Deprecation Policy
- Deprecated versions must return `Deprecation` and `Sunset` HTTP response headers.
- A deprecated API version remains supported for a minimum of **6 months** from the deprecation announcement date.

## Curl Examples

### API v1 (`GET /api/v1/vendors/{id}`)
```bash
curl -H "Authorization: Bearer <ACCESS_TOKEN>" \
  http://localhost:8000/api/v1/vendors/17
```

### API v2 (`GET /api/v2/vendors/{id}`)
```bash
curl -H "Authorization: Bearer <ACCESS_TOKEN>" \
  http://localhost:8000/api/v2/vendors/17
```
