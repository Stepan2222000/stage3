#!/usr/bin/env python3
"""
Скрипт применения миграций для image_scraper.

Использование:
    python -m src.db.migrations.apply              # Применить все миграции
    python -m src.db.migrations.apply --check      # Только проверить (dry-run)
    python -m src.db.migrations.apply --verify     # Проверить текущую схему
"""

import asyncio
import argparse
import sys
from pathlib import Path

import asyncpg

# Добавляем корень проекта
project_root = Path(__file__).parent.parent.parent.parent
sys.path.insert(0, str(project_root))

from src.config import VALIDATION_INFO


async def get_migration_files() -> list[Path]:
    """Получить список SQL файлов миграций в порядке нумерации."""
    migrations_dir = Path(__file__).parent
    return sorted(migrations_dir.glob("*.sql"))


async def apply_migration(conn: asyncpg.Connection, sql_file: Path, dry_run: bool = False) -> bool:
    """Применить одну миграцию."""
    print(f"\n{'[DRY-RUN] ' if dry_run else ''}Применение: {sql_file.name}")
    print("-" * 50)

    sql_content = sql_file.read_text(encoding="utf-8")

    if dry_run:
        lines = sql_content.split("\n")[:15]
        for line in lines:
            print(f"  {line}")
        print(f"  ... (всего {len(sql_content.split(chr(10)))} строк)")
        return True

    try:
        await conn.execute(sql_content)
        print("  ✅ Успешно")
        return True
    except Exception as e:
        print(f"  ❌ Ошибка: {e}")
        return False


async def check_schema(conn: asyncpg.Connection) -> None:
    """Проверить результат миграции."""
    print("\n" + "=" * 50)
    print("ПРОВЕРКА СХЕМЫ image_scraper")
    print("=" * 50)

    tables = await conn.fetch("""
        SELECT table_name FROM information_schema.tables
        WHERE table_schema = 'image_scraper' ORDER BY table_name
    """)

    print(f"\nТаблицы ({len(tables)}):")
    for t in tables:
        tname = t['table_name']
        cnt = await conn.fetchval(f"SELECT COUNT(*) FROM image_scraper.{tname}")
        cols = await conn.fetchval("""
            SELECT COUNT(*) FROM information_schema.columns
            WHERE table_schema = 'image_scraper' AND table_name = $1
        """, tname)
        print(f"  ✓ {tname}: {cols} колонок, {cnt:,} записей")


async def main():
    parser = argparse.ArgumentParser(description="Миграции image_scraper")
    parser.add_argument("--check", action="store_true", help="Dry-run (не выполнять)")
    parser.add_argument("--verify", action="store_true", help="Только проверить схему")
    args = parser.parse_args()

    print("=" * 50)
    print("МИГРАЦИИ IMAGE_SCRAPER")
    print("=" * 50)
    print(f"БД: {VALIDATION_INFO.dsn}")

    conn = await asyncpg.connect(
        host=VALIDATION_INFO.host,
        port=VALIDATION_INFO.port,
        database=VALIDATION_INFO.database,
        user=VALIDATION_INFO.user,
        password=VALIDATION_INFO.password,
    )

    try:
        if args.verify:
            await check_schema(conn)
            return

        files = await get_migration_files()
        if not files:
            print("\n⚠️  Нет SQL файлов")
            return

        print(f"\nФайлы: {[f.name for f in files]}")

        for sql_file in files:
            if not await apply_migration(conn, sql_file, dry_run=args.check):
                sys.exit(1)

        if not args.check:
            await check_schema(conn)
            print("\n✅ МИГРАЦИИ ПРИМЕНЕНЫ")

    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
