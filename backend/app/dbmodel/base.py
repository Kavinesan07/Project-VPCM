import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Sequence
from sqlalchemy.dialects.mssql import DATETIME2, NVARCHAR
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.types import TypeDecorator


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class UTCDateTime(TypeDecorator):
    """Stores UTC datetimes in MSSQL DATETIME2(6) and always returns aware UTC."""

    impl = DATETIME2(precision=6)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


class JSONNVarchar(TypeDecorator):
    """MSSQL replacement for PostgreSQL JSONB using NVARCHAR(MAX)."""

    impl = NVARCHAR(None)  # NVARCHAR(MAX)
    cache_ok = True

    def process_bind_param(self, value: Any, dialect: Any) -> str | None:
        if value is None:
            return None
        return json.dumps(value, default=str)

    def process_result_value(self, value: str | None, dialect: Any) -> Any:
        if value is None:
            return None
        return json.loads(value)


# Database sequence for PO numbers: PO-2026-00001
po_number_seq = Sequence("po_number_seq", start=1, increment=1, metadata=Base.metadata)