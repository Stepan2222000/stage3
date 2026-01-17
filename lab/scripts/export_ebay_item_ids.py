"""
Скрипт для выгрузки последних 1000 item_id из базы ebay_the_newestt.
Сохраняет результат в файл ebay_item_ids.txt
"""
import asyncio
import asyncpg
import sys
from pathlib import Path

# Добавляем корневую директорию проекта в путь
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from src.config import EBAY_THE_NEWESTT


async def export_item_ids(limit: int = 1000) -> None:
    """
    Выгрузить последние item_id из базы ebay_the_newestt.
    
    Args:
        limit: Количество записей для выгрузки (по умолчанию 1000)
    """
    # Подключение к базе данных
    # Используем только параметры подключения (без min_size, max_size)
    db_config = EBAY_THE_NEWESTT.to_dict()
    db_config.pop('min_size', None)
    db_config.pop('max_size', None)
    db_config.pop('command_timeout', None)
    conn = await asyncpg.connect(**db_config)
    
    try:
        item_ids = []
        
        # Сначала проверяем все таблицы и находим ту, где больше всего данных
        table_configs = []
        
        # Проверяем ebay_photos
        try:
            table_exists = await conn.fetchval("""
                SELECT EXISTS (
                    SELECT FROM information_schema.tables 
                    WHERE table_schema = 'public' 
                    AND table_name = 'ebay_photos'
                )
            """)
            if table_exists:
                count = await conn.fetchval("""
                    SELECT COUNT(DISTINCT item_id)
                    FROM ebay_photos
                    WHERE item_id IS NOT NULL
                """)
                if count > 0:
                    table_configs.append(('ebay_photos', 'item_id', 'created_at', count))
                    print(f"Таблица ebay_photos: {count} уникальных item_id")
        except Exception as e:
            print(f"Ошибка при проверке ebay_photos: {e}")
        
        # Проверяем listing_tasks
        try:
            table_exists = await conn.fetchval("""
                SELECT EXISTS (
                    SELECT FROM information_schema.tables 
                    WHERE table_schema = 'public' 
                    AND table_name = 'listing_tasks'
                )
            """)
            if table_exists:
                count = await conn.fetchval("""
                    SELECT COUNT(DISTINCT item_id)
                    FROM listing_tasks
                    WHERE item_id IS NOT NULL
                """)
                if count > 0:
                    table_configs.append(('listing_tasks', 'item_id', 'created_at', count))
                    print(f"Таблица listing_tasks: {count} уникальных item_id")
        except Exception as e:
            print(f"Ошибка при проверке listing_tasks: {e}")
        
        # Проверяем items
        try:
            table_exists = await conn.fetchval("""
                SELECT EXISTS (
                    SELECT FROM information_schema.tables 
                    WHERE table_schema = 'public' 
                    AND table_name = 'items'
                )
            """)
            if table_exists:
                columns = await conn.fetch("""
                    SELECT column_name 
                    FROM information_schema.columns 
                    WHERE table_schema = 'public' 
                    AND table_name = 'items'
                    ORDER BY ordinal_position
                """)
                column_names = [row['column_name'] for row in columns]
                
                # Определяем поле для сортировки
                order_field = 'id'
                if 'created_at' in column_names:
                    order_field = 'created_at'
                elif 'updated_at' in column_names:
                    order_field = 'updated_at'
                elif 'last_seen_at' in column_names:
                    order_field = 'last_seen_at'
                
                # Определяем поле с item_id
                id_field = None
                if 'ebay_item_id' in column_names:
                    id_field = 'ebay_item_id'
                elif 'item_id' in column_names:
                    id_field = 'item_id'
                elif 'number' in column_names:
                    id_field = 'number'
                
                if id_field:
                    count = await conn.fetchval(f"""
                        SELECT COUNT(DISTINCT {id_field})
                        FROM items
                        WHERE {id_field} IS NOT NULL
                    """)
                    if count > 0:
                        table_configs.append(('items', id_field, order_field, count))
                        print(f"Таблица items: {count} уникальных записей (поле {id_field})")
        except Exception as e:
            print(f"Ошибка при проверке items: {e}")
        
        # Выбираем таблицу с наибольшим количеством записей
        if not table_configs:
            print("Не найдено ни одной таблицы с данными")
            return
        
        # Сортируем по количеству записей (по убыванию)
        table_configs.sort(key=lambda x: x[3], reverse=True)
        table_name, id_field, order_field, count = table_configs[0]
        
        print(f"\nИспользуем таблицу {table_name} ({count} записей)")
        
        # Выполняем запрос
        if table_name in ('ebay_photos', 'listing_tasks'):
            # Для этих таблиц может быть несколько записей на один item_id
            query = f"""
                SELECT {id_field} as item_id
                FROM {table_name}
                WHERE {id_field} IS NOT NULL
                GROUP BY {id_field}
                ORDER BY MAX({order_field}) DESC
                LIMIT $1
            """
        else:
            # Для таблицы items используем простой запрос
            query = f"""
                SELECT {id_field} as item_id
                FROM {table_name}
                WHERE {id_field} IS NOT NULL
                ORDER BY {order_field} DESC
                LIMIT $1
            """
        
        rows = await conn.fetch(query, limit)
        item_ids = [str(row['item_id']) for row in rows]
        
        if not item_ids:
            print("Не найдено ни одного item_id в базе данных")
            return
        
        # Сохраняем в файл
        output_file = Path(__file__).parent.parent / "ebay_item_ids.txt"
        with open(output_file, 'w', encoding='utf-8') as f:
            for item_id in item_ids:
                f.write(f"{item_id}\n")
        
        print(f"Выгружено {len(item_ids)} item_id в файл: {output_file}")
        print(f"Первые 10 item_id: {item_ids[:10]}")
        
    finally:
        await conn.close()


async def main():
    """Главная функция."""
    await export_item_ids(limit=1000)


if __name__ == "__main__":
    asyncio.run(main())
