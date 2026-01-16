#!/usr/bin/env python3
"""Очистка кэша Wave 3 (web_search) в БД.

Таблицы web_search в схеме image_scraper:
- pending_urls          — URL для скрейпинга
- scrapfly_results      — результаты Scrapfly AI extraction
- web_search_filter_audit — аудит фильтрации URL
- web_search_results    — финальные агрегированные результаты

Использование:
    python scripts/clear_wave3_cache.py                       # показать статистику
    python scripts/clear_wave3_cache.py --all                 # очистить ВСЁ
    python scripts/clear_wave3_cache.py A0009052504           # один артикул
    python scripts/clear_wave3_cache.py A0009052504 LR011710  # несколько
"""

import asyncio
import sys
from pathlib import Path

# Добавляем корень проекта в PYTHONPATH
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

import asyncpg
from src.config import VALIDATION_INFO

# Таблицы web_search модуля
WEB_SEARCH_TABLES = [
    "pending_snippet_weights",
    "pending_urls",
    "scrapfly_results",
    "web_search_filter_audit",
    "web_search_results",
]


async def get_connection():
    """Создать подключение к БД."""
    return await asyncpg.connect(
        host=VALIDATION_INFO.host,
        port=VALIDATION_INFO.port,
        database=VALIDATION_INFO.database,
        user=VALIDATION_INFO.user,
        password=VALIDATION_INFO.password,
        timeout=30,
    )


async def show_stats():
    """Показать статистику таблиц web_search."""
    conn = await get_connection()

    try:
        print("📊 Статистика таблиц web_search:")
        print("-" * 40)

        total = 0
        for table in WEB_SEARCH_TABLES:
            count = await conn.fetchval(f"SELECT COUNT(*) FROM image_scraper.{table}")
            print(f"  {table}: {count}")
            total += count

        print("-" * 40)
        print(f"  ВСЕГО: {total} записей")

    finally:
        await conn.close()


async def clear_all():
    """Полная очистка всех таблиц web_search."""
    conn = await get_connection()

    try:
        print("🧹 Очистка ВСЕХ таблиц web_search...")

        for table in WEB_SEARCH_TABLES:
            result = await conn.execute(f"DELETE FROM image_scraper.{table}")
            print(f"  {table}: {result}")

        print("\n✅ Кэш полностью очищен!")

    finally:
        await conn.close()


async def clear_articles(articles: list[str]):
    """Очистка кэша для конкретных артикулов."""
    conn = await get_connection()

    try:
        print(f"🧹 Очистка кэша для {len(articles)} артикулов...")

        for article in articles:
            print(f"\n  📦 {article}:")

            for table in WEB_SEARCH_TABLES:
                result = await conn.execute(
                    f"DELETE FROM image_scraper.{table} WHERE smart_article = $1",
                    article
                )
                # Парсим количество удалённых строк
                deleted = result.split()[-1] if result else "0"
                if deleted != "0":
                    print(f"     {table}: {deleted}")

        print("\n✅ Готово!")

    finally:
        await conn.close()


def main():
    args = sys.argv[1:]

    if not args:
        # Без аргументов — показать статистику
        asyncio.run(show_stats())
        print("\nИспользование:")
        print("  --all              очистить ВСЁ")
        print("  <артикул> [...]    очистить конкретные артикулы")

    elif args[0] == "--all":
        asyncio.run(show_stats())
        print()
        confirm = input("⚠️  Очистить ВСЕ таблицы web_search? (y/N): ")
        if confirm.lower() == 'y':
            asyncio.run(clear_all())
        else:
            print("Отменено")

    else:
        # Артикулы
        asyncio.run(clear_articles(args))


if __name__ == "__main__":
    main()
