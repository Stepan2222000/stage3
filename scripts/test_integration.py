#!/usr/bin/env python3
"""
Интеграционный тест: eBay → Pipeline (W1 → W2 → W3)

Автономный скрипт с ПАРАЛЛЕЛЬНОЙ обработкой:
1. Параллельное подключение к обеим БД
2. Батчевая обработка артикулов (по 2000 штук)
3. Параллельные запросы к eBay (до 5 одновременно)

Запуск:
    python scripts/test_integration.py
    python scripts/test_integration.py --limit 100
    python scripts/test_integration.py --batch-size 1000 --concurrency 10
"""

import asyncio
import logging
import sys
import time
from decimal import Decimal
from pathlib import Path
from typing import List, Set

# Добавляем корень проекта в PYTHONPATH
PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import asyncpg

# Импорт из проекта (минимум зависимостей)
from src.models import EbayListing
from src.orchestrator.orchestrator import run_validation_batch


# =============================================================================
# Конфигурация
# =============================================================================

DB_CONFIG = {
    "ebay": {
        "host": "81.30.105.134",
        "port": 5431,
        "user": "admin",
        "password": "Password123",
        "database": "ebay_the_newestt",
    },
    "zamer": {
        "host": "81.30.105.134",
        "port": 5419,
        "user": "admin",
        "password": "Password123",
        "database": "zamer_sys",
    },
}

# Параметры батчевой обработки
DEFAULT_BATCH_SIZE = 2000      # Артикулов в одном запросе
DEFAULT_CONCURRENCY = 5        # Параллельных запросов к eBay
DEFAULT_POOL_SIZE = 10         # Размер пула подключений


# =============================================================================
# Логирование
# =============================================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)


# =============================================================================
# SQL Запросы
# =============================================================================

VALID_ARTICULS_SQL = """
WITH ai_passed AS (
    SELECT DISTINCT a.articulum
    FROM articulums a
    JOIN catalog_listings cl ON cl.articulum_id = a.id
    JOIN validation_results vr ON vr.avito_item_id = cl.avito_item_id
    WHERE vr.validation_type = 'ai' AND vr.passed = true
),
mech_only AS (
    SELECT DISTINCT a.articulum
    FROM articulums a
    JOIN catalog_listings cl ON cl.articulum_id = a.id
    JOIN validation_results vr ON vr.avito_item_id = cl.avito_item_id
    WHERE vr.validation_type = 'mechanical' AND vr.passed = true
    AND NOT EXISTS (
        SELECT 1 FROM validation_results ai
        WHERE ai.avito_item_id = vr.avito_item_id
        AND ai.validation_type = 'ai'
    )
)
SELECT articulum FROM ai_passed
UNION
SELECT articulum FROM mech_only
"""

EBAY_ITEMS_SQL = """
SELECT
    i.id,
    i.ebay_item_id,
    i.title,
    i.price,
    i.shipping_price,
    i.total_price,
    i.articles,
    i.condition,
    s.seller_name
FROM items i
LEFT JOIN sellers s ON i.seller_id = s.id
WHERE i.is_active = true
  AND i.articles && $1::varchar[]
"""


# =============================================================================
# Вспомогательные функции
# =============================================================================

def chunks(lst: list, n: int):
    """Разбить список на батчи размером n."""
    for i in range(0, len(lst), n):
        yield lst[i:i + n]


