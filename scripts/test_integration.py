#!/usr/bin/env python3
"""
Интеграционный тест: eBay → Pipeline (W1 → W2 → W3)

Автономный скрипт, который:
1. Подключается к БД eBay и zamer_sys напрямую
2. Находит пересечение товаров (eBay с валидированными артикулами Avito)
3. Передаёт данные в pipeline run_validation_batch()
4. НЕ ждёт завершения SSH парсинга

Запуск:
    python scripts/test_integration.py
    python scripts/test_integration.py --limit 100
"""

import asyncio
import logging
import sys
from decimal import Decimal
from pathlib import Path

# Добавляем корень проекта в PYTHONPATH
PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import asyncpg

# Импорт из проекта (минимум зависимостей)
from src.models import EbayListing
from src.orchestrator.orchestrator import run_validation_batch


# =============================================================================
# Конфигурация БД (хардкод для автономности)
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

# Запрос для получения валидных артикулов из zamer_sys
# Логика: AI passed → берём, AI failed → НЕ берём, только mechanical passed → берём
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

# Запрос для поиска eBay товаров с пересечением артикулов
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
# Основная логика
# =============================================================================

async def get_valid_articuls() -> list[str]:
    """Получить список валидных артикулов из zamer_sys."""
    logger.info("Подключение к zamer_sys...")

    conn = await asyncpg.connect(**DB_CONFIG["zamer"])
    try:
        rows = await conn.fetch(VALID_ARTICULS_SQL)
        articuls = [row["articulum"] for row in rows]
        logger.info(f"Найдено {len(articuls):,} валидных артикулов")
        return articuls
    finally:
        await conn.close()


async def get_ebay_items_with_intersection(
    valid_articuls: list[str],
    limit: int | None = None,
) -> list[dict]:
    """Получить eBay товары, у которых есть пересечение с валидными артикулами."""
    if not valid_articuls:
        logger.warning("Нет валидных артикулов для поиска")
        return []

    logger.info("Подключение к ebay_the_newestt...")

    conn = await asyncpg.connect(**DB_CONFIG["ebay"])
    try:
        sql = EBAY_ITEMS_SQL
        if limit:
            sql += f" LIMIT {limit}"

        rows = await conn.fetch(sql, valid_articuls)
        items = [dict(row) for row in rows]
        logger.info(f"Найдено {len(items):,} eBay товаров с пересечением")
        return items
    finally:
        await conn.close()


def convert_to_ebay_listings(raw_items: list[dict]) -> list[EbayListing]:
    """Преобразовать сырые данные из БД в EbayListing."""
    listings = []

    for row in raw_items:
        try:
            # Цены: total_price или fallback на price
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

    logger.info(f"Преобразовано {len(listings):,} товаров в EbayListing")
    return listings


async def run_test(limit: int | None = None) -> None:
    """Запуск интеграционного теста."""

    print()
    print("=" * 60)
    print("         INTEGRATION TEST — W1 + W2 + W3")
    print("=" * 60)
    print()

    # Шаг 1: Получить валидные артикулы
    print("[1/4] Получение валидных артикулов из zamer_sys...")
    valid_articuls = await get_valid_articuls()

    if not valid_articuls:
        print("ОШИБКА: Не найдено валидных артикулов")
        return

    print(f"      Найдено: {len(valid_articuls):,} артикулов")

    # Шаг 2: Найти пересечение с eBay
    print("[2/4] Поиск eBay товаров с пересечением...")
    raw_items = await get_ebay_items_with_intersection(valid_articuls, limit)

    if not raw_items:
        print("ОШИБКА: Не найдено eBay товаров с пересечением")
        return

    print(f"      Найдено: {len(raw_items):,} товаров")

    # Шаг 3: Преобразовать в EbayListing
    print("[3/4] Преобразование в EbayListing...")
    listings = convert_to_ebay_listings(raw_items)

    if not listings:
        print("ОШИБКА: Не удалось преобразовать товары")
        return

    print(f"      Готово: {len(listings):,} объектов")

    # Шаг 4: Запустить pipeline
    print("[4/4] Запуск pipeline...")
    print()
    print("=" * 60)
    print("         ЗАПУСК PIPELINE")
    print("=" * 60)
    print()
    print(f"Передаю {len(listings):,} товаров в run_validation_batch()...")
    print()

    try:
        result = await run_validation_batch(listings)

        print()
        print("=" * 60)
        print("         РЕЗУЛЬТАТЫ")
        print("=" * 60)
        print()
        print(f"Session ID:     {result.session.id}")
        print(f"Status:         {result.session.status.value}")
        print(f"Total items:    {result.session.total_items}")
        print(f"Processed:      {result.session.processed_items}")
        print(f"Skipped:        {result.session.skipped_items}")
        print()
        print(f"Groups:         {len(result.groups)}")
        print(f"Items in groups: {sum(g.count for g in result.groups)}")
        print(f"Skipped items:  {len(result.skipped_items)}")
        print()

        # Показать топ-5 групп
        if result.groups:
            print("Топ-5 групп по количеству товаров:")
            sorted_groups = sorted(result.groups, key=lambda g: g.count, reverse=True)[:5]
            for i, group in enumerate(sorted_groups, 1):
                print(f"  {i}. {group.smart_article}: {group.count} товаров")

        print()
        print("Pipeline запущен!")
        print("(SSH парсинг выполняется в фоне, скрипт не ждёт)")
        print()

    except Exception as e:
        logger.exception(f"Ошибка pipeline: {e}")
        print(f"ОШИБКА: {e}")


def main():
    """Точка входа."""
    import argparse

    parser = argparse.ArgumentParser(
        description="Интеграционный тест pipeline W1 → W2 → W3"
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Максимальное количество товаров (по умолчанию: все)",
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

    asyncio.run(run_test(args.limit))


if __name__ == "__main__":
    main()
