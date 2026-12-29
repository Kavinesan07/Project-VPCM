from datetime import UTC, datetime


# ------------------------ Core (UTC clock helper (overridable in tests)) || Used by: services/purchase_service.py, services/quotation_service.py, services/requirement_service.py
def now_utc() -> datetime:
    """Single server-time source for deadline checks (easy to monkeypatch in tests)."""
    return datetime.now(UTC)
