"""
Подключение к PostgreSQL через asyncpg.
"""
import logging
from typing import Optional

import asyncpg

from src.config import SMART_DB_DSN, VALIDATION_DB_DSN, VALIDATION_DB_SCHEMA

logger = logging.getLogger(__name__)

# Глобальный пул подключений к БД parts_info (таблица smart)
_smart_pool: Optional[asyncpg.Pool] = None

# Глобальный пул подключений к БД ebay_validation_info (схема kb)
_validation_pool: Optional[asyncpg.Pool] = None


async def get_smart_db_pool() -> asyncpg.Pool:
    """
    Получить пул подключений к БД parts_info.

    Создаёт пул при первом вызове, возвращает существующий при последующих.
    """
    global _smart_pool

    if _smart_pool is None:
        logger.info("Создание пула подключений к parts_info...")
        _smart_pool = await asyncpg.create_pool(
            dsn=SMART_DB_DSN,
            min_size=1,
            max_size=10,
            command_timeout=30,
        )
        logger.info("Пул подключений к parts_info создан")

    return _smart_pool


async def close_smart_db_pool() -> None:
    """Закрыть пул подключений."""
    global _smart_pool

    if _smart_pool is not None:
        # terminate() вместо close() — не ждёт завершения соединений
        _smart_pool.terminate()
        _smart_pool = None
        logger.info("Пул подключений к parts_info закрыт")


async def find_smart_by_article(article: str) -> Optional[str]:
    """
    Найти smart_article по артикулу в таблице smart.

    Поиск в колонке артикул (массив VARCHAR[]).

    Args:
        article: Артикул для поиска (например '34116761280')

    Returns:
        smart_article если найден, иначе None
    """
    pool = await get_smart_db_pool()

    # Поиск в массиве артикулов
    query = "SELECT smart FROM smart WHERE $1 = ANY(артикул)"

    async with pool.acquire() as conn:
        row = await conn.fetchrow(query, article)

    if row:
        return row["smart"]

    return None


# =============================================================================
# БД ebay_validation_info (основная рабочая БД, схема kb)
# =============================================================================


async def get_validation_db_pool() -> asyncpg.Pool:
    """
    Получить пул подключений к БД ebay_validation_info.
    Устанавливает search_path на схему kb.
    """
    global _validation_pool

    if _validation_pool is None:
        logger.info("Создание пула подключений к ebay_validation_info...")

        async def init_connection(conn: asyncpg.Connection) -> None:
            await conn.execute(f"SET search_path TO {VALIDATION_DB_SCHEMA}, public")

        _validation_pool = await asyncpg.create_pool(
            dsn=VALIDATION_DB_DSN,
            min_size=1,
            max_size=10,
            command_timeout=30,
            init=init_connection,
        )
        logger.info(f"Пул подключений создан (схема: {VALIDATION_DB_SCHEMA})")

    return _validation_pool


async def close_validation_db_pool() -> None:
    """Закрыть пул подключений к ebay_validation_info."""
    global _validation_pool

    if _validation_pool is not None:
        _validation_pool.terminate()
        _validation_pool = None
        logger.info("Пул подключений к ebay_validation_info закрыт")
