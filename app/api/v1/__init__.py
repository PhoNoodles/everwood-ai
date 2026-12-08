"""Version 1 of the business API. Feature routers are included here."""

from fastapi import APIRouter

from app.api.errors import ErrorResponse

router = APIRouter(
    prefix="/api/v1",
    responses={422: {"model": ErrorResponse}, 500: {"model": ErrorResponse}},
)
