from fastapi import APIRouter

from .routes import auth, quotations, requirements, vendors

api_router = APIRouter(prefix="/api/v1")

api_router.include_router(auth.router)
api_router.include_router(vendors.router)
api_router.include_router(requirements.router)
api_router.include_router(quotations.router)
