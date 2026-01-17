"""
Скрипт для очистки кэша eBay фото и задач по списку item_id.
"""
import argparse
import asyncio
from pathlib import Path
from typing import List

from src.stages.parser_ebay.container.app.parser_ebay.database.connection import Database
from src.stages.parser_ebay.container.app.parser_ebay.database import queries as db_queries


def load_item_ids(path: str, limit: int | None) -> List[str]:
    """Загрузить список item_id из файла."""
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"Item IDs file not found: {path}")

    item_ids: List[str] = []
    for line in file_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        item_ids.append(line)
        if limit and len(item_ids) >= limit:
            break
    return item_ids


async def clear_cache(item_ids: List[str]) -> dict:
    """
    Очистить кэш для указанных item_id.
    
    Удаляет:
    - Фото из ebay_photos
    - Задачи из listing_tasks
    """
    if not item_ids:
        return {"photos_deleted": 0, "tasks_deleted": 0}

    # Удаление фото
    photos_query = """
        DELETE FROM ebay_photos
        WHERE item_id = ANY($1::text[])
    """
    photos_result = await Database.execute(photos_query, item_ids)
    photos_deleted = int(photos_result.split()[-1]) if photos_result else 0

    # Удаление задач
    tasks_query = """
        DELETE FROM listing_tasks
        WHERE item_id = ANY($1::text[])
    """
    tasks_result = await Database.execute(tasks_query, item_ids)
    tasks_deleted = int(tasks_result.split()[-1]) if tasks_result else 0

    return {
        "photos_deleted": photos_deleted,
        "tasks_deleted": tasks_deleted,
    }


async def main() -> None:
    parser = argparse.ArgumentParser(description="Clear eBay cache for item_ids")
    parser.add_argument("--item-ids-file", required=True, help="Path to item_ids txt file")
    parser.add_argument("--limit", type=int, help="Limit number of item_ids")
    args = parser.parse_args()

    print(f"Загрузка списка объявлений из {args.item_ids_file}")
    item_ids = load_item_ids(args.item_ids_file, args.limit)
    print(f"Загружено объявлений: {len(item_ids)}")

    if not item_ids:
        print("Нет объявлений для очистки")
        return

    print(f"\nОчистка кэша для {len(item_ids)} объявлений...")
    result = await clear_cache(item_ids)

    print(f"\n✅ Очистка завершена:")
    print(f"   Удалено фото: {result['photos_deleted']}")
    print(f"   Удалено задач: {result['tasks_deleted']}")

    await Database.close()


if __name__ == "__main__":
    asyncio.run(main())
