import re
from decimal import ROUND_HALF_UP, Decimal

JURISDICTION_NAME = "Demoland"

REGISTRATION_NUMBER_RE = re.compile(r"^RC-\d{6}$")
TAX_ID_RE = re.compile(r"^TX\d{9}$")
PHONE_E164_RE = re.compile(r"^\+[1-9]\d{7,14}$")
BANK_ACCOUNT_RE = re.compile(r"^\d{8,20}$")

MAX_DOCUMENT_BYTES = 5 * 1024 * 1024  # 5 MB

# Magic-byte prefixes allowed for uploads (§4.3)
ALLOWED_DOCUMENT_TYPES = {
    ".pdf": ("application/pdf", b"%PDF"),
    ".png": ("image/png", b"\x89PNG"),
    ".jpg": ("image/jpeg", b"\xff\xd8\xff"),
    ".jpeg": ("image/jpeg", b"\xff\xd8\xff"),
}


# ------------------------ Core (Masks bank account number showing last 4 digits only) || Used by: schemas/vendor.py, seed.py, services/vendor_service.py
def mask_bank_account(account_number: str | None) -> str | None:
    if not account_number:
        return None
    return f"****{account_number[-4:]}"


# ------------------------ Core (Rounds monetary Decimal values to 2 decimal places) || Used by: services/quotation_service.py, services/requirement_service.py
def round_money(value: Decimal | int | str) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
