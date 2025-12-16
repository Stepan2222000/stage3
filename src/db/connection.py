"""
Connection pools для PostgreSQL.

Реализует: @scenario:infrastructure:database-schema
Validates: US-1
"""

import asyncpg
import logging
from typing import Optional

from ..config import KB_DB_CONFIG, SMART_DB_CONFIG, DBConfig

logger = logging.getLogger(__name__)


class ConnectionPool:
    """Singleton connection pools для Knowledge Base и Smart таблицы."""

    _kb_pool: Optional[asyncpg.Pool] = None
    _smart_pool: Optional[asyncpg.Pool] = None

    @classmethod
    async def _create_pool(cls, config: DBConfig) -> asyncpg.Pool:
        """
        Создание пула соединений.

        Args:
            config: Конфигурация БД

        Returns:
            asyncpg.Pool
        """
        dsn = f"postgresql://{config.user}:{config.password}@{config.host}:{config.port}/{config.database}"

        pool = await asyncpg.create_pool(
            dsn=dsn,
            min_size=config.min_size,
            max_size=config.max_size,
            command_timeout=60,
        )

        return pool

    @classmethod
    async def get_kb_pool(cls) -> asyncpg.Pool:
        """
        Пул для Knowledge Base (import_validation).

        Returns:
            asyncpg.Pool для Knowledge Base
        """
        if cls._kb_pool is None:
            cls._kb_pool = await cls._create_pool(KB_DB_CONFIG)
            logger.info(
                f"KB pool created: {KB_DB_CONFIG.host}:{KB_DB_CONFIG.port}/{KB_DB_CONFIG.database}"
            )
        return cls._kb_pool

    @classmethod
    async def get_smart_pool(cls) -> asyncpg.Pool:
        """
        Пул для Smart таблицы (parts_info.smart).

        Returns:
            asyncpg.Pool для Smart таблицы
        """
        if cls._smart_pool is None:
            cls._smart_pool = await cls._create_pool(SMART_DB_CONFIG)
            logger.info(
                f"Smart pool created: {SMART_DB_CONFIG.host}:{SMART_DB_CONFIG.port}/{SMART_DB_CONFIG.database}"
            )
        return cls._smart_pool

    @classmethod
    async def close_all(cls) -> None:
        """Закрытие всех пулов соединений."""
        if cls._kb_pool:
            await cls._kb_pool.close()
            cls._kb_pool = None
            logger.info("KB pool closed")

        if cls._smart_pool:
            await cls._smart_pool.close()
            cls._smart_pool = None
            logger.info("Smart pool closed")

    @classmethod
    def reset(cls) -> None:
        """Сброс пулов (для тестирования)."""
        cls._kb_pool = None
        cls._smart_pool = None


# Удобные алиасы
async def get_kb_pool() -> asyncpg.Pool:
    """Получить пул для Knowledge Base."""
    return await ConnectionPool.get_kb_pool()


async def get_smart_pool() -> asyncpg.Pool:
    """Получить пул для Smart таблицы."""
    return await ConnectionPool.get_smart_pool()
