from typing import Any

import httpx
from pydantic import BaseModel, ValidationError

from app.repositories.usage import Limited, Usage, current, track


class OllamaUnavailableError(Exception):
    """Raised when the Ollama server cannot be reached."""


class OllamaTimeoutError(Exception):
    """Raised when an Ollama request exceeds its timeout."""


class OllamaResponseError(Exception):
    """Raised when Ollama returns an unsuccessful or invalid response."""


class OllamaMessage(BaseModel):
    role: str
    content: str


class OllamaChatResponse(BaseModel):
    model: str
    message: OllamaMessage
    done: bool


class OllamaClient:
    def __init__(
        self,
        base_url: str,
        model: str,
        client: httpx.AsyncClient,
        num_ctx: int,
        num_predict: int,
        keep_alive: str,
        think: bool,
    ) -> None:
        # Initialize instance attributes
        self.base_url = base_url
        self.model = model
        self.client = client
        self.num_ctx = num_ctx
        self.num_predict = num_predict
        self.keep_alive = keep_alive
        self.think = think
        # Match Groq. None restores the model default for evaluation only.
        self.grounded_temperature: float | None = 0

    async def generate_answer(self, question: str, *, system: str = "") -> str:
        async with track("generate", "ollama", self.model) as usage:
            return await self._generate(question, system, usage)

    async def _generate(self, question: str, system: str, usage: Usage) -> str:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {
                    "role": "user",
                    "content": question,
                }
            ],
            "stream": False,
            "think": self.think,
            "keep_alive": self.keep_alive,
            "options": {
                "num_ctx": self.num_ctx,
                "num_predict": self.num_predict,
            },
        }

        if system:
            payload["messages"] = [
                {"role": "system", "content": system},
                {"role": "user", "content": question},
            ]
            payload["format"] = "json"
            if self.grounded_temperature is not None:
                payload["options"]["temperature"] = self.grounded_temperature
        url = f"{self.base_url}/api/chat"

        try:
            response = await self.client.post(url, json=payload)
            usage.response(response)
            if usage.cooldown and current.get():
                raise Limited(usage.cooldown, True)
            response.raise_for_status()
        except httpx.ConnectError as error:
            raise OllamaUnavailableError("Ollama is unavailable") from error
        except httpx.TimeoutException as error:
            raise OllamaTimeoutError("Ollama request timed out") from error
        except httpx.HTTPStatusError as error:
            raise OllamaResponseError(
                f"Ollama returned HTTP {error.response.status_code}"
            ) from error
        except httpx.TransportError as error:
            raise OllamaUnavailableError("Ollama is unavailable") from error

        try:
            result = OllamaChatResponse.model_validate_json(response.text)
        except ValidationError as error:
            raise OllamaResponseError("Ollama returned an invalid response") from error

        if not result.done or not result.message.content.strip():
            raise OllamaResponseError("Incomplete generation")
        return result.message.content
