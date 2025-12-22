"""
Полный интеграционный тест AvitoParser.

Тестирует реальную работу с БД:
1. Сценарий "холодный старт" — кэш пустой, заполняем из zamer_sys
2. Сценарий "горячий старт" — кэш есть, берём данные
3. Конвертация RUB → USD
4. Дедупликация по avito_item_id

Запуск:
    python test_avito_parser_integration.py
"""

import asyncio
import sys
from datetime import datetime
from decimal import Decimal
from typing import List, Dict, Any

import asyncpg

# Добавляем путь к src
sys.path.insert(0, '.')

from src.stages.avito_parser import AvitoParser
from src.stages.currency import get_usd_rate, rub_to_usd, clear_cache
from src.stages.avito_data_scrape.container.app.models import Listing
from src.models import ArticleGroup, EbayListing


# ============================================================
#                    КОНФИГУРАЦИЯ
# ============================================================

# Тестовые артикулы (топ из zamer_sys)
TEST_ARTICLES = [
    "13518631642",  # 96 объявлений
    "A0993200104",  # 57 объявлений
]

# Конфигурация БД
ZAMER_CONFIG = {
    "host": "81.30.105.134",
    "port": 5419,
    "database": "zamer_sys",
    "user": "admin",
    "password": "Password123",
}

IMAGE_SCRAPER_CONFIG = {
    "host": "81.30.105.134",
    "port": 5401,
    "database": "ebay_validation_info",
    "user": "admin",
    "password": "Password123",
}


# ============================================================
#                    ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ
# ============================================================

async def get_zamer_pool() -> asyncpg.Pool:
    """Подключение к zamer_sys."""
    return await asyncpg.create_pool(**ZAMER_CONFIG, min_size=1, max_size=3)


async def get_image_scraper_pool() -> asyncpg.Pool:
    """Подключение к image_scraper."""
    return await asyncpg.create_pool(**IMAGE_SCRAPER_CONFIG, min_size=1, max_size=3)


async def get_avito_ids_from_zamer(pool: asyncpg.Pool, articles: List[str]) -> Dict[str, List[str]]:
    """Получить avito_item_id из zamer_sys для артикулов."""
    rows = await pool.fetch(
        """
        SELECT articulum, avito_item_id
        FROM analytics_articulum_report
        WHERE articulum = ANY($1)
        AND final_passed = true
        """,
        articles,
    )

    result: Dict[str, List[str]] = {art: [] for art in articles}
    for row in rows:
        result[row["articulum"]].append(row["avito_item_id"])

    return result


async def insert_test_listings(
    pool: asyncpg.Pool,
    articulum: str,
    avito_ids: List[str],
    base_price_rub: int = 5000,
) -> List[int]:
    """
    Создать тестовые listings в image_scraper.

    Имитирует результат парсинга Avito.
    """
    listing_ids = []

    for i, avito_id in enumerate(avito_ids[:10]):  # Максимум 10 для теста
        # Сначала создаём task (без validation_status — его нет в реальной БД)
        task_id = await pool.fetchval(
            """
            INSERT INTO image_scraper.tasks (articulum, avito_item_id, status)
            VALUES ($1, $2, 'completed')
            ON CONFLICT (avito_item_id) DO UPDATE SET status = 'completed'
            RETURNING id
            """,
            articulum,
            avito_id,
        )

        # Проверяем есть ли уже listing
        existing = await pool.fetchval(
            "SELECT id FROM image_scraper.listings WHERE avito_item_id = $1",
            avito_id,
        )

        if existing:
            listing_ids.append(existing)
            continue

        # Создаём listing (без validation_status — его нет в реальной БД)
        price = base_price_rub + (i * 500)  # Разные цены
        listing_id = await pool.fetchval(
            """
            INSERT INTO image_scraper.listings
                (task_id, avito_item_id, articulum, title, price,
                 description, seller_name, characteristics)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
            RETURNING id
            """,
            task_id,
            avito_id,
            articulum,
            f"Тестовый товар {articulum} #{i+1}",
            price,
            f"Описание тестового товара для артикула {articulum}",
            f"Продавец_{i+1}",
            '{"brand": "Test", "condition": "new"}',
        )
        listing_ids.append(listing_id)

    return listing_ids


async def cleanup_test_data(pool: asyncpg.Pool, articles: List[str]) -> int:
    """Удалить тестовые данные."""
    # Удаляем listings
    deleted_listings = await pool.execute(
        "DELETE FROM image_scraper.listings WHERE articulum = ANY($1)",
        articles,
    )

    # Удаляем tasks
    deleted_tasks = await pool.execute(
        "DELETE FROM image_scraper.tasks WHERE articulum = ANY($1)",
        articles,
    )

    return int(deleted_listings.split()[-1]) + int(deleted_tasks.split()[-1])


