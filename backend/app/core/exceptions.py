from typing import Any


# ------------------------ Core (Structured HTTP domain exception (code, message, details)) || Used by: __init__.py, core/dependencies.py, core/passwords.py, core/permissions.py (+more)
class AppError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: list[dict[str, Any]] | None = None,
    ) -> None:
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or []
        super().__init__(message)