#!/usr/bin/env python3
"""
Скрипт очистки кэша парсинга Avito.

Удаляет все записи из таблиц:
- image_scraper.tasks (задачи парсинга)
- image_scraper.listings (спарсенные объявления)
- image_scraper.images (изображения объявлений)

Использование:
    python scripts/clear_cache.py           # Полная очистка
    python scripts/clear_cache.py --dry-run # Только показать статистику
    python scripts/clear_cache.py --tasks   # Очистить только tasks
"""

import argparse
import asyncio
import sys
from pathlib import Path

# Добавляем корень проекта в путь
sys.path.insert(0, str(Path(__file__).parent.parent))

from src.db.connection import get_validation_db_pool


async def show_stats(pool) -> dict:
    """Показать текущую статистику кэша."""
    stats = {}

    async with pool.acquire() as conn:
        # tasks по статусам
        rows = await conn.fetch('''
            SELECT status, COUNT(*) as cnt
            FROM image_scraper.tasks
            GROUP BY status
            ORDER BY cnt DESC
        ''')
        stats['tasks'] = {row['status']: row['cnt'] for row in rows}
        stats['tasks_total'] = sum(stats['tasks'].values())

        # listings
        row = await conn.fetchrow('SELECT COUNT(*) as cnt FROM image_scraper.listings')
        stats['listings'] = row['cnt']

        # images
        row = await conn.fetchrow('SELECT COUNT(*) as cnt FROM image_scraper.images')
        stats['images'] = row['cnt']

    return stats


def print_stats(stats: dict, title: str = "Статистика"):
    """Вывести статистику."""
    print(f"\n=== {title} ===")
    print(f"tasks: {stats['tasks_total']}")
    for status, cnt in stats['tasks'].items():
        print(f"  - {status}: {cnt}")
    print(f"listings: {stats['listings']}")
    print(f"images: {stats['images']}")


async def clear_all(pool) -> dict:
    """Полная очистка всех таблиц."""
    results = {}

    async with pool.acquire() as conn:
        # Порядок важен из-за foreign keys
        result = await conn.execute('DELETE FROM image_scraper.images')
        results['images'] = int(result.split()[-1]) if result.startswith('DELETE') else 0

        result = await conn.execute('DELETE FROM image_scraper.listings')
        results['listings'] = int(result.split()[-1]) if result.startswith('DELETE') else 0

        result = await conn.execute('DELETE FROM image_scraper.tasks')
        results['tasks'] = int(result.split()[-1]) if result.startswith('DELETE') else 0

    return results


async def clear_tasks_only(pool) -> dict:
    """Очистка только tasks (listings и images остаются)."""
    results = {}

    async with pool.acquire() as conn:
        result = await conn.execute('DELETE FROM image_scraper.tasks')
        results['tasks'] = int(result.split()[-1]) if result.startswith('DELETE') else 0

    return results


async def main():
    parser = argparse.ArgumentParser(description='Очистка кэша парсинга Avito')
    parser.add_argument('--dry-run', action='store_true', help='Только показать статистику')
    parser.add_argument('--tasks', action='store_true', help='Очистить только tasks')
    parser.add_argument('-y', '--yes', action='store_true', help='Не спрашивать подтверждение')
    args = parser.parse_args()

    pool = await get_validation_db_pool()

    # Показываем текущую статистику
    stats_before = await show_stats(pool)
    print_stats(stats_before, "ДО очистки")

    if args.dry_run:
        print("\n[dry-run] Очистка не выполнена")
        return

    if stats_before['tasks_total'] == 0 and stats_before['listings'] == 0:
        print("\nКэш уже пуст!")
        return

    # Подтверждение
    if not args.yes:
        if args.tasks:
            msg = f"\nУдалить {stats_before['tasks_total']} задач? [y/N] "
        else:
            msg = f"\nУдалить ВСЁ ({stats_before['tasks_total']} tasks, {stats_before['listings']} listings, {stats_before['images']} images)? [y/N] "

        answer = input(msg).strip().lower()
        if answer != 'y':
            print("Отменено")
            return

    # Очистка
    print("\n=== ОЧИСТКА ===")

    if args.tasks:
        results = await clear_tasks_only(pool)
        print(f"Удалено tasks: {results['tasks']}")
    else:
        results = await clear_all(pool)
        print(f"Удалено tasks: {results['tasks']}")
        print(f"Удалено listings: {results['listings']}")
        print(f"Удалено images: {results['images']}")

    # Статистика после
    stats_after = await show_stats(pool)
    print_stats(stats_after, "ПОСЛЕ очистки")

    print("\n✓ Кэш очищен!")


if __name__ == '__main__':
    asyncio.run(main())
