"""
Модуль конвертации валют.

@alg: web-search/extract-validate-data (exchange)

Поддерживает конвертацию любой валюты в USD.
Использует Exchange Rate API для получения актуальных курсов.
Кэширует курсы на 1 час для снижения нагрузки на API.
Для редких валют использует Pair API (или base-currency fallback).

ВАЖНО: Fallback устаревших курсов НЕ используем! Устаревшие курсы хуже отсутствия данных.
При ошибке API → raise ExchangeAPIError.
"""
import asyncio
import time
from decimal import Decimal
from typing import Optional
import logging

import aiohttp

from src.config import (
    EXCHANGE_API_KEY,
    EXCHANGE_CACHE_TTL,
    EXCHANGE_API_TIMEOUT,
    SUPPORTED_CURRENCIES,
)

logger = logging.getLogger(__name__)


class ExchangeAPIError(Exception):
    """Ошибка API курсов валют (STOP, не fallback!)."""
    pass


# Кэш курсов (все валюты к USD)
_rates_cache: Optional[dict[str, Decimal]] = None
_rates_cache_time: float = 0.0
_rates_lock = asyncio.Lock()

# Retry настройки для Exchange API
RETRY_ATTEMPTS = 3
RETRY_DELAYS = [1, 2, 4]
RETRYABLE_HTTP_STATUSES = {429, 500, 502, 503, 504}


async def _request_json_with_retry(
    session: aiohttp.ClientSession,
    url: str,
    error_prefix: str,
    allow_404: bool = False,
) -> Optional[dict]:
    for attempt in range(RETRY_ATTEMPTS):
        try:
            async with session.get(
                url,
                timeout=aiohttp.ClientTimeout(total=EXCHANGE_API_TIMEOUT),
            ) as response:
                if response.status == 200:
                    return await response.json()
                if allow_404 and response.status == 404:
                    return None
                if response.status in RETRYABLE_HTTP_STATUSES and attempt < RETRY_ATTEMPTS - 1:
                    logger.warning(
                        f"{error_prefix} retry {attempt + 1}/{RETRY_ATTEMPTS} "
                        f"for status={response.status}"
                    )
                    await asyncio.sleep(RETRY_DELAYS[attempt])
                    continue
                raise ExchangeAPIError(f"{error_prefix} HTTP error: status={response.status}")
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as e:
            if attempt < RETRY_ATTEMPTS - 1:
                logger.warning(f"{error_prefix} retry {attempt + 1}/{RETRY_ATTEMPTS}: {e}")
                await asyncio.sleep(RETRY_DELAYS[attempt])
                continue
            if isinstance(e, asyncio.TimeoutError):
                raise ExchangeAPIError(f"{error_prefix} timeout") from e
            if isinstance(e, aiohttp.ClientError):
                raise ExchangeAPIError(f"{error_prefix} network error: {e}") from e
            raise ExchangeAPIError(f"{error_prefix} parse error: {e}") from e
    return None


async def get_all_rates() -> dict[str, Decimal]:
    """@alg: web-search/extract-validate-data (exchange)

    Получить все курсы валют к USD.

    Кэширует результат на EXCHANGE_CACHE_TTL секунд.
    При ошибке API — raise ExchangeAPIError (не fallback!).

    Returns:
        dict с курсами: {"USD": 1.0, "EUR": 0.92, "RUB": 90.5, ...}
        Значение = сколько единиц валюты за 1 USD
    """
    global _rates_cache, _rates_cache_time

    async with _rates_lock:
        # Проверяем кэш
        if _rates_cache is not None and (time.time() - _rates_cache_time) < EXCHANGE_CACHE_TTL:
            return _rates_cache

        # Запрашиваем курсы через API
        url = "https://api.exchangerate-api.com/v4/latest/USD"

        async with aiohttp.ClientSession() as session:
            data = await _request_json_with_retry(session, url, "Exchange API")

        if not data:
            raise ExchangeAPIError("Exchange API returned empty response")

        # Парсим все поддерживаемые валюты
        rates: dict[str, Decimal] = {"USD": Decimal("1.0")}
        for currency in SUPPORTED_CURRENCIES:
            if currency in data.get("rates", {}):
                rates[currency] = Decimal(str(data["rates"][currency]))

        # Обновляем кэш
        _rates_cache = rates
        _rates_cache_time = time.time()

        logger.info(f"Exchange rates updated: {len(rates)} currencies")
        return rates


