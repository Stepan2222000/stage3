"""
Скрипт для экспорта фотографий eBay объявлений из БД в файлы.
"""
import argparse
import asyncio
import json
from pathlib import Path
from typing import List, Dict
from datetime import datetime

from src.stages.parser_ebay.container.app.parser_ebay.database.connection import Database


PHOTOS_SELECT_BY_ITEMS = """
SELECT 
    item_id,
    photo_number,
    original_url,
    file_size,
    photo_data,
    created_at
FROM ebay_photos
WHERE item_id = ANY($1::text[])
ORDER BY item_id, photo_number
"""


def load_item_ids(path: str, exclude: List[str] = None) -> List[str]:
    """Загрузить список item_id из файла."""
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"Item IDs file not found: {path}")

    item_ids: List[str] = []
    exclude_set = set(exclude) if exclude else set()
    
    for line in file_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line not in exclude_set:
            item_ids.append(line)
    
    return item_ids


async def export_photos(item_ids: List[str], output_dir: Path) -> Dict:
    """
    Экспортировать фотографии для указанных item_id.
    
    Returns:
        dict с метаданными о экспортированных фотографиях
    """
    if not item_ids:
        return {"items": [], "total_photos": 0, "total_size": 0}

    # Получаем все фотографии
    rows = await Database.fetch(PHOTOS_SELECT_BY_ITEMS, item_ids)
    
    if not rows:
        return {"items": [], "total_photos": 0, "total_size": 0}

    # Создаем структуру папок
    photos_dir = output_dir / "ebay_photos_export"
    photos_dir.mkdir(parents=True, exist_ok=True)

    # Группируем по item_id
    photos_by_item: Dict[str, List[Dict]] = {}
    for row in rows:
        item_id = row["item_id"]
        if item_id not in photos_by_item:
            photos_by_item[item_id] = []
        photos_by_item[item_id].append(dict(row))

    # Экспортируем фотографии
    export_metadata = []
    total_photos = 0
    total_size = 0

    for item_id, photos in photos_by_item.items():
        item_dir = photos_dir / item_id
        item_dir.mkdir(exist_ok=True)

        item_photos = []
        for photo in photos:
            photo_number = photo["photo_number"]
            photo_data = photo["photo_data"]
            original_url = photo["original_url"]
            file_size = photo["file_size"]
            
            # Определяем расширение из URL или используем jpg по умолчанию
            ext = "jpg"
            if ".webp" in original_url.lower():
                ext = "webp"
            elif ".png" in original_url.lower():
                ext = "png"
            elif ".gif" in original_url.lower():
                ext = "gif"
            
            filename = f"{photo_number:03d}.{ext}"
            filepath = item_dir / filename
            
            # Сохраняем файл
            filepath.write_bytes(photo_data)
            
            item_photos.append({
                "photo_number": photo_number,
                "filename": filename,
                "original_url": original_url,
                "file_size": file_size,
                "created_at": photo["created_at"].isoformat() if photo["created_at"] else None,
            })
            
            total_photos += 1
            total_size += file_size

        export_metadata.append({
            "item_id": item_id,
            "photos_count": len(item_photos),
            "photos": item_photos,
            "directory": str(item_dir.relative_to(output_dir)),
        })

    # Сохраняем метаданные
    metadata_file = output_dir / "ebay_photos_export_metadata.json"
    metadata = {
        "exported_at": datetime.now().isoformat(),
        "items_count": len(export_metadata),
        "total_photos": total_photos,
        "total_size_bytes": total_size,
        "items": export_metadata,
    }
    metadata_file.write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )

    return metadata


async def main() -> None:
    parser = argparse.ArgumentParser(description="Export eBay photos from database")
    parser.add_argument("--item-ids-file", required=True, help="Path to item_ids txt file")
    parser.add_argument("--output-dir", default="results", help="Output directory (default: results)")
    parser.add_argument("--exclude", nargs="+", help="Item IDs to exclude")
    parser.add_argument("--result-file", help="Path to result JSON file to read excluded item_ids")
    args = parser.parse_args()

    # Если указан файл результатов, читаем из него исключенные item_id
    exclude_ids = args.exclude or []
    if args.result_file:
        result_path = Path(args.result_file)
        if result_path.exists():
            result_data = json.loads(result_path.read_text(encoding="utf-8"))
            exclude_ids.extend(result_data.get("deleted_item_ids", []))
            exclude_ids.extend(result_data.get("blocked_item_ids", []))

    print(f"Загрузка списка объявлений из {args.item_ids_file}")
    item_ids = load_item_ids(args.item_ids_file, exclude=exclude_ids)
    print(f"Загружено объявлений: {len(item_ids)}")
    if exclude_ids:
        print(f"Исключено объявлений: {len(exclude_ids)}")

    if not item_ids:
        print("Нет объявлений для экспорта")
        return

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    print(f"\nЭкспорт фотографий для {len(item_ids)} объявлений...")
    metadata = await export_photos(item_ids, output_dir)

    print(f"\n✅ Экспорт завершен:")
    print(f"   Обработано объявлений: {metadata['items_count']}")
    print(f"   Всего фотографий: {metadata['total_photos']}")
    print(f"   Общий размер: {metadata['total_size_bytes'] / 1024 / 1024:.2f} MB")
    print(f"   Папка с фотографиями: {output_dir / 'ebay_photos_export'}")
    print(f"   Метаданные: {output_dir / 'ebay_photos_export_metadata.json'}")

    await Database.close()


if __name__ == "__main__":
    asyncio.run(main())
