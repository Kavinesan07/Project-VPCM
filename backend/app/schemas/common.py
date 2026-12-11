from datetime import datetime, timezone
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

TrimmedName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)
]


def strip_and_check_len(
    value: str | None, field_name: str, min_len: int, max_len: int
) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} cannot be empty or whitespace only.")
    if len(cleaned) < min_len or len(cleaned) > max_len:
        raise ValueError(f"{field_name} must be between {min_len} and {max_len} characters.")
    return cleaned


def to_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def validate_money(v: Decimal | None, field_name: str) -> Decimal | None:
    if v is None:
        return None
    if v <= Decimal("0") or v > Decimal("9999999.99"):
        raise ValueError(f"{field_name} must be > 0 and <= 9,999,999.99.")
    if v.as_tuple().exponent < -2:
        raise ValueError(f"{field_name} can have at most 2 decimal places.")
    return v


class StrictRequestModel(BaseModel):
    """Base for all incoming JSON request bodies (rejects unknown fields -> 422)."""

    model_config = ConfigDict(extra="forbid")


class ORMResponseModel(BaseModel):
    """Base for outgoing responses mapped from SQLAlchemy models."""

    model_config = ConfigDict(from_attributes=True)
