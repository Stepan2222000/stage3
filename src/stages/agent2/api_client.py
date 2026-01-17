"""VLM API client for Agent 2."""

from __future__ import annotations

import asyncio
from typing import Any, Dict, Optional

import httpx

try:  # Prefer async client if available
    from openai import AsyncOpenAI as OpenAIClient  # type: ignore
    _ASYNC_OPENAI = True
except Exception:  # pragma: no cover - fallback for older clients
    from openai import OpenAI as OpenAIClient  # type: ignore

    _ASYNC_OPENAI = False

from src.stages.agent2.settings import Agent2Config


class VLMCallError(RuntimeError):
    pass


def _is_retryable(exc: Exception) -> bool:
    if isinstance(exc, (httpx.TimeoutException, httpx.RequestError)):
        return True
    # Best-effort check for OpenAI-compatible errors
    status = getattr(exc, "status_code", None) or getattr(exc, "http_status", None)
    if status in {429, 500, 502, 503, 504}:
        return True
    return False


class Agent2VLMClient:
    def __init__(self, config: Agent2Config) -> None:
        self._config = config
        self._semaphore = asyncio.Semaphore(config.vlm_max_concurrent)
        self._client = OpenAIClient(
            api_key=config.vlm_api_key,
            base_url=config.vlm_base_url or None,
        )

    async def call_vlm(self, system_prompt: str, user_content: list[dict[str, Any]]) -> str:
        """@alg: agent-2-call-vlm

        Call VLM with retry logic.
        """
        async with self._semaphore:
            return await self._call_with_retry(system_prompt, user_content)

    async def _call_with_retry(self, system_prompt: str, user_content: list[dict[str, Any]]) -> str:
        """@alg: agent-2-vlm-retry

        Retry on transient VLM errors.
        """
        last_exc: Optional[Exception] = None
        for attempt in range(self._config.vlm_retry_attempts + 1):
            try:
                payload = {
                    "model": self._config.vlm_model,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_content},
                    ],
                    "response_format": {"type": "json_object"},
                }

                if self._config.vlm_max_tokens is not None:
                    payload["max_tokens"] = self._config.vlm_max_tokens
                if self._config.vlm_temperature is not None:
                    payload["temperature"] = self._config.vlm_temperature
                if self._config.vlm_thinking_budget is not None:
                    payload.setdefault("extra_body", {})
                    payload["extra_body"]["thinking_budget"] = self._config.vlm_thinking_budget
                if self._config.vlm_deployment_id:
                    payload["extra_body"] = payload.get("extra_body", {})
                    payload["extra_body"]["deployment_id"] = self._config.vlm_deployment_id

                if _ASYNC_OPENAI:
                    response = await self._client.chat.completions.create(
                        timeout=self._config.vlm_timeout,
                        **payload,
                    )
                else:  # pragma: no cover
                    response = await asyncio.to_thread(
                        self._client.chat.completions.create,
                        timeout=self._config.vlm_timeout,
                        **payload,
                    )

                content = response.choices[0].message.content
                if not content:
                    raise VLMCallError("Empty VLM response content")
                return content
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                if not _is_retryable(exc) or attempt >= self._config.vlm_retry_attempts:
                    break
                delay = self._config.vlm_retry_base_delay * (2 ** attempt)
                await asyncio.sleep(delay)

        raise VLMCallError(str(last_exc) if last_exc else "VLM call failed")
