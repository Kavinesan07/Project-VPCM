from fastapi import APIRouter

from .routes import auth, vendors

api_router = APIRouter(prefix="/api/v1")

api_router.include_router(auth.router)
api_router.include_router(vendors.router)