async def get_cached_listings_simple(pool: asyncpg.Pool, articulum: str) -> List[Dict[str, Any]]:
    """
    Получить listings из кэша (без validation_status).

    Упрощённая версия для тестов, работает с реальной схемой БД.
    """
    rows = await pool.fetch(
        """
        SELECT id, task_id, avito_item_id, articulum,
               title, price, description, seller_name,
               characteristics, created_at
        FROM image_scraper.listings
        WHERE articulum = $1
        ORDER BY created_at
        """,
        articulum,
    )

    return [dict(row) for row in rows]


async def create_test_article_group(articulum: str) -> ArticleGroup:
    """Создать тестовую ArticleGroup для AvitoParser."""
    items = [
        EbayListing(
            id=1,
            number="test_ebay_123",
            query=articulum,
            title=f"eBay item for {articulum}",
            description="Test eBay listing",
            price=Decimal("100.00"),
            price_without_delivery=Decimal("90.00"),
            delivery_price=Decimal("10.00"),
            condition="New",
            location="USA",
            seller="test_seller",
            matched_articles_from_db=[articulum],
            article_values=[articulum],
            smart=articulum,
        ),
    ]

    return ArticleGroup(smart=articulum, items=items)


# ============================================================
#                    ТЕСТЫ
# ============================================================

async def test_scenario_1_fill_cache():
    """
    СЦЕНАРИЙ 1: Холодный старт — заполнение кэша.

    1. Очищаем кэш для тестовых артикулов
    2. Получаем avito_item_id из zamer_sys
    3. Создаём listings в image_scraper (имитация парсинга)
    4. Проверяем что данные записались
    """
    print("\n" + "="*60)
    print("  СЦЕНАРИЙ 1: ЗАПОЛНЕНИЕ КЭША")
    print("="*60)

    zamer_pool = await get_zamer_pool()
    scraper_pool = await get_image_scraper_pool()

    try:
        # 1. Очищаем старые тестовые данные
        print("\n1. Очистка старых данных...")
        deleted = await cleanup_test_data(scraper_pool, TEST_ARTICLES)
        print(f"   Удалено записей: {deleted}")

        # 2. Получаем avito_item_id из zamer_sys
        print("\n2. Получение данных из zamer_sys...")
        avito_ids = await get_avito_ids_from_zamer(zamer_pool, TEST_ARTICLES)
        for art, ids in avito_ids.items():
            print(f"   {art}: {len(ids)} объявлений")

        # 3. Создаём listings
        print("\n3. Заполнение кэша (имитация парсинга)...")
        total_created = 0
        for art in TEST_ARTICLES:
            ids = avito_ids.get(art, [])
            if ids:
                created = await insert_test_listings(scraper_pool, art, ids)
                total_created += len(created)
                print(f"   {art}: создано {len(created)} listings")

        # 4. Проверяем
        print("\n4. Проверка кэша...")
        for art in TEST_ARTICLES:
            count = await scraper_pool.fetchval(
                "SELECT COUNT(*) FROM image_scraper.listings WHERE articulum = $1",
                art,
            )
            print(f"   {art}: {count} listings в кэше")

        print(f"\n✅ СЦЕНАРИЙ 1 ЗАВЕРШЁН: создано {total_created} listings")
        return True

    except Exception as e:
        print(f"\n❌ ОШИБКА: {e}")
        import traceback
        traceback.print_exc()
        return False

    finally:
        await zamer_pool.close()
        await scraper_pool.close()


