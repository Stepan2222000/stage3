"""
Database connection pool.
"""
import asyncio
import asyncpg
import structlog
from decimal import Decimal
from typing import Optional
from pathlib import Path

from ..config import config

logger = structlog.get_logger(__name__)

# Глобальный пул соединений
_pool: Optional[asyncpg.Pool] = None
_pool_lock: Optional[asyncio.Lock] = None


async def get_pool() -> asyncpg.Pool:
    """
    Получить или создать connection pool.
    Защита от race condition через asyncio.Lock.
    """
    global _pool, _pool_lock

    # Ленивая инициализация Lock
    if _pool_lock is None:
        _pool_lock = asyncio.Lock()

    # Double-checked locking
    if _pool is not None:
        return _pool

    async with _pool_lock:
        if _pool is None:
            _pool = await asyncpg.create_pool(
                host=config.DB_HOST,
                port=config.DB_PORT,
                database=config.DB_NAME,
                user=config.DB_USER,
                password=config.DB_PASSWORD,
                min_size=config.DB_MIN_POOL_SIZE,
                max_size=config.DB_MAX_POOL_SIZE,
            )
            logger.info("database_pool_created", host=config.DB_HOST, db=config.DB_NAME)
        return _pool


async def close_pool(timeout: float = 5.0) -> None:
    """
    Закрыть connection pool с таймаутом.

    При превышении таймаута принудительно завершает соединения через terminate().
    Это предотвращает зависание на 60+ секунд при незакрытых соединениях.

    Args:
        timeout: Максимальное время ожидания закрытия (секунды)
    """
    global _pool, _pool_lock
    if _pool is not None:
        try:
            await asyncio.wait_for(_pool.close(), timeout=timeout)
        except asyncio.TimeoutError:
            logger.warning(
                "database_pool_close_timeout",
                timeout=timeout,
                message="Terminating pool forcefully"
            )
            _pool.terminate()
        _pool = None
        _pool_lock = None  # Сброс Lock для возможности пересоздания пула
        logger.info("database_pool_closed")


async def init_schema() -> None:
    """Инициализировать схему из schema.sql."""
    pool = await get_pool()
    schema_path = Path(__file__).parent / "schema.sql"
    if schema_path.exists():
        async with pool.acquire() as conn:
            await conn.execute(schema_path.read_text())
        logger.info("schema_initialized")


async def load_min_prices_from_cache(
    pool: asyncpg.Pool,
    smart_articles: list[str]
) -> dict[str, Decimal]:
    """
    Загружает min_price_avito_usd из кэша для списка артикулов.

    Args:
        pool: asyncpg connection pool
        smart_articles: список артикулов

    Returns:
        dict[smart_article, min_price_avito_usd]
    """
    if not smart_articles:
        return {}

    query = """
        SELECT smart_article, min_price_avito_usd
        FROM smart_article_status
        WHERE smart_article = ANY($1)
          AND min_price_avito_usd IS NOT NULL
    """

    result = {}
    async with pool.acquire() as conn:
        rows = await conn.fetch(query, smart_articles)
        for row in rows:
            result[row["smart_article"]] = row["min_price_avito_usd"]

    logger.debug(
        "min_prices_loaded_from_cache",
        requested=len(smart_articles),
        found=len(result),
    )
    return result