def format_time(seconds: float) -> str:
    """Форматировать время в человекочитаемый вид."""
    if seconds < 1:
        return f"{seconds*1000:.0f}ms"
    elif seconds < 60:
        return f"{seconds:.1f}s"
    else:
        mins = int(seconds // 60)
        secs = seconds % 60
        return f"{mins}m {secs:.0f}s"


# =============================================================================
# Параллельная работа с БД
# =============================================================================

class ParallelDBClient:
    """Клиент для параллельной работы с БД."""

    def __init__(
        self,
        batch_size: int = DEFAULT_BATCH_SIZE,
        concurrency: int = DEFAULT_CONCURRENCY,
        pool_size: int = DEFAULT_POOL_SIZE,
    ):
        self.batch_size = batch_size
        self.concurrency = concurrency
        self.pool_size = pool_size
        self.ebay_pool: asyncpg.Pool | None = None
        self.zamer_pool: asyncpg.Pool | None = None

    async def connect(self) -> None:
        """Параллельное создание пулов подключений к обеим БД."""
        start = time.time()
        logger.info("Создание пулов подключений...")

        # Параллельное создание пулов
        self.ebay_pool, self.zamer_pool = await asyncio.gather(
            asyncpg.create_pool(
                **DB_CONFIG["ebay"],
                min_size=2,
                max_size=self.pool_size,
                command_timeout=60,
            ),
            asyncpg.create_pool(
                **DB_CONFIG["zamer"],
                min_size=2,
                max_size=self.pool_size,
                command_timeout=60,
            ),
        )

        elapsed = time.time() - start
        logger.info(f"Пулы созданы за {format_time(elapsed)}")

    async def close(self) -> None:
        """Закрыть пулы подключений."""
        if self.ebay_pool:
            await self.ebay_pool.close()
        if self.zamer_pool:
            await self.zamer_pool.close()

    async def get_valid_articuls(self) -> list[str]:
        """Получить валидные артикулы из zamer_sys."""
        start = time.time()
        logger.info("Запрос валидных артикулов из zamer_sys...")

        async with self.zamer_pool.acquire() as conn:
            rows = await conn.fetch(VALID_ARTICULS_SQL)

        articuls = [row["articulum"] for row in rows]
        elapsed = time.time() - start
        logger.info(f"Найдено {len(articuls):,} артикулов за {format_time(elapsed)}")
        return articuls

    async def _fetch_ebay_batch(
        self,
        batch: list[str],
        batch_num: int,
        total_batches: int,
        semaphore: asyncio.Semaphore,
    ) -> list[dict]:
        """Получить eBay товары для одного батча артикулов."""
        async with semaphore:
            async with self.ebay_pool.acquire() as conn:
                rows = await conn.fetch(EBAY_ITEMS_SQL, batch)
                items = [dict(row) for row in rows]
                logger.debug(f"Батч {batch_num}/{total_batches}: {len(items)} товаров")
                return items

    async def get_ebay_items_parallel(
        self,
        articuls: list[str],
        limit: int | None = None,
    ) -> list[dict]:
        """
        Параллельный поиск eBay товаров по батчам артикулов.

        Разбивает артикулы на батчи и запускает запросы параллельно
        с ограничением concurrency.
        """
        if not articuls:
            return []

        start = time.time()

        # Разбиваем на батчи
        batches = list(chunks(articuls, self.batch_size))
        total_batches = len(batches)

        logger.info(
            f"Поиск в eBay: {len(articuls):,} артикулов → "
            f"{total_batches} батчей по {self.batch_size}, "
            f"concurrency={self.concurrency}"
        )

        # Семафор для ограничения параллельных запросов
        semaphore = asyncio.Semaphore(self.concurrency)

        # Запускаем все батчи параллельно
        tasks = [
            self._fetch_ebay_batch(batch, i + 1, total_batches, semaphore)
            for i, batch in enumerate(batches)
        ]

        results = await asyncio.gather(*tasks)

        # Объединяем результаты и убираем дубликаты по id
        seen_ids: Set[int] = set()
        all_items: List[dict] = []

        for batch_items in results:
            for item in batch_items:
                if item["id"] not in seen_ids:
                    seen_ids.add(item["id"])
                    all_items.append(item)

        elapsed = time.time() - start
        logger.info(
            f"Найдено {len(all_items):,} уникальных товаров за {format_time(elapsed)}"
        )

        # Применяем лимит если указан
        if limit and len(all_items) > limit:
            all_items = all_items[:limit]
            logger.info(f"Применён лимит: {limit} товаров")

        return all_items


# =============================================================================
# Преобразование данных
# =============================================================================

def convert_to_ebay_listings(raw_items: list[dict]) -> list[EbayListing]:
    """Преобразовать сырые данные из БД в EbayListing."""
    start = time.time()
    listings = []

    for row in raw_items:
        try:
            total_price = row.get("total_price") or row.get("price") or 0
            price_only = row.get("price") or 0
            shipping = row.get("shipping_price") or 0

            listing = EbayListing(
                id=row["id"],
                number=str(row["ebay_item_id"]),
                title=row["title"] or "",
                price=Decimal(str(total_price)),
                price_without_delivery=Decimal(str(price_only)),
                delivery_price=Decimal(str(shipping)),
                article_values=row.get("articles") or [],
                seller=row.get("seller_name") or "",
                condition=row.get("condition") or "",
                location="USA",
            )
            listings.append(listing)
        except Exception as e:
            logger.warning(f"Ошибка преобразования товара {row.get('id')}: {e}")

    elapsed = time.time() - start
    logger.info(f"Преобразовано {len(listings):,} товаров за {format_time(elapsed)}")
    return listings


# =============================================================================
# Основной тест
# =============================================================================

async def run_test(
    limit: int | None = None,
    batch_size: int = DEFAULT_BATCH_SIZE,
    concurrency: int = DEFAULT_CONCURRENCY,
) -> None:
    """Запуск интеграционного теста с параллельной обработкой."""

    total_start = time.time()

    print()
    print("=" * 60)
    print("     INTEGRATION TEST — PARALLEL MODE")
    print("=" * 60)
    print()
    print(f"Параметры: batch_size={batch_size}, concurrency={concurrency}")
    print()

    # Создаём клиент
    client = ParallelDBClient(
        batch_size=batch_size,
        concurrency=concurrency,
    )

    try:
        # Шаг 1: Подключение к БД (параллельно)
        print("[1/4] Подключение к БД (параллельно)...")
        await client.connect()
        print("      ✓ Пулы подключений созданы")

        # Шаг 2: Получить валидные артикулы
        print("[2/4] Получение валидных артикулов из zamer_sys...")
        articuls = await client.get_valid_articuls()

        if not articuls:
            print("ОШИБКА: Не найдено валидных артикулов")
            return

        print(f"      ✓ Найдено: {len(articuls):,} артикулов")

        # Шаг 3: Параллельный поиск в eBay
        print("[3/4] Параллельный поиск eBay товаров...")
        raw_items = await client.get_ebay_items_parallel(articuls, limit)

        if not raw_items:
            print("ОШИБКА: Не найдено eBay товаров с пересечением")
            return

        print(f"      ✓ Найдено: {len(raw_items):,} товаров")

        # Шаг 4: Преобразование
        print("[4/4] Преобразование в EbayListing...")
        listings = convert_to_ebay_listings(raw_items)

        if not listings:
            print("ОШИБКА: Не удалось преобразовать товары")
            return

        print(f"      ✓ Готово: {len(listings):,} объектов")

        # Статистика загрузки
        load_time = time.time() - total_start
        print()
        print(f"Загрузка данных: {format_time(load_time)}")
        print()

        # Запуск pipeline
        print("=" * 60)
        print("         ЗАПУСК PIPELINE")
        print("=" * 60)
        print()
        print(f"Передаю {len(listings):,} товаров в run_validation_batch()...")
        print()

        pipeline_start = time.time()
        result = await run_validation_batch(listings)
        pipeline_time = time.time() - pipeline_start

        # Результаты
        print()
        print("=" * 60)
        print("         РЕЗУЛЬТАТЫ")
        print("=" * 60)
        print()
        print(f"Session ID:      {result.session.id}")
        print(f"Status:          {result.session.status.value}")
        print(f"Total items:     {result.session.total_items}")
        print(f"Skipped:         {result.session.skipped_items}")
        print()
        print(f"Groups:          {len(result.groups)}")
        print(f"Items in groups: {sum(g.count for g in result.groups)}")
        print(f"Skipped items:   {len(result.skipped_items)}")
        print()

        if result.groups:
            print("Топ-5 групп по количеству товаров:")
            sorted_groups = sorted(result.groups, key=lambda g: g.count, reverse=True)[:5]
            for i, group in enumerate(sorted_groups, 1):
                print(f"  {i}. {group.smart_article}: {group.count} товаров")
            print()

        # Итоговое время
        total_time = time.time() - total_start
        print("=" * 60)
        print(f"  Загрузка данных: {format_time(load_time)}")
        print(f"  Pipeline W1:     {format_time(pipeline_time)}")
        print(f"  ИТОГО:           {format_time(total_time)}")
        print("=" * 60)
        print()

    except Exception as e:
        logger.exception(f"Ошибка: {e}")
        print(f"ОШИБКА: {e}")

    finally:
        await client.close()


# =============================================================================
# Точка входа
# =============================================================================

def main():
    """Точка входа."""
    import argparse

    parser = argparse.ArgumentParser(
        description="Интеграционный тест с параллельной обработкой"
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Максимальное количество товаров",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=DEFAULT_BATCH_SIZE,
        help=f"Размер батча артикулов (по умолчанию: {DEFAULT_BATCH_SIZE})",
    )
    parser.add_argument(
        "--concurrency",
        type=int,
        default=DEFAULT_CONCURRENCY,
        help=f"Параллельных запросов к eBay (по умолчанию: {DEFAULT_CONCURRENCY})",
    )
    parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="Подробный вывод (DEBUG)",
    )

    args = parser.parse_args()

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    # Интерактивный ввод если не указан limit
    if args.limit is None:
        try:
            user_input = input("Количество товаров [ALL или число]: ").strip()
            if user_input and user_input.upper() != "ALL":
                args.limit = int(user_input)
        except (ValueError, EOFError):
            pass

    asyncio.run(run_test(
        limit=args.limit,
        batch_size=args.batch_size,
        concurrency=args.concurrency,
    ))


if __name__ == "__main__":
    main()
