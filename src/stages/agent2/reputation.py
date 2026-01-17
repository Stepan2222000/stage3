"""Reputation API client for Agent 2."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Dict, Optional

import httpx

from src.stages.agent2.settings import Agent2Config


@dataclass(frozen=True)
class ReputationResult:
    ok: bool
    status_code: Optional[int]
    payload: Dict[str, Any]
    response_text: Optional[str]
    error: Optional[str]
    attempts: int


async def report_invalid(
    config: Agent2Config,
    ebay_item_id: str,
    seller_name: str,
) -> ReputationResult:
    """Call Reputation API for fake/quality rejects."""
    url = f"{config.reputation_api_url}/api/v1/report/invalid"
    payload = {
        "validations": [
            {
                "ebay_number": ebay_item_id,
                "seller_name": seller_name.lower(),
            }
        ]
    }

    attempts = 0
    last_error = None
    timeout = config.reputation_api_timeout

    for attempt in range(config.reputation_api_retry_attempts + 1):
        attempts = attempt + 1
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.post(url, json=payload)
            if response.status_code == 422:
                return ReputationResult(
                    ok=False,
                    status_code=response.status_code,
                    payload=payload,
                    response_text=response.text,
                    error="validation_error",
                    attempts=attempts,
                )
            if response.status_code in {429, 500, 502, 503, 504}:
                last_error = f"status_{response.status_code}"
            elif 200 <= response.status_code < 300:
                return ReputationResult(
                    ok=True,
                    status_code=response.status_code,
                    payload=payload,
                    response_text=response.text,
                    error=None,
                    attempts=attempts,
                )
            else:
                return ReputationResult(
                    ok=False,
                    status_code=response.status_code,
                    payload=payload,
                    response_text=response.text,
                    error=f"status_{response.status_code}",
                    attempts=attempts,
                )
        except httpx.RequestError as exc:
            last_error = str(exc)

        if attempt < config.reputation_api_retry_attempts:
            delay = config.reputation_api_retry_base_delay * (2 ** attempt)
            await asyncio.sleep(delay)

    return ReputationResult(
        ok=False,
        status_code=None,
        payload=payload,
        response_text=None,
        error=last_error or "unknown_error",
        attempts=attempts,
    )