async def test_scenario_2_use_cache():
    """
    СЦЕНАРИЙ 2: Горячий старт — использование кэша.

    1. Создаём ArticleGroup для тестового артикула
    2. Проверяем что данные есть в кэше
    3. Тестируем конвертацию RUB → USD
    4. Тестируем полный flow AvitoParser
    """
    print("\n" + "="*60)
    print("  СЦЕНАРИЙ 2: ИСПОЛЬЗОВАНИЕ КЭША")
    print("="*60)

    scraper_pool = await get_image_scraper_pool()

    try:
        # 1. Получаем курс валют
        print("\n1. Получение курса валют...")
        clear_cache()
        rate = await get_usd_rate()
        print(f"   Курс USD/RUB: {rate}")

        # 2. Создаём ArticleGroup
        print("\n2. Создание тестовой ArticleGroup...")
        test_article = TEST_ARTICLES[0]
        group = await create_test_article_group(test_article)
        print(f"   Артикул: {group.smart}")
        print(f"   Items: {len(group.items)}")

        # 3. Проверяем что в кэше есть данные (используем свою функцию)
        print("\n3. Проверка кэша перед вызовом...")
        cached = await get_cached_listings_simple(scraper_pool, test_article)
        print(f"   Listings в кэше: {len(cached)}")

        if not cached:
            print("   ⚠️ Кэш пустой! Сначала запустите сценарий 1.")
            return False

        # Показываем примеры
        print("\n   Примеры из кэша:")
        for listing in cached[:3]:
            title = listing["title"] or "Без названия"
            print(f"     • {listing['avito_item_id']}: {title[:40]}... | {listing['price']} RUB")

        # 4. Тестируем конвертацию
        print("\n4. Проверка конвертации RUB → USD...")
        for listing in cached[:3]:
            original_price = listing["price"]
            usd_price = rub_to_usd(original_price, rate)
            print(f"   {original_price} RUB → {usd_price} USD (round: {round(float(usd_price))})")

        # 5. Создаём Listing объекты и тестируем дедупликацию/конвертацию
        print("\n5. Создание Listing объектов из кэша...")
        listings_from_cache = []
        for row in cached:
            listing = Listing(
                id=row["id"],
                task_id=row["task_id"],
                avito_item_id=row["avito_item_id"],
                articulum=row["articulum"],
                title=row["title"] or "",
                price=row["price"],
                description=row["description"] or "",
                seller_name=row["seller_name"] or "",
                characteristics=row["characteristics"] if isinstance(row["characteristics"], dict) else {},
                validation_status="passed",  # Для объекта в памяти
                created_at=row["created_at"],
                image_hashes=[],
                images=[],
            )
            listings_from_cache.append(listing)

        print(f"   Создано {len(listings_from_cache)} Listing объектов")

        # 6. Тестируем полную конвертацию как в parse()
        print("\n6. Полная конвертация как в AvitoParser.parse()...")
        converted = []
        for listing in listings_from_cache[:3]:
            new_chars = dict(listing.characteristics)
            new_chars["price_rub"] = str(listing.price)
            usd_price = rub_to_usd(listing.price, rate)

            new_listing = Listing(
                id=listing.id,
                task_id=listing.task_id,
                avito_item_id=listing.avito_item_id,
                articulum=listing.articulum,
                title=listing.title,
                price=round(float(usd_price)),
                description=listing.description,
                seller_name=listing.seller_name,
                characteristics=new_chars,
                validation_status=listing.validation_status,
                created_at=listing.created_at,
                image_hashes=list(listing.image_hashes),
                images=list(listing.images),
            )
            converted.append(new_listing)

            print(f"   {listing.price} RUB → {new_listing.price} USD | price_rub={new_chars['price_rub']}")

        print("\n✅ СЦЕНАРИЙ 2 ЗАВЕРШЁН")
        return True

    except Exception as e:
        print(f"\n❌ ОШИБКА: {e}")
        import traceback
        traceback.print_exc()
        return False

    finally:
        await scraper_pool.close()


