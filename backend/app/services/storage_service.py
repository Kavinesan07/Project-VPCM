import io
from pathlib import Path
from uuid import uuid4

import cloudinary
import cloudinary.uploader
import httpx

from app.core.config import settings
from app.core.exceptions import AppError
from app.core.jurisdiction import ALLOWED_DOCUMENT_TYPES, MAX_DOCUMENT_BYTES


# ------------------------------------------ Service helper | Used by: services/quotation_service.py, services/vendor_service.py
def validate_upload_file(original_filename: str, content: bytes) -> tuple[str, str]:
    ext = Path(original_filename or "").suffix.lower()
    if ext not in ALLOWED_DOCUMENT_TYPES:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="File upload failed.",
            details=[{"field": "file", "message": "Only PDF, PNG, and JPG files are allowed."}],
        )

    if len(content) == 0 or len(content) > MAX_DOCUMENT_BYTES:
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="File upload failed.",
            details=[{"field": "file", "message": "File size must be between 1 byte and 5 MB."}],
        )

    content_type, magic_prefix = ALLOWED_DOCUMENT_TYPES[ext]
    if not content.startswith(magic_prefix):
        raise AppError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="File upload failed.",
            details=[{"field": "file", "message": "File content does not match its extension."}],
        )

    return ext, content_type


# ------------------------------------------------------------- Internal helper (_configure_cloudinary) | Used by: save_document
def _configure_cloudinary() -> None:
    cloudinary.config(
        cloud_name=settings.CLOUDINARY_CLOUD_NAME.strip(),
        api_key=settings.CLOUDINARY_API_KEY.strip(),
        api_secret=settings.CLOUDINARY_API_SECRET.strip(),
        secure=True,
    )


# ------------------------------------------ Service helper | Used by: services/quotation_service.py, services/vendor_service.py
def save_document(ext: str, content: bytes, subfolder: str = "vendors") -> str:
    """Uploads to Cloudinary when configured; otherwise stores in private UPLOAD_DIR."""
    unique_id = uuid4().hex

    if settings.cloudinary_enabled:
        _configure_cloudinary()
        resource_type = "raw" if ext == ".pdf" else "image"
        public_id = f"{unique_id}{ext}" if resource_type == "raw" else unique_id
        folder = f"{settings.CLOUDINARY_FOLDER.strip('/')}/{subfolder}"

        result = cloudinary.uploader.upload(
            io.BytesIO(content),
            folder=folder,
            public_id=public_id,
            resource_type=resource_type,
            overwrite=False,
        )
        secure_url = result.get("secure_url")
        if not secure_url:
            raise AppError(
                status_code=502,
                code="UPLOAD_FAILED",
                message="Cloud storage upload failed.",
            )
        return str(secure_url)

    upload_dir = Path(settings.UPLOAD_DIR)
    upload_dir.mkdir(parents=True, exist_ok=True)
    stored_filename = f"{subfolder}_{unique_id}{ext}"
    (upload_dir / stored_filename).write_bytes(content)
    return stored_filename


# ------------------------------------------ Service helper | Used by: services/quotation_service.py, services/vendor_service.py
def read_document_bytes(stored_ref: str) -> bytes:
    if stored_ref.startswith(("https://", "http://")):
        try:
            response = httpx.get(stored_ref, timeout=20.0)
            if response.status_code != 200:
                raise AppError(
                    status_code=404,
                    code="NOT_FOUND",
                    message="Document file not found in cloud storage.",
                )
            return response.content
        except httpx.HTTPError as exc:
            raise AppError(
                status_code=502,
                code="DOWNLOAD_FAILED",
                message="Could not retrieve file from cloud storage.",
            ) from exc

    file_path = Path(settings.UPLOAD_DIR) / stored_ref
    if not file_path.is_file():
        raise AppError(status_code=404, code="NOT_FOUND", message="Document file not found.")
    return file_path.read_bytes()


# ------------------------------------------ Service helper | Used by: services/quotation_service.py, services/vendor_service.py
def delete_document_best_effort(stored_ref: str) -> None:
    if stored_ref.startswith(("https://", "http://")):
        return
    file_path = Path(settings.UPLOAD_DIR) / stored_ref
    if file_path.exists():
        file_path.unlink(missing_ok=True)
