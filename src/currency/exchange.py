"""
Клиент для получения курсов валют.

Использует бесплатный API: https://github.com/fawazahmed0/exchange-api
"""
import logging
from datetime import datetime
from decimal import Decimal
from typing import Optional

import httpx

from src.config import (
    EXCHANGE_PRIMARY_URL,
    EXCHANGE_FALLBACK_URL,
    EXCHANGE_CACHE_TTL_SECONDS,
)

logger = logging.getLogger(__name__)


class ExchangeRateClient:
    """Клиент для получения курсов валют с кэшированием."""

    def __init__(self, cache_ttl: int = EXCHANGE_CACHE_TTL_SECONDS):
        self._cache_ttl = cache_ttl
        self._cache: Optional[dict] = None
        self._cache_time: Optional[datetime] = None

    async def get_usd_rub_rate(self) -> Optional[Decimal]:
        """Получить курс USD/RUB."""
        if self._is_cache_valid():
            rate = self._cache.get("rub")
            return Decimal(str(rate)) if rate else None

        async with httpx.AsyncClient(timeout=10.0) as client:
            for url in [EXCHANGE_PRIMARY_URL, EXCHANGE_FALLBACK_URL]:
                try:
                    resp = await client.get(url)
                    resp.raise_for_status()
                    data = resp.json()

                    self._cache = data.get("usd", {})
                    self._cache_time = datetime.now()

                    rate = self._cache.get("rub")
                    if rate:
                        logger.info(f"Курс USD/RUB: {rate}")
                        return Decimal(str(rate))

                except httpx.HTTPError as e:
                    logger.warning(f"Ошибка запроса к {url}: {e}")
                    continue

        logger.error("Не удалось получить курс USD/RUB")
        return None

    def _is_cache_valid(self) -> bool:
        if not self._cache_time or not self._cache:
            return False
        elapsed = (datetime.now() - self._cache_time).total_seconds()
        return elapsed < self._cache_ttl


# Глобальный экземпляр клиента
_exchange_client: Optional[ExchangeRateClient] = None


def get_exchange_client() -> ExchangeRateClient:
    """Получить глобальный экземпляр клиента курсов валют."""
    global _exchange_client
    if _exchange_client is None:
        _exchange_client = ExchangeRateClient()
    return _exchange_client
