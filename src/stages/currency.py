"""
Модуль конвертации валют RUB → USD.

Использует Exchange Rate API для получения актуального курса.
Кэширует курс на 1 час для снижения нагрузки на API.
"""
import asyncio
import time
from decimal import Decimal
from typing import Optional

import aiohttp
import structlog


logger = structlog.get_logger(__name__)

# Кэш курса
_rate_cache: Optional[Decimal] = None
_rate_cache_time: float = 0.0
_CACHE_TTL_SECONDS: float = 3600.0  # 1 час
_rate_lock = asyncio.Lock()


async def get_usd_rate() -> Decimal:
    """
    Получить курс USD/RUB (сколько рублей за 1 доллар).

    Кэширует результат на 1 час. Thread-safe через asyncio.Lock.

    Returns:
        Курс USD/RUB (например, Decimal('90.5') означает 90.5 рублей за 1 доллар)
    """
    global _rate_cache, _rate_cache_time

    async with _rate_lock:
        # Проверяем кэш внутри Lock
        if _rate_cache is not None and (time.time() - _rate_cache_time) < _CACHE_TTL_SECONDS:
            return _rate_cache

        # Запрашиваем курс через API
        url = "https://api.exchangerate-api.com/v4/latest/USD"

        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(url, timeout=aiohttp.ClientTimeout(total=10)) as response:
                    if response.status == 200:
                        data = await response.json()
                        rate = Decimal(str(data["rates"]["RUB"]))

                        # Обновляем кэш
                        _rate_cache = rate
                        _rate_cache_time = time.time()

                        logger.info("exchange_rate_updated", rate=float(rate))
                        return rate
                    else:
                        logger.warning(
                            "exchange_api_error",
                            status=response.status,
                            fallback=True,
                        )
                        return _get_fallback_rate()
        except Exception as e:
            logger.warning(
                "exchange_api_exception",
                error=str(e),
                fallback=True,
            )
            return _get_fallback_rate()


def _get_fallback_rate() -> Decimal:
    """Возвращает fallback курс если API недоступен."""
    # Если есть кэшированный курс — используем его даже если устарел
    if _rate_cache is not None:
        return _rate_cache
    # Иначе используем примерный курс
    return Decimal("90.0")


def rub_to_usd(rub_amount: int | float | Decimal, rate: Decimal) -> Decimal:
    """
    Конвертировать рубли в доллары.

    Args:
        rub_amount: Сумма в рублях
        rate: Курс USD/RUB (сколько рублей за 1 доллар)

    Returns:
        Сумма в долларах (Decimal с 2 знаками после запятой)
    """
    if rub_amount is None or rate is None or rate == 0:
        return Decimal("0.00")

    amount = Decimal(str(rub_amount))
    result = amount / rate

    # Округляем до 2 знаков
    return result.quantize(Decimal("0.01"))


async def convert_price_rub_to_usd(rub_price: int | float | Decimal | None) -> Optional[Decimal]:
    """
    Конвертировать цену из рублей в доллары.

    Удобная функция которая сама получает курс и конвертирует.

    Args:
        rub_price: Цена в рублях (или None)

    Returns:
        Цена в долларах (или None если входная цена None)
    """
    if rub_price is None:
        return None

    rate = await get_usd_rate()
    return rub_to_usd(rub_price, rate)


def clear_cache() -> None:
    """Очистить кэш курса (для тестов)."""
    global _rate_cache, _rate_cache_time
    _rate_cache = None
    _rate_cache_time = 0.0
