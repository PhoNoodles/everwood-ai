from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.api.v1.knowledge import authenticate, bearer
from app.core.config import Environment
from app.providers.ollama import (
    OllamaClient,
    OllamaResponseError,
    OllamaTimeoutError,
    OllamaUnavailableError,
)
from app.repositories.usage import api_account

router = APIRouter(tags=["chat"])


class ChatRequest(BaseModel):
    request_message: str = Field(min_length=1, max_length=4000)


class ChatResponse(BaseModel):
    response_message: str


@router.post("/chat")
async def chat(body: ChatRequest, request: Request) -> ChatResponse:
    if (
        request.app.state.pool
        or request.app.state.settings.environment is Environment.PRODUCTION
    ):
        auth = await bearer(request)
        if not auth:
            raise HTTPException(401, "Authentication required")
        async with api_account(await authenticate(request, auth), "direct", admin=True):
            return await direct(body, request)
    return await direct(body, request)


async def direct(body: ChatRequest, request: Request) -> ChatResponse:
    ollama_client: OllamaClient = request.app.state.ollama_client
    try:
        answer = await ollama_client.generate_answer(question=body.request_message)
    except OllamaUnavailableError as error:
        raise HTTPException(
            status_code=503,
            detail="AI service is temporarily unavailable. Please try again later.",
        ) from error
    except OllamaTimeoutError as error:
        raise HTTPException(
            status_code=504,
            detail="AI service took too long to respond. Please try again.",
        ) from error
    except OllamaResponseError as error:
        raise HTTPException(
            status_code=502,
            detail="AI service encountered an error. Please try again later.",
        ) from error

    return ChatResponse(response_message=answer)
