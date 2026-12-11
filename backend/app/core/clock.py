from datetime import datetime, timezone


def now_utc() -> datetime:
    """Single server-time source for deadline checks (easy to monkeypatch in tests)."""
    return datetime.now(timezone.utc)
