"""
Database connection pool.
"""
import asyncpg
import structlog
from typing import Optional
from pathlib import Path

from ..config import config

logger = structlog.get_logger(__name__)

# Глобальный пул соединений
_pool: Optional[asyncpg.Pool] = None


async def get_pool() -> asyncpg.Pool:
    """Получить или создать connection pool."""
    global _pool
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
    import asyncio
    global _pool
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
        logger.info("database_pool_closed")


async def init_schema() -> None:
    """Инициализировать схему из schema.sql."""
    pool = await get_pool()
    schema_path = Path(__file__).parent / "schema.sql"
    if schema_path.exists():
        async with pool.acquire() as conn:
            await conn.execute(schema_path.read_text())
        logger.info("schema_initialized")
