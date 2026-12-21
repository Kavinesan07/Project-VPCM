from fastapi import APIRouter

from .routes import (
    admin,
    auth,
    notifications,
    purchases,
    quotations,
    requirements,
    v2_auth,
    v2_vendors,
    vendors,
)

api_router = APIRouter(prefix="/api/v1")

api_router.include_router(auth.router)
api_router.include_router(vendors.router)
api_router.include_router(requirements.router)
api_router.include_router(quotations.router)
api_router.include_router(purchases.router)
api_router.include_router(admin.router)
api_router.include_router(notifications.router)

api_v2_router = APIRouter(prefix="/api/v2")
api_v2_router.include_router(v2_auth.router)
api_v2_router.include_router(v2_vendors.router)
