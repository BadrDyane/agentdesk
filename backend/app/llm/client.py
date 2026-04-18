"""
Thin async OpenAI client using direct REST calls via httpx.
Returns a uniform response shape with cost calculated at call time.
"""
import logging
import time
import asyncio
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import httpx

from app.config import settings
from app.llm.pricing import calculate_cost

logger = logging.getLogger(__name__)


@dataclass
class LLMResponse:
    content: str
    model: str
    tokens_in: int
    tokens_out: int
    cost_usd: Decimal
    latency_ms: int
    raw: dict[str, Any]

@dataclass
class EmbeddingResponse:
    vectors: list[list[float]]
    model: str
    tokens_in: int
    cost_usd: Decimal
    latency_ms: int


class LLMClient:
    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: float = 60.0,
    ) -> None:
        self._api_key = api_key or settings.openai_api_key
        self._base_url = (base_url or settings.openai_base_url).rstrip("/")
        self._timeout = timeout

    async def complete(
        self,
        model: str,
        messages: list[dict[str, str]],
        response_format: dict | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        max_retries: int = 3,
    ) -> LLMResponse:
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
        }
        if response_format is not None:
            payload["response_format"] = response_format
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens

        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

        last_error = None
        for attempt in range(1, max_retries + 1):
            try:
                start = time.perf_counter()
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    r = await client.post(
                        f"{self._base_url}/chat/completions",
                        json=payload,
                        headers=headers,
                    )
                latency_ms = int((time.perf_counter() - start) * 1000)

                if r.status_code != 200:
                    logger.error(
                        "LLM call failed",
                        extra={"status": r.status_code, "body": r.text[:500], "model": model},
                    )
                    r.raise_for_status()

                data = r.json()
                content = data["choices"][0]["message"]["content"]
                usage = data.get("usage", {})
                tokens_in = usage.get("prompt_tokens", 0)
                tokens_out = usage.get("completion_tokens", 0)
                cost = calculate_cost(model, tokens_in, tokens_out)

                logger.info(
                    "LLM call",
                    extra={
                        "model": model,
                        "tokens_in": tokens_in,
                        "tokens_out": tokens_out,
                        "cost_usd": str(cost),
                        "latency_ms": latency_ms,
                        "attempt": attempt,
                    },
                )

                return LLMResponse(
                    content=content,
                    model=model,
                    tokens_in=tokens_in,
                    tokens_out=tokens_out,
                    cost_usd=cost,
                    latency_ms=latency_ms,
                    raw=data,
                )

            except (httpx.RemoteProtocolError, httpx.ConnectError, httpx.ReadError, httpx.ReadTimeout) as e:
                last_error = e
                wait = attempt * 2  # 2s, 4s, 6s
                logger.warning(
                    "LLM call transient error, retrying",
                    extra={
                        "model": model,
                        "attempt": attempt,
                        "max_retries": max_retries,
                        "error": str(e),
                        "wait_seconds": wait,
                    },
                )
                if attempt < max_retries:
                    import asyncio
                    await asyncio.sleep(wait)

        raise last_error
    
    async def embed(
        self,
        model: str,
        texts: list[str],
        max_retries: int = 3,
    ) -> EmbeddingResponse:
        """Generate embeddings for a batch of texts."""
        payload = {"model": model, "input": texts}
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

        last_error = None
        for attempt in range(1, max_retries + 1):
            try:
                start = time.perf_counter()
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    r = await client.post(
                        f"{self._base_url}/embeddings",
                        json=payload,
                        headers=headers,
                    )
                latency_ms = int((time.perf_counter() - start) * 1000)

                if r.status_code != 200:
                    logger.error(
                        "Embedding call failed",
                        extra={"status": r.status_code, "body": r.text[:500], "model": model},
                    )
                    r.raise_for_status()

                data = r.json()
                vectors = [item["embedding"] for item in data["data"]]
                usage = data.get("usage", {})
                tokens_in = usage.get("prompt_tokens", 0)
                cost = calculate_cost(model, tokens_in, 0)

                logger.info(
                    "Embedding call",
                    extra={
                        "model": model,
                        "tokens_in": tokens_in,
                        "n_vectors": len(vectors),
                        "cost_usd": str(cost),
                        "latency_ms": latency_ms,
                        "attempt": attempt,
                    },
                )

                return EmbeddingResponse(
                    vectors=vectors,
                    model=model,
                    tokens_in=tokens_in,
                    cost_usd=cost,
                    latency_ms=latency_ms,
                )

            except (httpx.RemoteProtocolError, httpx.ConnectError, httpx.ReadError, httpx.ReadTimeout) as e:
                last_error = e
                wait = attempt * 2
                logger.warning(
                    "Embedding call transient error, retrying",
                    extra={
                        "model": model,
                        "attempt": attempt,
                        "max_retries": max_retries,
                        "error": str(e),
                        "wait_seconds": wait,
                    },
                )
                if attempt < max_retries:
                    import asyncio
                    await asyncio.sleep(wait)

        raise last_error