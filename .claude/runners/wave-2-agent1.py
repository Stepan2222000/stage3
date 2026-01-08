#!/usr/bin/env python3
"""
Runner для тестирования Agent 1 (tasks 2.1, 2.2, 2.3).

Тестирует:
- agent-1/start — точка входа с семафором
- agent-1/prepare-images — подготовка изображений
- agent-1/exit-no-photos — обработка объявлений без фото
- agent-1/deduplicate-by-hash — хеш-дедупликация
"""

import asyncio
import hashlib
import logging
import sys
from pathlib import Path

# Добавляем корень проекта в PYTHONPATH
project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root))

from src.models.base import ArticleResult, Image, Listing
from src.stages.agent1 import process_article
from src.stages.agent1.classifier import ProcessResult

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)
logger = logging.getLogger("runner")


def create_test_image(order: int, data: bytes) -> Image:
    """Создаёт тестовое изображение."""
    return Image(
        image_order=order,
        image_data=data,
        image_hash=hashlib.sha256(data).hexdigest(),
    )


def create_test_listing(
    item_id: str,
    price: int,
    images: list[Image] | None = None,
    articulum: str = "TEST-123",
) -> Listing:
    """Создаёт тестовое объявление."""
    return Listing(
        avito_item_id=item_id,
        articulum=articulum,
        title=f"Тестовый товар {item_id}",
        description=f"Описание товара {item_id}",
        price=price,
        seller_name=f"Продавец {item_id}",
        characteristics={"Состояние": "Новое"},
        images=images or [],
    )


async def test_success_case():
    """Тест: успешная обработка с фото."""
    logger.info("=" * 60)
    logger.info("ТЕСТ 1: Успешная обработка (объявления с фото)")
    logger.info("=" * 60)

    # Создаём тестовые данные: 3 объявления с уникальными фото
    listings = [
        create_test_listing(
            "item-001",
            price=5000,
            images=[
                create_test_image(1, b"unique_image_1_data"),
                create_test_image(2, b"unique_image_1_extra"),
            ],
        ),
        create_test_listing(
            "item-002",
            price=7000,
            images=[
                create_test_image(1, b"unique_image_2_data"),
            ],
        ),
        create_test_listing(
            "item-003",
            price=3000,
            images=[
                create_test_image(1, b"unique_image_3_data"),
                create_test_image(2, b"unique_image_3_extra"),
                create_test_image(3, b"unique_image_3_third"),
            ],
        ),
    ]

    article_result = ArticleResult(
        articulum="TEST-SUCCESS",
        listings=listings,
        from_cache=0,
        newly_parsed=3,
    )

    result = await process_article(article_result)

    assert result.status == ProcessResult.SUCCESS, f"Expected SUCCESS, got {result.status}"
    assert result.prepared_data is not None, "Expected prepared_data"
    assert len(result.prepared_data.listings_for_model) == 3, "Expected 3 listings"
    assert result.prepared_data.total_images == 6, f"Expected 6 images, got {result.prepared_data.total_images}"

    logger.info(f"✅ Статус: {result.status}")
    logger.info(f"✅ Объявлений для модели: {len(result.prepared_data.listings_for_model)}")
    logger.info(f"✅ Всего фото: {result.prepared_data.total_images}")
    logger.info(f"✅ Дубликатов: {len(result.prepared_data.dedup_map.duplicates)}")


async def test_no_photos_case():
    """Тест: все объявления без фото — REJECT."""
    logger.info("=" * 60)
    logger.info("ТЕСТ 2: Все объявления без фото (REJECT)")
    logger.info("=" * 60)

    listings = [
        create_test_listing("item-no-photo-1", price=1000, images=[]),
        create_test_listing("item-no-photo-2", price=2000, images=[]),
    ]

    article_result = ArticleResult(
        articulum="TEST-NO-PHOTOS",
        listings=listings,
    )

    result = await process_article(article_result)

    assert result.status == ProcessResult.REJECT_NO_PHOTOS, f"Expected REJECT_NO_PHOTOS, got {result.status}"
    assert result.reject_reason == "no_photos", f"Expected reason 'no_photos', got {result.reject_reason}"

    logger.info(f"✅ Статус: {result.status}")
    logger.info(f"✅ Причина: {result.reject_reason}")


