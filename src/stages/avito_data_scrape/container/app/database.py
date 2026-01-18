"""
Database Module для Avito Image Scraper.

Реализует:
- Singleton connection pool (asyncpg)
- Атомарный захват задач (FOR UPDATE SKIP LOCKED)
- Атомарный захват прокси (FOR UPDATE SKIP LOCKED)
- CRUD операции для tasks, listings, images, proxies

Validates: REQ-DB-002, REQ-DB-003, REQ-DB-004, REQ-DB-005
"""

import asyncio
import asyncpg
import os
import json
import logging
from typing import Optional, List, Dict, Any
from datetime import datetime, timezone

from .models import Task, TaskStatus, Listing, Image, Proxy, TaskData, ValidationStatus

# Настройка логирования
logger = logging.getLogger(__name__)


class Database:
    """
    Singleton класс для работы с PostgreSQL через asyncpg.

    Использует connection pool для эффективного управления соединениями.
    Все методы для атомарных операций используют FOR UPDATE SKIP LOCKED.
    """

    _pool: Optional[asyncpg.Pool] = None
    _pool_lock: Optional[asyncio.Lock] = None

    # Конфигурация загружается из ENV (передаётся через docker-compose)
    # Все значения ОБЯЗАТЕЛЬНЫ — захардкоженные дефолты см. в docker-compose.yml
    # ВАЖНО: Каждый воркер (subprocess) имеет СВОЙ пул соединений!
    # При 15 воркерах: 15 * min_size = минимум соединений к БД
    # Поэтому min_size=2 для subprocess'а (heartbeat + основные операции)
    # max_size=5 для пиковых нагрузок (параллельные операции в одном воркере)

    @classmethod
    async def get_pool(cls) -> asyncpg.Pool:
        """
        Получение singleton connection pool.

        Создаёт pool при первом вызове, возвращает существующий при последующих.
        Защита от race condition через asyncio.Lock.

        Returns:
            asyncpg.Pool: Connection pool для PostgreSQL

        Raises:
            ConnectionError: Если не удалось подключиться к БД
        """
        # Ленивая инициализация Lock (безопасно в single-threaded asyncio)
        if cls._pool_lock is None:
            cls._pool_lock = asyncio.Lock()

        # Double-checked locking: быстрый путь без Lock если пул уже создан
        if cls._pool is not None:
            return cls._pool

        async with cls._pool_lock:
            # Повторная проверка под Lock
            if cls._pool is None:
                config = cls._get_config()
                try:
                    cls._pool = await asyncpg.create_pool(
                        host=config["host"],
                        port=config["port"],
                        database=config["database"],
                        user=config["user"],
                        password=config["password"],
                        min_size=config["min_size"],
                        max_size=config["max_size"],
                        command_timeout=config["command_timeout"],
                    )
                    logger.info(
                        f"Connection pool created: {config['host']}:{config['port']}/{config['database']}"
                    )
                except Exception as e:
                    logger.error(f"Failed to create connection pool: {e}")
                    raise ConnectionError(f"Cannot connect to database: {e}")
            return cls._pool

    @classmethod
    def _get_config(cls) -> Dict[str, Any]:
        """
        Получение конфигурации из ENV.

        Все значения передаются через docker-compose.yml.
        Централизованная конфигурация: src/config.py
        """
        return {
            "host": os.getenv("DB_HOST", "81.30.105.134"),
            "port": int(os.getenv("DB_PORT", "5401")),
            "database": os.getenv("DB_NAME", "ebay_validation_info"),
            "user": os.getenv("DB_USER", "admin"),
            "password": os.getenv("DB_PASSWORD", "Password123"),
            "min_size": int(os.getenv("DB_POOL_MIN", "2")),
            "max_size": int(os.getenv("DB_POOL_MAX", "5")),
            "command_timeout": int(os.getenv("DB_TIMEOUT", "60")),
        }

    @classmethod
    async def close_pool(cls, timeout: float = 5.0) -> None:
        """
        Закрытие connection pool с таймаутом.

        Args:
            timeout: Максимальное время ожидания в секундах
        """
        if cls._pool is not None:
            try:
                await asyncio.wait_for(cls._pool.close(), timeout=timeout)
            except asyncio.TimeoutError:
                logger.warning(f"Pool close timed out after {timeout}s, terminating")
                cls._pool.terminate()
            cls._pool = None
            cls._pool_lock = None  # Сброс Lock для возможности пересоздания пула
            logger.info("Connection pool closed")

    # ========================================
    # Task Operations (REQ-DB-002)
    # ========================================

    @classmethod
    async def acquire_task(cls, worker_id: str) -> Optional[Task]:
        """@alg: avito-worker/acquire-task
        Атомарный захват задачи из очереди.

        Использует FOR UPDATE SKIP LOCKED для предотвращения конфликтов
        между воркерами на разных серверах.

        Args:
            worker_id: Идентификатор воркера

        Returns:
            Task или None если нет доступных задач

        Validates: REQ-DB-002-1, REQ-DB-002-2, REQ-DB-002-3
        """
        pool = await cls.get_pool()

        async with pool.acquire() as conn:
            async with conn.transaction():
                # Атомарный захват с FOR UPDATE SKIP LOCKED
                row = await conn.fetchrow(
                    """
                    SELECT id, articulum, avito_item_id, status,
                           attempts, last_error, worker_id, heartbeat_at, created_at, updated_at
                    FROM image_scraper.tasks
                    WHERE status = 'pending'
                    ORDER BY created_at ASC
                    LIMIT 1
                    FOR UPDATE SKIP LOCKED
                    """
                )

                if row is None:
                    return None

                # Обновление статуса на processing
                await conn.execute(
                    """
                    UPDATE image_scraper.tasks
                    SET status = 'processing',
                        worker_id = $1,
                        heartbeat_at = NOW()
                    WHERE id = $2
                    """,
                    worker_id,
                    row["id"],
                )

                # Возвращаем обновлённую задачу
                task = Task.from_row(dict(row))
                task.status = TaskStatus.PROCESSING
                task.worker_id = worker_id
                task.heartbeat_at = datetime.now(timezone.utc)

                logger.info(f"Worker {worker_id} acquired task {task.id}")
                return task

    @classmethod
    async def update_task_status(
        cls,
        task_id: int,
        status: TaskStatus,
        last_error: Optional[str] = None,
        increment_attempts: bool = False,
    ) -> None:
        """
        Обновление статуса задачи.

        Args:
            task_id: ID задачи
            status: Новый статус
            last_error: Текст ошибки (опционально)
            increment_attempts: Увеличить счётчик попыток

        Validates: REQ-DB-002-4
        """
        pool = await cls.get_pool()

        # Определяем worker_id: сбрасываем только для pending
        clear_worker = status == TaskStatus.PENDING

        if increment_attempts:
            await pool.execute(
                """
                UPDATE image_scraper.tasks
                SET status = $1,
                    last_error = $2,
                    attempts = attempts + 1,
                    worker_id = CASE WHEN $4 THEN NULL ELSE worker_id END
                WHERE id = $3
                """,
                status.value,
                last_error,
                task_id,
                clear_worker,
            )
        else:
            await pool.execute(
                """
                UPDATE image_scraper.tasks
                SET status = $1,
                    last_error = $2,
                    worker_id = CASE WHEN $4 THEN NULL ELSE worker_id END
                WHERE id = $3
                """,
                status.value,
                last_error,
                task_id,
                clear_worker,
            )

        logger.debug(f"Task {task_id} status updated to {status.value}")

    @classmethod
    async def update_heartbeat(cls, task_id: int) -> None:
        """
        Обновление heartbeat задачи.

        Args:
            task_id: ID задачи

        Validates: REQ-DB-004-1
        """
        pool = await cls.get_pool()
        await pool.execute(
            """
            UPDATE image_scraper.tasks
            SET heartbeat_at = NOW()
            WHERE id = $1
            """,
            task_id,
        )

    @classmethod
    async def get_stuck_tasks(cls, timeout_minutes: int = 5) -> List[int]:
        """
        Поиск зависших задач (heartbeat старше timeout).

        Args:
            timeout_minutes: Таймаут в минутах

        Returns:
            Список ID зависших задач (отсортированы по heartbeat_at ASC —
            сначала самые старые)

        Validates: REQ-DB-004-2
        """
        pool = await cls.get_pool()
        rows = await pool.fetch(
            """
            SELECT id
            FROM image_scraper.tasks
            WHERE status = 'processing'
            AND heartbeat_at < NOW() - INTERVAL '1 minute' * $1
            ORDER BY heartbeat_at ASC
            """,
            timeout_minutes,
        )
        return [row["id"] for row in rows]

    @classmethod
    async def reset_stuck_tasks(cls, task_ids: List[int], timeout_minutes: int = 5) -> int:
        """
        Возврат зависших задач в очередь.

        Использует повторную проверку условия heartbeat_at для защиты
        от race condition (задача могла обновить heartbeat между
        get_stuck_tasks и reset_stuck_tasks).

        Args:
            task_ids: Список ID задач
            timeout_minutes: Таймаут heartbeat в минутах (для повторной проверки)

        Returns:
            Количество сброшенных задач

        Validates: REQ-DB-004-3
        """
        if not task_ids:
            return 0

        pool = await cls.get_pool()
        # Повторная проверка условий для защиты от race condition:
        # - status = 'processing' — задача не была завершена воркером
        # - heartbeat_at < NOW() - timeout — heartbeat не был обновлён
        result = await pool.execute(
            """
            UPDATE image_scraper.tasks
            SET status = 'pending',
                worker_id = NULL
            WHERE id = ANY($1)
            AND status = 'processing'
            AND heartbeat_at < NOW() - INTERVAL '1 minute' * $2
            """,
            task_ids,
            timeout_minutes,
        )

        count = int(result.split()[-1])
        if count > 0:
            logger.warning(f"Reset {count} stuck tasks (requested {len(task_ids)}): {task_ids[:10]}")
        elif task_ids:
            logger.info(f"No tasks reset (race condition avoided for {len(task_ids)} tasks)")
        return count

    # ========================================
    # Proxy Operations (REQ-DB-003)
    # ========================================

    @classmethod
    async def acquire_proxy(cls, worker_id: str) -> Optional[Proxy]:
        """
        Атомарный захват прокси из пула.

        Использует FOR UPDATE SKIP LOCKED для предотвращения конфликтов.

        Args:
            worker_id: Идентификатор воркера

        Returns:
            Proxy или None если нет доступных прокси

        Validates: REQ-DB-003-1, REQ-DB-003-2
        """
        pool = await cls.get_pool()

        async with pool.acquire() as conn:
            async with conn.transaction():
                # Атомарный захват с FOR UPDATE SKIP LOCKED
                row = await conn.fetchrow(
                    """
                    SELECT id, proxy_address, is_blocked, is_in_use, worker_id, updated_at
                    FROM image_scraper.proxies
                    WHERE is_blocked = FALSE AND is_in_use = FALSE
                    ORDER BY id ASC
                    LIMIT 1
                    FOR UPDATE SKIP LOCKED
                    """
                )

                if row is None:
                    return None

                # Обновление статуса на in_use
                await conn.execute(
                    """
                    UPDATE image_scraper.proxies
                    SET is_in_use = TRUE,
                        worker_id = $1
                    WHERE id = $2
                    """,
                    worker_id,
                    row["id"],
                )

                proxy = Proxy.from_row(dict(row))
                proxy.is_in_use = True
                proxy.worker_id = worker_id

                logger.info(f"Worker {worker_id} acquired proxy {proxy.id}")
                return proxy

    @classmethod
    async def block_proxy(cls, proxy_id: int) -> None:
        """
        Блокировка прокси навсегда (403/407).

        Args:
            proxy_id: ID прокси

        Validates: REQ-DB-003-3
        """
        pool = await cls.get_pool()
        await pool.execute(
            """
            UPDATE image_scraper.proxies
            SET is_blocked = TRUE,
                is_in_use = FALSE,
                worker_id = NULL
            WHERE id = $1
            """,
            proxy_id,
        )
        logger.warning(f"Proxy {proxy_id} blocked permanently")

    @classmethod
    async def release_proxy(cls, proxy_id: int) -> None:
        """
        Освобождение прокси (без блокировки).

        Args:
            proxy_id: ID прокси

        Validates: REQ-DB-003-4
        """
        pool = await cls.get_pool()
        await pool.execute(
            """
            UPDATE image_scraper.proxies
            SET is_in_use = FALSE,
                worker_id = NULL
            WHERE id = $1
            """,
            proxy_id,
        )
        logger.debug(f"Proxy {proxy_id} released")

    @classmethod
    async def get_proxy_stats(cls) -> Dict[str, int]:
        """
        Статистика по прокси.

        Returns:
            Dict с ключами: total, available, blocked, in_use
        """
        pool = await cls.get_pool()
        row = await pool.fetchrow(
            """
            SELECT
                COUNT(*) AS total,
                COUNT(*) FILTER (WHERE NOT is_blocked AND NOT is_in_use) AS available,
                COUNT(*) FILTER (WHERE is_blocked) AS blocked,
                COUNT(*) FILTER (WHERE is_in_use) AS in_use
            FROM image_scraper.proxies
            """
        )
        return dict(row)

    # ========================================
    # Listing Operations (REQ-PAR-002)
    # ========================================

    @classmethod
    async def save_listing(cls, listing_data: Dict[str, Any]) -> int:
        """
        Сохранение листинга в БД.

        Args:
            listing_data: Dict с данными листинга

        Returns:
            ID созданного листинга
        """
        pool = await cls.get_pool()
        row = await pool.fetchrow(
            """
            INSERT INTO image_scraper.listings
                (task_id, avito_item_id, articulum, title, price,
                 description, seller_name, characteristics)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
            RETURNING id
            """,
            listing_data["task_id"],
            listing_data["avito_item_id"],
            listing_data["articulum"],
            listing_data.get("title"),
            listing_data.get("price"),
            listing_data.get("description"),
            listing_data.get("seller_name"),
            json.dumps(listing_data.get("characteristics", {})),
        )
        return row["id"]

    # ========================================
    # Image Operations (REQ-PAR-002)
    # ========================================

    @classmethod
    async def save_image(
        cls,
        listing_id: int,
        image_order: int,
        image_data: bytes,
        image_hash: str,
    ) -> Optional[int]:
        """
        Сохранение изображения с дедупликацией по hash.

        Args:
            listing_id: ID листинга
            image_order: Порядковый номер изображения
            image_data: Бинарные данные
            image_hash: SHA256 hash

        Returns:
            ID изображения или None если дубликат
        """
        pool = await cls.get_pool()
        try:
            row = await pool.fetchrow(
                """
                INSERT INTO image_scraper.images
                    (listing_id, image_order, image_data, image_hash, file_size)
                VALUES ($1, $2, $3, $4, $5)
                ON CONFLICT (image_hash) DO NOTHING
                RETURNING id
                """,
                listing_id,
                image_order,
                image_data,
                image_hash,
                len(image_data),
            )
            if row:
                return row["id"]
            else:
                logger.debug(f"Image with hash {image_hash[:16]}... already exists")
                return None
        except Exception as e:
            logger.error(f"Failed to save image: {e}")
            return None

    @classmethod
    async def image_exists_by_hash(cls, image_hash: str) -> bool:
        """
        Проверка существования изображения по SHA256 hash.

        Args:
            image_hash: SHA256 hash изображения

        Returns:
            True если изображение существует, иначе False

        Validates: REQ-PAR-002-4
        """
        pool = await cls.get_pool()
        try:
            exists = await pool.fetchval(
                """
                SELECT EXISTS(
                    SELECT 1 FROM image_scraper.images
                    WHERE image_hash = $1
                )
                """,
                image_hash,
            )
            return exists
        except Exception as e:
            logger.error(f"Failed to check image hash: {e}")
            return False

    @classmethod
    async def get_images_by_listing_ids(cls, listing_ids: List[int]) -> Dict[int, List[Image]]:
        """
        Получить изображения для списка listing_id.

        Args:
            listing_ids: Список ID листингов

        Returns:
            Dict[listing_id] → List[Image] (отсортированы по image_order)
        """
        if not listing_ids:
            return {}

        pool = await cls.get_pool()
        rows = await pool.fetch(
            """
            SELECT id, listing_id, image_order, image_data, image_hash, file_size, created_at
            FROM image_scraper.images
            WHERE listing_id = ANY($1)
            ORDER BY listing_id, image_order
            """,
            listing_ids,
        )

        result: Dict[int, List[Image]] = {lid: [] for lid in listing_ids}
        for row in rows:
            image = Image.from_row(dict(row))
            result[row["listing_id"]].append(image)

        total_images = sum(len(imgs) for imgs in result.values())
        logger.debug(f"Loaded {total_images} images for {len(listing_ids)} listings")
        return result

    # ========================================
    # Bulk Operations (REQ-DB-001, REQ-DB-005)
    # ========================================

    @classmethod
    async def create_tasks_bulk(cls, tasks: List[TaskData]) -> int:
        """@alg: avito-parser/create-tasks
        Массовое создание задач с ON CONFLICT DO NOTHING.

        Args:
            tasks: Список TaskData для создания

        Returns:
            Количество созданных задач

        Validates: REQ-DB-001-4, REQ-DB-001-5
        """
        if not tasks:
            return 0

        pool = await cls.get_pool()

        # Подготовка данных для executemany
        values = [(t.articulum, t.avito_item_id) for t in tasks]

        # Используем copy для bulk insert
        async with pool.acquire() as conn:
            # Сначала считаем существующие
            existing_count = await conn.fetchval(
                """
                SELECT COUNT(*) FROM image_scraper.tasks
                WHERE avito_item_id = ANY($1)
                """,
                [t.avito_item_id for t in tasks],
            )

            # Bulk insert с ON CONFLICT — сбрасываем статус на pending,
            # НО не трогаем removed/completed (удалённые объявления не перепарсиваем)
            await conn.executemany(
                """
                INSERT INTO image_scraper.tasks (articulum, avito_item_id, status)
                VALUES ($1, $2, 'pending')
                ON CONFLICT (avito_item_id) DO UPDATE SET
                    status = 'pending',
                    attempts = 0,
                    worker_id = NULL,
                    last_error = NULL
                WHERE image_scraper.tasks.status NOT IN ('removed', 'completed')
                """,
                values,
            )

            # Считаем сколько реально создано
            new_count = await conn.fetchval(
                """
                SELECT COUNT(*) FROM image_scraper.tasks
                WHERE avito_item_id = ANY($1)
                """,
                [t.avito_item_id for t in tasks],
            )

            created = new_count - existing_count
            logger.info(f"Created {created} tasks (skipped {len(tasks) - created} duplicates)")
            return created

    @classmethod
    async def load_proxies_bulk(cls, proxies: List[str]) -> int:
        """
        Загрузка прокси с полной заменой.

        Args:
            proxies: Список прокси в формате ip:port:user:password

        Returns:
            Количество загруженных прокси

        Validates: REQ-DB-005-2, REQ-DB-005-3
        """
        if not proxies:
            return 0

        pool = await cls.get_pool()

        async with pool.acquire() as conn:
            async with conn.transaction():
                # Удаление старых прокси
                await conn.execute("DELETE FROM image_scraper.proxies")

                # Bulk insert новых
                await conn.executemany(
                    """
                    INSERT INTO image_scraper.proxies (proxy_address, is_blocked, is_in_use)
                    VALUES ($1, FALSE, FALSE)
                    """,
                    [(p,) for p in proxies],
                )

                logger.info(f"Loaded {len(proxies)} proxies")
                return len(proxies)

    # ========================================
    # Task Statistics (REQ-INF-003)
    # ========================================

    @classmethod
    async def get_task_stats(cls) -> Dict[str, int]:
        """
        Статистика по задачам (для мониторинга прогресса).

        Returns:
            Dict с ключами: pending, processing, completed, failed, removed, total
        """
        pool = await cls.get_pool()
        row = await pool.fetchrow(
            """
            SELECT
                COUNT(*) AS total,
                COUNT(*) FILTER (WHERE status = 'pending') AS pending,
                COUNT(*) FILTER (WHERE status = 'processing') AS processing,
                COUNT(*) FILTER (WHERE status = 'completed') AS completed,
                COUNT(*) FILTER (WHERE status = 'failed') AS failed,
                COUNT(*) FILTER (WHERE status = 'removed') AS removed
            FROM image_scraper.tasks
            """
        )
        return dict(row)

    # ========================================
    # Caching Operations (REQ-CACHE)
    # ========================================

    @classmethod
    async def get_cached_listings(cls, articulum: str) -> List[Listing]:
        """
        Получить все спарсенные объявления для артикула.

        Args:
            articulum: Артикул товара

        Returns:
            Список Listing с image_hashes
        """
        pool = await cls.get_pool()
        rows = await pool.fetch(
            """
            SELECT l.id, l.task_id, l.avito_item_id, l.articulum,
                   l.title, l.price, l.description, l.seller_name,
                   l.characteristics, l.created_at,
                   COALESCE(array_agg(i.image_hash ORDER BY i.image_order)
                            FILTER (WHERE i.image_hash IS NOT NULL), '{}') as image_hashes
            FROM image_scraper.listings l
            LEFT JOIN image_scraper.images i ON l.id = i.listing_id
            WHERE l.articulum = $1
            GROUP BY l.id
            ORDER BY l.created_at
            """,
            articulum,
        )

        listings = [Listing.from_row(dict(row)) for row in rows]

        # Загрузка изображений для всех листингов
        if listings:
            listing_ids = [l.id for l in listings]
            images_map = await cls.get_images_by_listing_ids(listing_ids)
            for listing in listings:
                listing.images = images_map.get(listing.id, [])

        logger.debug(f"Found {len(listings)} cached listings for articulum {articulum}")
        return listings

    @classmethod
    async def get_cached_avito_ids(cls, articulum: str) -> List[str]:
        """
        Получить список avito_item_id для артикула из кэша.

        Args:
            articulum: Артикул товара

        Returns:
            Список avito_item_id
        """
        pool = await cls.get_pool()
        rows = await pool.fetch(
            """
            SELECT DISTINCT avito_item_id
            FROM image_scraper.listings
            WHERE articulum = $1
            """,
            articulum,
        )
        return [row["avito_item_id"] for row in rows]

    @classmethod
    async def get_cached_listings_batch(cls, articles: List[str]) -> Dict[str, List[Listing]]:
        """
        Batch: получить все спарсенные объявления для списка артикулов.

        Один SQL запрос вместо N запросов (решение N+1 проблемы).

        Args:
            articles: Список артикулов

        Returns:
            Dict[articulum] → List[Listing]
        """
        if not articles:
            return {}

        pool = await cls.get_pool()
        rows = await pool.fetch(
            """
            SELECT l.id, l.task_id, l.avito_item_id, l.articulum,
                   l.title, l.price, l.description, l.seller_name,
                   l.characteristics, l.created_at,
                   COALESCE(array_agg(i.image_hash ORDER BY i.image_order)
                            FILTER (WHERE i.image_hash IS NOT NULL), '{}') as image_hashes
            FROM image_scraper.listings l
            LEFT JOIN image_scraper.images i ON l.id = i.listing_id
            WHERE l.articulum = ANY($1)
            GROUP BY l.id
            ORDER BY l.articulum, l.created_at
            """,
            articles,
        )

        # Группировка по articulum
        result: Dict[str, List[Listing]] = {art: [] for art in articles}
        all_listings: List[Listing] = []
        for row in rows:
            listing = Listing.from_row(dict(row))
            articulum = row["articulum"]
            if articulum in result:
                result[articulum].append(listing)
            all_listings.append(listing)

        # Загрузка изображений для всех листингов (один запрос)
        if all_listings:
            listing_ids = [l.id for l in all_listings]
            images_map = await cls.get_images_by_listing_ids(listing_ids)
            for listing in all_listings:
                listing.images = images_map.get(listing.id, [])

        total = sum(len(lst) for lst in result.values())
        logger.debug(f"Batch: found {total} cached listings for {len(articles)} articles")
        return result

    @classmethod
    async def get_listings_by_avito_ids(cls, avito_ids: List[str]) -> List[Listing]:
        """
        Получить объявления по списку avito_item_id.

        Args:
            avito_ids: Список avito_item_id

        Returns:
            Список Listing
        """
        if not avito_ids:
            return []

        pool = await cls.get_pool()
        rows = await pool.fetch(
            """
            SELECT l.id, l.task_id, l.avito_item_id, l.articulum,
                   l.title, l.price, l.description, l.seller_name,
                   l.characteristics, l.created_at,
                   COALESCE(array_agg(i.image_hash ORDER BY i.image_order)
                            FILTER (WHERE i.image_hash IS NOT NULL), '{}') as image_hashes
            FROM image_scraper.listings l
            LEFT JOIN image_scraper.images i ON l.id = i.listing_id
            WHERE l.avito_item_id = ANY($1)
            GROUP BY l.id
            """,
            avito_ids,
        )

        listings = [Listing.from_row(dict(row)) for row in rows]

        # Загрузка изображений для всех листингов
        if listings:
            listing_ids = [l.id for l in listings]
            images_map = await cls.get_images_by_listing_ids(listing_ids)
            for listing in listings:
                listing.images = images_map.get(listing.id, [])

        return listings

    @classmethod
    async def get_task_statuses_by_avito_ids(cls, avito_ids: List[str]) -> Dict[str, str]:
        """
        Получить статусы задач по avito_item_id.

        Args:
            avito_ids: Список avito_item_id

        Returns:
            Dict[avito_item_id] → status
        """
        if not avito_ids:
            return {}

        pool = await cls.get_pool()
        rows = await pool.fetch(
            """
            SELECT avito_item_id, status
            FROM image_scraper.tasks
            WHERE avito_item_id = ANY($1)
            """,
            avito_ids,
        )

        return {row["avito_item_id"]: row["status"] for row in rows}

    @classmethod
    async def listing_exists_by_avito_id(cls, avito_item_id: str) -> bool:
        """
        Проверить существование листинга по avito_item_id.

        Args:
            avito_item_id: ID объявления на Avito

        Returns:
            True если листинг существует
        """
        pool = await cls.get_pool()
        exists = await pool.fetchval(
            """
            SELECT EXISTS(
                SELECT 1 FROM image_scraper.listings
                WHERE avito_item_id = $1
            )
            """,
            avito_item_id,
        )
        return exists

    # ========================================
    # TTL Operations (soft delete)
    # ========================================

    @classmethod
    async def mark_listings_outdated(cls, avito_item_ids: List[str]) -> int:
        """
        Пометить записи как устаревшие по списку avito_item_id.

        Используется для пометки removed_ids — объявлений,
        которые исчезли из zamer_sys.

        Args:
            avito_item_ids: Список avito_item_id для пометки

        Returns:
            Количество помеченных записей
        """
        if not avito_item_ids:
            return 0

        pool = await cls.get_pool()
        result = await pool.execute(
            """
            UPDATE image_scraper.listings
            SET is_outdated = true,
                outdated_at = NOW(),
                updated_at = NOW()
            WHERE avito_item_id = ANY($1)
              AND is_outdated = false
            """,
            avito_item_ids,
        )
        count = int(result.split()[-1])
        if count > 0:
            logger.info(f"Marked {count} listings as outdated (removed from zamer_sys)")
        return count

    @classmethod
    async def mark_all_listings_outdated(cls, articulum: str) -> int:
        """
        Пометить все записи артикула как устаревшие.

        Используется при истечении TTL — помечаем все старые
        записи перед пересчётом Agent1.

        Args:
            articulum: Артикул для пометки

        Returns:
            Количество помеченных записей
        """
        pool = await cls.get_pool()
        result = await pool.execute(
            """
            UPDATE image_scraper.listings
            SET is_outdated = true,
                outdated_at = NOW(),
                updated_at = NOW()
            WHERE articulum = $1
              AND is_outdated = false
            """,
            articulum,
        )
        count = int(result.split()[-1])
        if count > 0:
            logger.info(f"Marked {count} listings as outdated for articulum {articulum} (TTL expired)")
        return count

    @classmethod
    async def save_listing_with_validation(cls, listing_data: Dict[str, Any]) -> int:
        """
        Сохранение листинга.

        Args:
            listing_data: Dict с данными листинга

        Returns:
            ID созданного листинга
        """
        pool = await cls.get_pool()
        row = await pool.fetchrow(
            """
            INSERT INTO image_scraper.listings
                (task_id, avito_item_id, articulum, title, price,
                 description, seller_name, characteristics)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
            RETURNING id
            """,
            listing_data["task_id"],
            listing_data["avito_item_id"],
            listing_data["articulum"],
            listing_data.get("title"),
            listing_data.get("price"),
            listing_data.get("description"),
            listing_data.get("seller_name"),
            json.dumps(listing_data.get("characteristics", {})),
        )
        return row["id"]
