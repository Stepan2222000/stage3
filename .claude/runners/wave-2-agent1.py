#!/usr/bin/env python3
"""
Runner для тестирования Agent 1 (tasks 2.1-2.8).

Тестирует:
- agent-1/start — точка входа
- agent-1/prepare-images — подготовка изображений
- agent-1/exit-no-photos — обработка объявлений без фото
- agent-1/deduplicate-by-hash — хеш-дедупликация
- agent1-reasoning/start — формирование system-промпта
- agent1-reasoning/classification-criteria — критерии OEM/FAKE
- agent1-reasoning/visual-dedup-criteria — критерии дедупликации
- agent1-reasoning/reference-photo-criteria — критерии эталонных фото
- agent1-reasoning/exit-prompt-ready — готовый промпт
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
from src.stages.agent1.classifier import classify_article, ClassificationResult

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

    result = await classify_article("TEST-SUCCESS", article_result)

    assert result.success, f"Expected success=True, got {result.success}"
    assert result.prepared_data is not None, "Expected prepared_data"
    assert len(result.prepared_data.listings_for_model) == 3, "Expected 3 listings"
    assert result.prepared_data.total_images == 6, f"Expected 6 images, got {result.prepared_data.total_images}"

    logger.info(f"✅ Успех: {result.success}")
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

    result = await classify_article("TEST-NO-PHOTOS", article_result)

    assert not result.success, f"Expected success=False, got {result.success}"
    assert result.reject_reason == "no_photos", f"Expected reason 'no_photos', got {result.reject_reason}"

    logger.info(f"✅ Успех: {result.success}")
    logger.info(f"✅ Причина отклонения: {result.reject_reason}")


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

    result = await classify_article("TEST-DEDUP", article_result)

    assert result.success
    assert result.prepared_data is not None

    # Должно быть 2 объявления для модели (1 дубликат удалён)
    assert len(result.prepared_data.listings_for_model) == 2, \
        f"Expected 2 listings, got {len(result.prepared_data.listings_for_model)}"

    # Проверяем что выбран дешёвый как оригинал
    dedup_map = result.prepared_data.dedup_map
    assert "item-dup-1" in dedup_map.duplicates, "item-dup-1 должен быть дубликатом"
    assert dedup_map.duplicates["item-dup-1"] == "item-dup-2", "Оригинал должен быть item-dup-2"

    logger.info(f"✅ Успех: {result.success}")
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

    result = await classify_article("TEST-MIXED", article_result)

    assert result.success
    assert result.prepared_data is not None
    # Объявления без фото НЕ отправляются в модель (REQ-4)
    assert len(result.prepared_data.listings_for_model) == 1, \
        f"Expected 1 listing (only with photo), got {len(result.prepared_data.listings_for_model)}"
    assert len(result.prepared_data.listings_no_photos) == 1
    assert "item-without-photo" in result.prepared_data.listings_no_photos

    logger.info(f"✅ Успех: {result.success}")
    logger.info(f"✅ Объявлений для модели: {len(result.prepared_data.listings_for_model)}")
    logger.info(f"✅ Объявлений без фото: {result.prepared_data.listings_no_photos}")


async def test_empty_case():
    """Тест: пустой артикул — REJECT."""
    logger.info("=" * 60)
    logger.info("ТЕСТ 5: Пустой артикул")
    logger.info("=" * 60)

    article_result = ArticleResult(
        articulum="TEST-EMPTY",
        listings=[],
    )

    result = await classify_article("TEST-EMPTY", article_result)

    # Пустой артикул также вызывает NoPhotosExit (пустой список = все без фото)
    assert not result.success
    assert result.reject_reason == "no_photos"

    logger.info(f"✅ Успех: {result.success}")
    logger.info(f"✅ Причина: {result.reject_reason}")


async def test_batch_processing():
    """Тест: пакетная обработка нескольких артикулов."""
    logger.info("=" * 60)
    logger.info("ТЕСТ 6: Пакетная обработка")
    logger.info("=" * 60)

    from src.stages.agent1.classifier import classify_batch

    # Создаём 5 артикулов для параллельной обработки
    articles_data = {}
    for i in range(5):
        listings = [
            create_test_listing(
                f"item-parallel-{i}",
                price=1000 * (i + 1),
                images=[create_test_image(1, f"parallel_data_{i}".encode())],
            ),
        ]
        articles_data[f"TEST-PARALLEL-{i}"] = ArticleResult(
            articulum=f"TEST-PARALLEL-{i}",
            listings=listings,
        )

    # Запускаем пакетную обработку
    results = await classify_batch(articles_data)

    success_count = sum(1 for r in results.values() if r.success)
    assert success_count == 5, f"Expected 5 success, got {success_count}"

    logger.info(f"✅ Параллельно обработано: {len(results)} артикулов")
    logger.info(f"✅ Успешных: {success_count}")


async def test_image_limits():
    """Тест: ограничение количества фото."""
    logger.info("=" * 60)
    logger.info("ТЕСТ 7: Ограничение фото (MAX_IMAGES_PER_LISTING)")
    logger.info("=" * 60)

    # Создаём объявление с 10 фото (больше лимита 5)
    images = [
        create_test_image(i, f"image_data_{i}".encode())
        for i in range(1, 11)
    ]

    listings = [
        create_test_listing(
            "item-many-photos",
            price=5000,
            images=images,
        ),
    ]

    article_result = ArticleResult(
        articulum="TEST-LIMITS",
        listings=listings,
    )

    result = await classify_article("TEST-LIMITS", article_result)

    assert result.success
    assert result.prepared_data is not None

    # Должно быть не больше MAX_IMAGES_PER_LISTING=5 фото
    listing = result.prepared_data.listings_for_model[0]
    assert len(listing.images) <= 5, f"Expected max 5 images, got {len(listing.images)}"

    logger.info(f"✅ Успех: {result.success}")
    logger.info(f"✅ Фото в объявлении (лимит 5): {len(listing.images)}")
    logger.info(f"✅ Всего фото для модели: {result.prepared_data.total_images}")


async def test_system_prompt():
    """Тест: формирование system-промпта (tasks 2.4-2.7)."""
    logger.info("=" * 60)
    logger.info("ТЕСТ 8: System-промпт (agent1-reasoning)")
    logger.info("=" * 60)

    from src.stages.agent1.prompt import build_system_prompt

    system_prompt = build_system_prompt()

    # Проверяем что промпт не пустой
    assert len(system_prompt) > 100, f"System prompt too short: {len(system_prompt)} chars"

    # Проверяем что содержит критерии классификации
    assert "ОРИГИНАЛ" in system_prompt or "is_original" in system_prompt, \
        "System prompt должен содержать критерии OEM"
    assert "ПОДДЕЛКА" in system_prompt or "is_original: false" in system_prompt, \
        "System prompt должен содержать критерии FAKE"

    # Проверяем что содержит критерии дедупликации
    assert "дублика" in system_prompt.lower() or "duplicate" in system_prompt.lower(), \
        "System prompt должен содержать критерии дедупликации"

    # Проверяем что содержит критерии эталонных фото
    assert "эталон" in system_prompt.lower() or "reference" in system_prompt.lower(), \
        "System prompt должен содержать критерии эталонных фото"

    # Проверяем что содержит JSON формат
    assert "json" in system_prompt.lower(), \
        "System prompt должен содержать JSON формат ответа"

    logger.info(f"✅ System prompt сформирован: {len(system_prompt)} символов")
    logger.info(f"✅ Содержит критерии OEM/FAKE: ДА")
    logger.info(f"✅ Содержит критерии дедупликации: ДА")
    logger.info(f"✅ Содержит критерии эталонных фото: ДА")
    logger.info(f"✅ Содержит JSON формат: ДА")


async def test_user_prompt():
    """Тест: формирование user-промпта (task 2.8)."""
    logger.info("=" * 60)
    logger.info("ТЕСТ 9: User-промпт (agent1-reasoning/exit-prompt-ready)")
    logger.info("=" * 60)

    from src.stages.agent1.prompt import build_user_prompt
    from src.models.agent1 import PreparedData, PreparedListing, ProcessedImage, DeduplicationMap

    # Создаём тестовые данные
    test_images = [
        ProcessedImage(
            avito_item_id="test-item-1",
            image_order=1,
            base64_data="dGVzdF9pbWFnZV9kYXRh",  # "test_image_data" в base64
            image_hash="abc123",
        ),
        ProcessedImage(
            avito_item_id="test-item-1",
            image_order=2,
            base64_data="dGVzdF9pbWFnZV9kYXRhXzI=",  # "test_image_data_2" в base64
            image_hash="def456",
        ),
    ]

    test_listings = [
        PreparedListing(
            avito_item_id="test-item-1",
            articulum="TEST-ART",
            title="Тестовые свечи зажигания Toyota",
            description="Оригинальные свечи зажигания для Toyota Camry",
            price=1500,
            seller_name="ТестПродавец",
            characteristics={"Состояние": "Новое"},
            images=test_images,
        ),
        PreparedListing(
            avito_item_id="test-item-2",
            articulum="TEST-ART",
            title="Фильтр масляный Denso",
            description="Масляный фильтр Denso для автомобилей Toyota",
            price=800,
            seller_name="АвтоЗапчасти",
            characteristics={"Бренд": "Denso"},
            images=[
                ProcessedImage(
                    avito_item_id="test-item-2",
                    image_order=1,
                    base64_data="ZmlsdGVyX2ltYWdl",  # "filter_image" в base64
                    image_hash="ghi789",
                ),
            ],
        ),
    ]

    dedup_map = DeduplicationMap(
        originals=test_listings,
        duplicates={},
        total_before=2,
        total_after=2,
    )

    prepared_data = PreparedData(
        smart_article="TEST-PROMPT",
        listings_for_model=test_listings,
        dedup_map=dedup_map,
        listings_no_photos=[],
        total_images=3,
    )

    # Формируем user prompt
    user_content = build_user_prompt(prepared_data)

    # Проверяем структуру
    assert isinstance(user_content, list), "User content должен быть списком"
    assert len(user_content) > 0, "User content не должен быть пустым"

    # Проверяем что есть текстовые элементы
    text_elements = [c for c in user_content if c.get("type") == "text"]
    assert len(text_elements) >= 1, "Должны быть текстовые элементы"

    # Проверяем что есть изображения в формате Base64
    image_elements = [c for c in user_content if c.get("type") == "image_url"]
    assert len(image_elements) == 3, f"Expected 3 images, got {len(image_elements)}"

    # Проверяем формат изображений
    for img in image_elements:
        url = img.get("image_url", {}).get("url", "")
        assert url.startswith("data:image/jpeg;base64,"), \
            f"Image URL должен начинаться с data:image/jpeg;base64, - got {url[:50]}"
        assert img.get("image_url", {}).get("detail") == "high", \
            "Image detail должен быть 'high'"

    # Проверяем что метаданные объявлений присутствуют
    all_text = " ".join(c.get("text", "") for c in text_elements)
    assert "test-item-1" in all_text, "Должен содержать avito_item_id первого объявления"
    assert "test-item-2" in all_text, "Должен содержать avito_item_id второго объявления"
    assert "1500" in all_text, "Должен содержать цену первого объявления"
    assert "TEST-PROMPT" in all_text, "Должен содержать артикул"

    logger.info(f"✅ User content: {len(user_content)} элементов")
    logger.info(f"✅ Текстовых элементов: {len(text_elements)}")
    logger.info(f"✅ Изображений: {len(image_elements)}")
    logger.info(f"✅ Формат Base64: корректный")
    logger.info(f"✅ Метаданные объявлений: присутствуют")


async def test_full_prompt():
    """Тест: полный промпт (build_prompt)."""
    logger.info("=" * 60)
    logger.info("ТЕСТ 10: Полный промпт (build_prompt)")
    logger.info("=" * 60)

    from src.stages.agent1.prompt import build_prompt, PromptMessages
    from src.models.agent1 import PreparedData, PreparedListing, ProcessedImage, DeduplicationMap

    # Создаём минимальные тестовые данные
    test_listing = PreparedListing(
        avito_item_id="full-test-item",
        articulum="FULL-TEST",
        title="Полный тест промпта",
        description="Тестовое описание для полного промпта",
        price=2000,
        seller_name="ТестПродавец",
        characteristics={},
        images=[
            ProcessedImage(
                avito_item_id="full-test-item",
                image_order=1,
                base64_data="ZnVsbF90ZXN0X2ltYWdl",
                image_hash="test123",
            ),
        ],
    )

    prepared_data = PreparedData(
        smart_article="FULL-TEST-ART",
        listings_for_model=[test_listing],
        dedup_map=DeduplicationMap(
            originals=[test_listing],
            duplicates={},
            total_before=1,
            total_after=1,
        ),
        listings_no_photos=[],
        total_images=1,
    )

    # Формируем полный промпт
    prompt_messages = build_prompt(prepared_data)

    # Проверяем тип
    assert isinstance(prompt_messages, PromptMessages), \
        f"Expected PromptMessages, got {type(prompt_messages)}"

    # Проверяем system message
    assert prompt_messages.system_message.get("role") == "system", \
        "System message role должен быть 'system'"
    assert len(prompt_messages.system_message.get("content", "")) > 100, \
        "System message content слишком короткий"

    # Проверяем user message
    assert prompt_messages.user_message.get("role") == "user", \
        "User message role должен быть 'user'"
    assert isinstance(prompt_messages.user_message.get("content"), list), \
        "User message content должен быть списком"

    # Проверяем to_messages_list
    messages_list = prompt_messages.to_messages_list()
    assert len(messages_list) == 2, f"Expected 2 messages, got {len(messages_list)}"
    assert messages_list[0]["role"] == "system"
    assert messages_list[1]["role"] == "user"

    logger.info(f"✅ PromptMessages создан")
    logger.info(f"✅ System message: {len(prompt_messages.system_message['content'])} символов")
    logger.info(f"✅ User message: {len(prompt_messages.user_message['content'])} элементов")
    logger.info(f"✅ to_messages_list: 2 сообщения")


async def test_prompt_integration():
    """Тест: интеграция prompt с classifier."""
    logger.info("=" * 60)
    logger.info("ТЕСТ 11: Интеграция prompt + classifier")
    logger.info("=" * 60)

    from src.stages.agent1.prompt import build_prompt

    # Используем результат classify_article для формирования промпта
    listings = [
        create_test_listing(
            "integration-item-1",
            price=3000,
            images=[
                create_test_image(1, b"integration_image_1"),
                create_test_image(2, b"integration_image_2"),
            ],
        ),
        create_test_listing(
            "integration-item-2",
            price=5000,
            images=[
                create_test_image(1, b"integration_image_3"),
            ],
        ),
    ]

    article_result = ArticleResult(
        articulum="TEST-INTEGRATION",
        listings=listings,
    )

    # Получаем PreparedData через classifier
    result = await classify_article("TEST-INTEGRATION", article_result)
    assert result.success
    assert result.prepared_data is not None

    # Формируем промпт из PreparedData
    prompt_messages = build_prompt(result.prepared_data)

    # Проверяем что промпт содержит данные из объявлений
    messages_list = prompt_messages.to_messages_list()
    user_content = messages_list[1]["content"]

    # Проверяем наличие метаданных
    all_text = " ".join(c.get("text", "") for c in user_content if c.get("type") == "text")
    assert "integration-item-1" in all_text
    assert "integration-item-2" in all_text

    # Проверяем количество изображений
    image_count = sum(1 for c in user_content if c.get("type") == "image_url")
    assert image_count == 3, f"Expected 3 images, got {image_count}"

    logger.info(f"✅ Интеграция успешна")
    logger.info(f"✅ PreparedData -> PromptMessages: OK")
    logger.info(f"✅ Изображений в промпте: {image_count}")
    logger.info(f"✅ Метаданные объявлений: присутствуют")


async def main():
    """Запуск всех тестов."""
    logger.info("=" * 60)
    logger.info("RUNNER: Agent 1 (tasks 2.1-2.8)")
    logger.info("=" * 60)

    try:
        # Tasks 2.1-2.3 (подготовка и дедупликация)
        await test_success_case()
        await test_no_photos_case()
        await test_deduplication_case()
        await test_mixed_case()
        await test_empty_case()
        await test_batch_processing()
        await test_image_limits()

        # Tasks 2.4-2.8 (формирование промпта)
        await test_system_prompt()
        await test_user_prompt()
        await test_full_prompt()
        await test_prompt_integration()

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