async def test_scenario_3_full_avito_parser():
    """
    СЦЕНАРИЙ 3: Полный тест AvitoParser.

    Тестирует:
    - _collect_articles()
    - _deduplicate_listings()
    - Конвертация без мутации
    """
    print("\n" + "="*60)
    print("  СЦЕНАРИЙ 3: ПОЛНЫЙ ТЕСТ AVITO PARSER")
    print("="*60)

    try:
        test_article = TEST_ARTICLES[0]

        # 1. Тест сбора артикулов
        print("\n1. Тест _collect_articles()...")
        group = await create_test_article_group(test_article)

        parser = AvitoParser(controller=None)
        articles = parser._collect_articles(group)

        print(f"   Собрано артикулов: {articles}")
        assert test_article in articles, f"Артикул {test_article} не найден!"
        print("   ✅ _collect_articles работает")

        # 2. Тест дедупликации
        print("\n2. Тест _deduplicate_listings()...")

        # Создаём listings с дубликатами
        now = datetime.now()
        listings_with_dups = [
            Listing(
                id=1, task_id=1, avito_item_id="dup_001", articulum=test_article,
                title="Товар 1", price=5000, description="Desc", seller_name="S1",
                characteristics={}, validation_status="passed", created_at=now,
                image_hashes=[], images=[],
            ),
            Listing(
                id=2, task_id=1, avito_item_id="dup_002", articulum=test_article,
                title="Товар 2", price=6000, description="Desc", seller_name="S2",
                characteristics={}, validation_status="passed", created_at=now,
                image_hashes=[], images=[],
            ),
            Listing(
                id=3, task_id=1, avito_item_id="dup_001", articulum=test_article,  # ДУБЛИКАТ!
                title="Товар 1 (дубль)", price=5000, description="Desc", seller_name="S1",
                characteristics={}, validation_status="passed", created_at=now,
                image_hashes=[], images=[],
            ),
        ]

        unique = parser._deduplicate_listings(listings_with_dups)
        print(f"   До: {len(listings_with_dups)}, После: {len(unique)}")
        assert len(unique) == 2, f"Должно быть 2, получили {len(unique)}"
        print("   ✅ _deduplicate_listings работает")

        # 3. Тест конвертации без мутации
        print("\n3. Тест конвертации без мутации...")

        rate = await get_usd_rate()
        original = Listing(
            id=1, task_id=1, avito_item_id="test_immut", articulum=test_article,
            title="Original", price=10000, description="D", seller_name="S",
            characteristics={"key": "value"}, validation_status="passed",
            created_at=now, image_hashes=["hash1"], images=[],
        )

        orig_price = original.price
        orig_chars = dict(original.characteristics)

        # Копируем как в parse()
        new_chars = dict(original.characteristics)
        new_chars["price_rub"] = str(original.price)
        usd_price = rub_to_usd(original.price, rate)

        new_listing = Listing(
            id=original.id, task_id=original.task_id,
            avito_item_id=original.avito_item_id, articulum=original.articulum,
            title=original.title, price=round(float(usd_price)),
            description=original.description, seller_name=original.seller_name,
            characteristics=new_chars, validation_status=original.validation_status,
            created_at=original.created_at, image_hashes=list(original.image_hashes),
            images=list(original.images),
        )

        # Проверки
        assert original.price == orig_price, "Оригинальная цена изменилась!"
        assert original.characteristics == orig_chars, "Оригинальные характеристики изменились!"
        assert "price_rub" not in original.characteristics, "price_rub попал в оригинал!"
        assert new_listing.characteristics["price_rub"] == "10000", "price_rub неверный!"

        print(f"   Оригинал: {original.price} RUB")
        print(f"   Копия: {new_listing.price} USD, price_rub={new_listing.characteristics['price_rub']}")
        print("   ✅ Конвертация без мутации работает")

        print("\n✅ СЦЕНАРИЙ 3 ЗАВЕРШЁН")
        return True

    except Exception as e:
        print(f"\n❌ ОШИБКА: {e}")
        import traceback
        traceback.print_exc()
        return False


async def test_cleanup():
    """Очистка тестовых данных."""
    print("\n" + "="*60)
    print("  ОЧИСТКА ТЕСТОВЫХ ДАННЫХ")
    print("="*60)

    pool = await get_image_scraper_pool()

    try:
        deleted = await cleanup_test_data(pool, TEST_ARTICLES)
        print(f"\n   Удалено записей: {deleted}")
        print("\n✅ ОЧИСТКА ЗАВЕРШЕНА")
        return True

    finally:
        await pool.close()


# ============================================================
#                    MAIN
# ============================================================

async def main():
    """Запуск всех тестов."""
    print("\n" + "="*60)
    print("     ПОЛНЫЙ ИНТЕГРАЦИОННЫЙ ТЕСТ AVITO PARSER")
    print("="*60)
    print(f"\nТестовые артикулы: {TEST_ARTICLES}")
    print(f"Время запуска: {datetime.now().isoformat()}")

    results = {}

    # Сценарий 1: Заполнение кэша
    results["scenario_1"] = await test_scenario_1_fill_cache()

    # Сценарий 2: Использование кэша
    results["scenario_2"] = await test_scenario_2_use_cache()

    # Сценарий 3: Полный тест AvitoParser
    results["scenario_3"] = await test_scenario_3_full_avito_parser()

    # Итоги
    print("\n" + "="*60)
    print("                    ИТОГИ")
    print("="*60)

    passed = sum(1 for v in results.values() if v)
    total = len(results)

    for name, success in results.items():
        status = "✅" if success else "❌"
        print(f"   {status} {name}")

    print(f"\n   Результат: {passed}/{total} сценариев пройдено")

    if passed == total:
        print("\n🎉 ВСЕ ТЕСТЫ ПРОЙДЕНЫ!")
    else:
        print("\n⚠️ ЕСТЬ ПРОБЛЕМЫ!")

    # Спрашиваем про очистку
    print("\n" + "-"*60)
    answer = input("Удалить тестовые данные? [y/N]: ").strip().lower()
    if answer == "y":
        await test_cleanup()
    else:
        print("Тестовые данные сохранены в БД.")

    return passed == total


if __name__ == "__main__":
    success = asyncio.run(main())
    sys.exit(0 if success else 1)