async def test_deduplication_case():
    """Тест: дедупликация по хешам."""
    logger.info("=" * 60)
    logger.info("ТЕСТ 3: Хеш-дедупликация (дубликаты)")
    logger.info("=" * 60)

    # Два объявления с ОДИНАКОВЫМИ фото (одинаковый хеш)
    same_image_data = b"same_image_data_for_duplicates"

    listings = [
        create_test_listing(
            "item-dup-1",
            price=10000,  # Дороже — будет дубликат
            images=[create_test_image(1, same_image_data)],
        ),
        create_test_listing(
            "item-dup-2",
            price=5000,  # Дешевле — будет оригинал
            images=[create_test_image(1, same_image_data)],
        ),
        create_test_listing(
            "item-unique",
            price=7000,
            images=[create_test_image(1, b"unique_different_data")],
        ),
    ]

    article_result = ArticleResult(
        articulum="TEST-DEDUP",
        listings=listings,
    )

    result = await process_article(article_result)

    assert result.status == ProcessResult.SUCCESS
    assert result.prepared_data is not None

    # Должно быть 2 объявления для модели (1 дубликат удалён)
    assert len(result.prepared_data.listings_for_model) == 2, \
        f"Expected 2 listings, got {len(result.prepared_data.listings_for_model)}"

    # Проверяем что выбран дешёвый как оригинал
    dedup_map = result.prepared_data.dedup_map
    assert "item-dup-1" in dedup_map.duplicates, "item-dup-1 должен быть дубликатом"
    assert dedup_map.duplicates["item-dup-1"] == "item-dup-2", "Оригинал должен быть item-dup-2"

    logger.info(f"✅ Статус: {result.status}")
    logger.info(f"✅ Объявлений до дедупликации: {dedup_map.total_before}")
    logger.info(f"✅ Объявлений после дедупликации: {dedup_map.total_after}")
    logger.info(f"✅ Связи дубликатов: {dedup_map.duplicates}")


async def test_mixed_case():
    """Тест: смешанный случай (с фото и без)."""
    logger.info("=" * 60)
    logger.info("ТЕСТ 4: Смешанный случай (часть без фото)")
    logger.info("=" * 60)

    listings = [
        create_test_listing(
            "item-with-photo",
            price=5000,
            images=[create_test_image(1, b"photo_data")],
        ),
        create_test_listing("item-without-photo", price=3000, images=[]),
    ]

    article_result = ArticleResult(
        articulum="TEST-MIXED",
        listings=listings,
    )

    result = await process_article(article_result)

    assert result.status == ProcessResult.SUCCESS
    assert result.prepared_data is not None
    assert len(result.prepared_data.listings_for_model) == 1
    assert len(result.prepared_data.listings_no_photos) == 1
    assert "item-without-photo" in result.prepared_data.listings_no_photos

    logger.info(f"✅ Статус: {result.status}")
    logger.info(f"✅ Объявлений для модели: {len(result.prepared_data.listings_for_model)}")
    logger.info(f"✅ Объявлений без фото: {result.prepared_data.listings_no_photos}")


async def test_empty_case():
    """Тест: пустой артикул — REJECT."""
    logger.info("=" * 60)
    logger.info("ТЕСТ 5: Пустой артикул (REJECT)")
    logger.info("=" * 60)

    article_result = ArticleResult(
        articulum="TEST-EMPTY",
        listings=[],
    )

    result = await process_article(article_result)

    assert result.status == ProcessResult.REJECT_EMPTY
    assert result.reject_reason == "no_listings"

    logger.info(f"✅ Статус: {result.status}")
    logger.info(f"✅ Причина: {result.reject_reason}")


async def test_semaphore():
    """Тест: проверка работы семафора (параллельная обработка)."""
    logger.info("=" * 60)
    logger.info("ТЕСТ 6: Семафор (параллельная обработка)")
    logger.info("=" * 60)

    # Создаём 5 артикулов для параллельной обработки
    articles = []
    for i in range(5):
        listings = [
            create_test_listing(
                f"item-parallel-{i}",
                price=1000 * i,
                images=[create_test_image(1, f"parallel_data_{i}".encode())],
            ),
        ]
        articles.append(
            ArticleResult(
                articulum=f"TEST-PARALLEL-{i}",
                listings=listings,
            )
        )

    # Запускаем параллельно
    results = await asyncio.gather(*[process_article(a) for a in articles])

    success_count = sum(1 for r in results if r.status == ProcessResult.SUCCESS)
    assert success_count == 5, f"Expected 5 success, got {success_count}"

    logger.info(f"✅ Параллельно обработано: {len(results)} артикулов")
    logger.info(f"✅ Успешных: {success_count}")


async def main():
    """Запуск всех тестов."""
    logger.info("=" * 60)
    logger.info("RUNNER: Agent 1 (tasks 2.1, 2.2, 2.3)")
    logger.info("=" * 60)

    try:
        await test_success_case()
        await test_no_photos_case()
        await test_deduplication_case()
        await test_mixed_case()
        await test_empty_case()
        await test_semaphore()

        logger.info("=" * 60)
        logger.info("✅ ВСЕ ТЕСТЫ ПРОЙДЕНЫ УСПЕШНО")
        logger.info("=" * 60)

    except AssertionError as e:
        logger.error(f"❌ ТЕСТ ПРОВАЛЕН: {e}")
        sys.exit(1)
    except Exception as e:
        logger.exception(f"❌ ОШИБКА: {e}")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
