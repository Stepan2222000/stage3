"""
Утилиты для подготовки изображений Agent 1.

@alg: agent-1/prepare-images
"""
import base64
import io
from datetime import datetime
from typing import List, Tuple, Any, TYPE_CHECKING

import structlog
from PIL import Image

if TYPE_CHECKING:
    from ...config import Config

log = structlog.get_logger(__name__)


def resize_image(image_data: bytes, max_size: int, quality: int) -> bytes:
    """
    Ресайз изображения для экономии токенов при отправке в модель.

    Args:
        image_data: Исходные бинарные данные изображения
        max_size: Максимальный размер стороны (например, 448)
        quality: JPEG качество (1-100)

    Returns:
        Сжатые бинарные данные JPEG
    """
    try:
        img = Image.open(io.BytesIO(image_data))

        # Конвертируем в RGB если нужно (для JPEG)
        if img.mode in ('RGBA', 'P'):
            img = img.convert('RGB')

        # Ресайз с сохранением пропорций
        img.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)

        # Сохраняем в JPEG
        output = io.BytesIO()
        img.save(output, format='JPEG', quality=quality, optimize=True)
        return output.getvalue()

    except Exception as e:
        log.warning("image_resize_failed", error=str(e))
        # Возвращаем оригинал если ресайз не удался
        return image_data


def prepare_images(
    listings: List[Any],
    config: "Config",
) -> Tuple[List[dict], List[Any]]:
    """
    Подготавливает изображения для отправки в модель.

    Алгоритм равномерной выборки:
    1. Фильтрация объявлений без фото → FAKE
    2. Сортировка: новые объявления в приоритете
    3. По 1 фото (image_order=1) от каждого объявления
    4. Добиваем до лимита MAX_IMAGES_PER_CALL

    Args:
        listings: Список объявлений (Listing из avito_data_scrape)
        config: Конфигурация с лимитами

    Returns:
        Tuple[listings_with_images, no_photo_listings]:
        - listings_with_images: подготовленные данные для промпта
        - no_photo_listings: объявления без фото (автоматически FAKE)

    @alg: agent-1/prepare-images
    """
    max_images = config.AGENT1_MAX_IMAGES_PER_CALL
    max_listings = config.AGENT1_MAX_LISTINGS_PER_CALL

    # Разделяем на объявления с фото и без
    with_photos = []
    no_photos = []

    for listing in listings:
        if hasattr(listing, "images") and listing.images:
            with_photos.append(listing)
        else:
            no_photos.append(listing)

    log.info(
        "prepare_images_split",
        with_photos=len(with_photos),
        no_photos=len(no_photos),
    )

    # Сортируем: новые в приоритете (по created_at desc, если есть)
    with_photos.sort(
        key=lambda x: getattr(x, "created_at", None) or datetime.min,
        reverse=True,
    )

    # Ограничиваем количество объявлений
    with_photos = with_photos[:max_listings]

    # Равномерная выборка фото
    prepared = []
    total_images = 0

    # Раунд 1: по 1 фото от каждого объявления
    for listing in with_photos:
        if total_images >= max_images:
            break

        # Сортируем один раз и кэшируем
        sorted_images = sorted(listing.images, key=lambda x: x.image_order)
        if not sorted_images:
            continue

        first_image = sorted_images[0]
        # Ресайз для экономии токенов
        resized_data = resize_image(
            first_image.image_data,
            config.AGENT1_IMAGE_MAX_SIZE,
            config.AGENT1_IMAGE_QUALITY,
        )
        prepared.append({
            "avito_item_id": listing.avito_item_id,
            "title": listing.title,
            "price": listing.price,
            "seller_name": listing.seller_name,
            "description": listing.description,
            "characteristics": listing.characteristics or {},
            "images": [{
                "image_order": first_image.image_order,
                "base64": base64.b64encode(resized_data).decode("utf-8"),
            }],
            "_listing": listing,
            "_sorted_images": sorted_images,  # Кэшируем для раунда 2
        })
        total_images += 1

    # Раунд 2: добиваем до лимита (2-е, 3-е фото и т.д.)
    for round_num in range(2, config.AGENT1_MAX_IMAGES_PER_LISTING + 1):
        if total_images >= max_images:
            break

        for item in prepared:
            if total_images >= max_images:
                break

            # Используем кэшированный отсортированный список
            sorted_images = item["_sorted_images"]

            if len(sorted_images) >= round_num:
                img = sorted_images[round_num - 1]
                # Ресайз для экономии токенов
                resized_data = resize_image(
                    img.image_data,
                    config.AGENT1_IMAGE_MAX_SIZE,
                    config.AGENT1_IMAGE_QUALITY,
                )
                item["images"].append({
                    "image_order": img.image_order,
                    "base64": base64.b64encode(resized_data).decode("utf-8"),
                })
                total_images += 1

    log.info(
        "prepare_images_done",
        listings_prepared=len(prepared),
        total_images=total_images,
    )

    return prepared, no_photos


def get_image_by_order(listing: Any, image_order: int) -> bytes | None:
    """
    Извлекает бинарные данные изображения по порядку.

    Args:
        listing: Объявление с images
        image_order: Порядковый номер (1, 2, 3...)

    Returns:
        bytes или None если не найдено
    """
    if not hasattr(listing, "images") or not listing.images:
        return None

    for img in listing.images:
        if img.image_order == image_order:
            return img.image_data

    return None