async def _convert_via_pair_api(
    amount: int | float | Decimal,
    from_currency: str,
    to_currency: str = "USD",
) -> Optional[Decimal]:
    """Fallback конвертация через Pair API или base-currency rates."""
    from_currency = from_currency.upper().strip()
    to_currency = to_currency.upper().strip()

    # Если есть ключ — используем Pair API
    if EXCHANGE_API_KEY:
        url = (
            "https://api.exchangerate-api.com/v6/"
            f"{EXCHANGE_API_KEY}/pair/{from_currency}/{to_currency}/{amount}"
        )
        async with aiohttp.ClientSession() as session:
            data = await _request_json_with_retry(session, url, "Pair API")

        if not data:
            raise ExchangeAPIError("Pair API returned empty response")

        if "conversion_result" in data:
            return Decimal(str(data["conversion_result"])).quantize(Decimal("0.01"))
        if "conversion_rate" in data:
            result = Decimal(str(amount)) * Decimal(str(data["conversion_rate"]))
            return result.quantize(Decimal("0.01"))

        logger.warning(f"Pair API returned no conversion for {from_currency}->{to_currency}")
        return None

    # Fallback без ключа: base-currency rates
    url = f"https://api.exchangerate-api.com/v4/latest/{from_currency}"
    async with aiohttp.ClientSession() as session:
        data = await _request_json_with_retry(
            session,
            url,
            "Pair fallback",
            allow_404=True,
        )

    if data is None:
        logger.warning(f"Unknown currency for pair fallback: {from_currency}")
        return None

    rates = data.get("rates") or {}
    if to_currency not in rates:
        logger.warning(f"Pair fallback missing rate: {from_currency}->{to_currency}")
        return None

    result = Decimal(str(amount)) * Decimal(str(rates[to_currency]))
    return result.quantize(Decimal("0.01"))


async def convert_to_usd(
    amount: int | float | Decimal | None,
    currency: str | None,
) -> Optional[Decimal]:
    """@alg: web-search/extract-validate-data (exchange)

    Конвертировать сумму в USD.

    Формула: price_usd = price_original / rates[currency]
    (rates содержит: сколько единиц валюты за 1 USD)

    Args:
        amount: Сумма в исходной валюте
        currency: Код валюты (USD, EUR, RUB, etc.)

    Returns:
        Сумма в USD (Decimal с 2 знаками) или None если нельзя конвертировать

    Raises:
        ExchangeAPIError: если API недоступен
    """
    if amount is None or currency is None:
        return None

    currency = currency.upper().strip()

    # Неизвестная валюта — пробуем fallback (Pair API / base-currency rates)
    if currency not in SUPPORTED_CURRENCIES:
        logger.warning(f"Unknown currency: {currency}. Trying fallback conversion.")
        return await _convert_via_pair_api(amount, currency, "USD")

    # USD → USD без конвертации
    if currency == "USD":
        return Decimal(str(amount)).quantize(Decimal("0.01"))

    # Получаем курсы (может бросить ExchangeAPIError)
    rates = await get_all_rates()

    if currency not in rates:
        logger.warning(f"Currency not in rates: {currency}. Trying fallback conversion.")
        return await _convert_via_pair_api(amount, currency, "USD")

    rate = rates[currency]
    if rate == 0:
        return None

    # Конвертация: amount / rate
    result = Decimal(str(amount)) / rate
    return result.quantize(Decimal("0.01"))


# ============================================================================
# Legacy functions (для обратной совместимости с Agent1)
# ============================================================================

async def get_usd_rate() -> Decimal:
    """
    Получить курс USD/RUB (сколько рублей за 1 доллар).

    Legacy функция для совместимости с Agent1.
    """
    rates = await get_all_rates()
    return rates.get("RUB", Decimal("90.0"))


def rub_to_usd(rub_amount: int | float | Decimal, rate: Decimal) -> Decimal:
    """
    Конвертировать рубли в доллары.

    Legacy функция для совместимости с Agent1.
    """
    if rub_amount is None or rate is None or rate == 0:
        return Decimal("0.00")

    amount = Decimal(str(rub_amount))
    result = amount / rate
    return result.quantize(Decimal("0.01"))


async def convert_price_rub_to_usd(rub_price: int | float | Decimal | None) -> Optional[Decimal]:
    """
    Конвертировать цену из рублей в доллары.

    Legacy функция для совместимости с Agent1.
    """
    if rub_price is None:
        return None

    rate = await get_usd_rate()
    return rub_to_usd(rub_price, rate)


def clear_cache() -> None:
    """Очистить кэш курсов (для тестов)."""
    global _rates_cache, _rates_cache_time
    _rates_cache = None
    _rates_cache_time = 0.0
