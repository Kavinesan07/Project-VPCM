from contextvars import ContextVar

_request_id_var: ContextVar[str | None] = ContextVar("vpcm_request_id", default=None)
_ip_address_var: ContextVar[str | None] = ContextVar("vpcm_ip_address", default=None)
_user_agent_var: ContextVar[str | None] = ContextVar("vpcm_user_agent", default=None)


# ----------------------------------------------- Core (Stores per-request IP & User-Agent in ContextVar) || Used by: __init__.py
def set_request_context(
    *, request_id: str | None, ip_address: str | None, user_agent: str | None
) -> None:
    _request_id_var.set(request_id)
    _ip_address_var.set(ip_address)
    _user_agent_var.set(user_agent[:255] if user_agent else None)


# ------------------------ Core (Reads current request IP & User-Agent for audit logs) || Used by: core/permissions.py, services/audit_helper.py
def get_request_context() -> dict[str, str | None]:
    return {
        "request_id": _request_id_var.get(),
        "ip_address": _ip_address_var.get(),
        "user_agent": _user_agent_var.get(),
    }
