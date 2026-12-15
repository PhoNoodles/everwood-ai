"""Version 1 of the business API. Feature routers are included here."""

from fastapi import APIRouter

from app.api.errors import ErrorResponse
from app.api.v1 import chat, documents, knowledge, migration, search

router = APIRouter(
    prefix="/api/v1",
    responses={422: {"model": ErrorResponse}, 500: {"model": ErrorResponse}},
)

router.include_router(chat.router)
router.include_router(knowledge.router)
router.include_router(documents.router)
router.include_router(search.router)
router.include_router(migration.router)
