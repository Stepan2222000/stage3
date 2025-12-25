"""
Parser - сохранение данных карточки товара в БД.

Iteration 4: Миграция на новый API avito-library.
- Парсинг теперь выполняется в avito_library.parse_card()
- Parser только сохраняет готовые данные в БД

Реализует:
- Сохранение листинга в таблицу listings
- Сохранение изображений с SHA256 дедупликацией
- Извлечение seller_name из seller dict

Validates: REQ-PAR-002
"""

import hashlib
from typing import Optional, List, Any, Tuple

from .database import Database
from .models import Task
from .logging_config import get_logger

logger = get_logger(__name__)


class Parser:
    """
    Сохранение данных карточки товара в БД.

    Iteration 4: Парсинг теперь в avito_library.parse_card().
    Parser получает готовый CardData и сохраняет в БД.

    Реализует:
    1. Сохранение listing в БД (извлечение seller_name из seller dict)
    2. Сохранение images с SHA256 дедупликацией

    Attributes:
        worker_id: ID воркера для логирования

    Validates: REQ-PAR-002
    """

    def __init__(self, worker_id: str):
        """
        Инициализация Parser.

        Args:
            worker_id: Уникальный идентификатор воркера
        """
        self.worker_id = worker_id

    async def save_card_data(
        self,
        task: Task,
        card_data: Any,
    ) -> Tuple[Optional[int], List[str]]:
        """
        Сохранение данных карточки в БД.

        Iteration 4: Получает готовый CardData от parse_card из avito-library.

        Args:
            task: Текущая задача
            card_data: CardData от avito_library.parse_card()

        Returns:
            Tuple[listing_id, errors]: ID листинга и список ошибок

        Validates: REQ-PAR-002-2, REQ-PAR-002-4, REQ-PAR-002-5
        """
        errors: List[str] = []

        # Добавляем ошибки скачивания изображений (если есть)
        if card_data.images_errors:
            errors.extend(card_data.images_errors)
            logger.warning(
                "Image download errors from parse_card",
                worker_id=self.worker_id,
                task_id=task.id,
                errors=card_data.images_errors,
                error_count=len(card_data.images_errors),
            )

        try:
            # Шаг 1: Сохранение listing
            listing_id = await self._save_listing(task, card_data)
            logger.info(
                "Listing saved",
                worker_id=self.worker_id,
                task_id=task.id,
                listing_id=listing_id,
                title=card_data.title[:50] if card_data.title else None,
                price=card_data.price,
            )

        except Exception as e:
            logger.error(
                "Save listing failed",
                worker_id=self.worker_id,
                task_id=task.id,
                error=str(e),
                exc_info=True,
            )
            return None, [str(e)]

        try:
            # Шаг 2: Сохранение images
            images = card_data.images or []
            if images:
                saved_count, skipped_count = await self._save_images(listing_id, images)
                logger.info(
                    "Images saved",
                    worker_id=self.worker_id,
                    task_id=task.id,
                    listing_id=listing_id,
                    saved_count=saved_count,
                    skipped_duplicates=skipped_count,
                    total_images=len(images),
                )
            else:
                logger.info(
                    "No images to save",
                    worker_id=self.worker_id,
                    task_id=task.id,
                    listing_id=listing_id,
                )

        except Exception as e:
            logger.error(
                "Save images failed",
                worker_id=self.worker_id,
                task_id=task.id,
                listing_id=listing_id,
                error=str(e),
                exc_info=True,
            )
            errors.append(str(e))
            # Listing уже сохранён, возвращаем его ID

        return listing_id, errors

    async def _save_listing(self, task: Task, card_data: Any) -> int:
        """
        Сохранение листинга в БД.

        Iteration 4: Извлечение seller_name из seller dict.

        Args:
            task: Задача
            card_data: CardData от avito-library

        Returns:
            listing_id: ID созданного листинга

        Validates: REQ-PAR-002-2, REQ-PAR-002-3
        """
        # Извлечение seller_name из seller dict
        # avito-library возвращает seller: {"name": ..., "profile_url": ...}
        seller_name = ""
        if card_data.seller:
            if isinstance(card_data.seller, dict):
                seller_name = card_data.seller.get("name", "") or ""
            elif hasattr(card_data.seller, 'name'):
                seller_name = getattr(card_data.seller, 'name', '') or ""
            else:
                seller_name = str(card_data.seller)

        listing_data = {
            'task_id': task.id,
            'avito_item_id': task.avito_item_id,
            'articulum': task.articulum,
            'title': card_data.title or "",
            'price': card_data.price or 0,
            'description': card_data.description or "",
            'seller_name': seller_name,
            'characteristics': card_data.characteristics or {},  # dict → JSONB
        }

        listing_id = await Database.save_listing_with_validation(listing_data)
        return listing_id

    async def _save_images(
        self,
        listing_id: int,
        images: List[bytes],
    ) -> Tuple[int, int]:
        """
        Сохранение изображений с SHA256 дедупликацией.

        Использует INSERT ON CONFLICT DO NOTHING — один запрос на изображение.
        Дубликаты определяются по результату save_image (None = дубликат).

        Args:
            listing_id: ID листинга
            images: Список бинарных данных изображений

        Returns:
            Tuple[saved_count, skipped_count]: Количество сохранённых и пропущенных

        Validates: REQ-PAR-002-4
        """
        saved_count = 0
        skipped_count = 0

        for order, image_bytes in enumerate(images, start=1):
            # Вычисление SHA256 хеша
            image_hash = hashlib.sha256(image_bytes).hexdigest()

            # Один запрос: INSERT ON CONFLICT DO NOTHING
            # save_image возвращает image_id или None (дубликат)
            image_id = await Database.save_image(
                listing_id,
                order,
                image_bytes,
                image_hash,
            )

            if image_id is not None:
                saved_count += 1
            else:
                logger.debug(
                    "Image skipped (duplicate)",
                    worker_id=self.worker_id,
                    image_order=order,
                    image_hash=image_hash[:16],
                )
                skipped_count += 1

        return saved_count, skipped_count

    @staticmethod
    def calculate_image_hash(image_bytes: bytes) -> str:
        """
        Вычисление SHA256 хеша изображения.

        Args:
            image_bytes: Бинарные данные изображения

        Returns:
            hex-encoded SHA256 hash
        """
        return hashlib.sha256(image_bytes).hexdigest()
