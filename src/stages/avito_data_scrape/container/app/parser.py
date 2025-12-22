"""
Parser - парсинг карточки товара через avito-library и сохранение в БД.

Реализует Algorithm 3 из design.md:
- Парсинг HTML через parse_card
- Сохранение листинга в таблицу listings
- Сохранение изображений с SHA256 дедупликацией
- Частичный парсинг при ошибках скачивания изображений

Validates: REQ-PAR-002
"""

import hashlib
from dataclasses import dataclass, field
from typing import Optional, Dict, List, Any, Tuple

from .database import Database
from .models import Task, TaskStatus
from .logging_config import get_logger

logger = get_logger(__name__)


@dataclass
class CardData:
    """
    Данные карточки товара от avito-library.

    Attributes:
        title: Заголовок объявления
        price: Цена (целое число)
        description: Описание
        seller_name: Имя продавца
        seller_url: URL профиля продавца
        characteristics: Характеристики товара (dict)
        images: Список бинарных данных изображений
        images_errors: Ошибки при скачивании изображений
    """
    title: str
    price: int
    description: str
    seller_name: str
    characteristics: Dict[str, str] = field(default_factory=dict)
    images: List[bytes] = field(default_factory=list)
    images_errors: List[str] = field(default_factory=list)
    seller_url: Optional[str] = None


# Импорт avito-library функций
# При отсутствии библиотеки используем заглушки для тестов
try:
    from avito_library import parse_card as avito_parse_card

    async def parse_card(html: str, fields: List[str] = None) -> CardData:
        """Обёртка над avito-library parse_card."""
        result = await avito_parse_card(html, fields=fields or [
            'title', 'price', 'description', 'seller',
            'characteristics', 'images'
        ])

        # avito-library может вернуть dict или объект
        # Проверяем тип и конвертируем в наш CardData
        if hasattr(result, 'title'):
            # result - объект с атрибутами (avito-library CardData)
            seller_info = getattr(result, 'seller', {}) or {}
            if hasattr(seller_info, 'name'):
                # seller - объект
                seller_name = getattr(seller_info, 'name', '')
                seller_url = getattr(seller_info, 'profile_url', None)
            elif isinstance(seller_info, dict):
                seller_name = seller_info.get('name', '')
                seller_url = seller_info.get('profile_url')
            else:
                seller_name = str(seller_info) if seller_info else ''
                seller_url = None

            return CardData(
                title=getattr(result, 'title', '') or '',
                price=getattr(result, 'price', 0) or 0,
                description=getattr(result, 'description', '') or '',
                seller_name=seller_name,
                seller_url=seller_url,
                characteristics=getattr(result, 'characteristics', {}) or {},
                images=getattr(result, 'images', []) or [],
                images_errors=getattr(result, 'images_errors', []) or [],
            )
        else:
            # result - dict
            seller = result.get('seller', {}) or {}
            return CardData(
                title=result.get('title', ''),
                price=result.get('price', 0),
                description=result.get('description', ''),
                seller_name=seller.get('name', '') if isinstance(seller, dict) else str(seller),
                seller_url=seller.get('profile_url') if isinstance(seller, dict) else None,
                characteristics=result.get('characteristics', {}),
                images=result.get('images', []),
                images_errors=result.get('images_errors', []),
            )

except ImportError:
    import logging as std_logging
    std_logging.warning("avito-library not installed, using stubs for testing")

    async def parse_card(html: str, fields: List[str] = None) -> CardData:
        """Заглушка для parse_card."""
        return CardData(
            title="Stub Title",
            price=0,
            description="Stub Description",
            seller_name="Stub Seller",
            characteristics={},
            images=[],
            images_errors=[],
        )


class Parser:
    """
    Парсер карточек товаров.

    Реализует Algorithm 3 из design.md:
    1. Парсинг HTML через avito-library
    2. Сохранение listing в БД
    3. Сохранение images с SHA256 дедупликацией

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

    async def parse_and_save(
        self,
        html: str,
        task: Task,
    ) -> Optional[int]:
        """
        Парсинг HTML и сохранение данных в БД.

        Args:
            html: HTML страницы объявления
            task: Текущая задача

        Returns:
            listing_id: ID созданного листинга или None при ошибке

        Validates: REQ-PAR-002-1, REQ-PAR-002-2
        """
        listing_id, _ = await self.parse_and_save_with_errors(html, task)
        return listing_id

    async def parse_and_save_with_errors(
        self,
        html: str,
        task: Task,
    ) -> Tuple[Optional[int], List[str]]:
        """
        Парсинг HTML и сохранение данных в БД с возвратом ошибок.

        Args:
            html: HTML страницы объявления
            task: Текущая задача

        Returns:
            Tuple[listing_id, errors]: ID листинга и список ошибок

        Validates: REQ-PAR-002-5, REQ-PAR-002-6
        """
        errors: List[str] = []

        try:
            # Шаг 1: Парсинг через avito-library
            logger.info(
                "Parsing card",
                worker_id=self.worker_id,
                task_id=task.id,
                avito_item_id=task.avito_item_id,
            )
            card_data = await parse_card(html)

            # Добавляем ошибки скачивания изображений
            if card_data.images_errors:
                errors.extend(card_data.images_errors)
                logger.warning(
                    "Image download errors",
                    worker_id=self.worker_id,
                    task_id=task.id,
                    errors=card_data.images_errors,
                    error_count=len(card_data.images_errors),
                )

        except Exception as e:
            logger.error(
                "Parse card failed",
                worker_id=self.worker_id,
                task_id=task.id,
                error=str(e),
                exc_info=True,
            )
            return None, [str(e)]

        try:
            # Шаг 2: Сохранение listing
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
            # Шаг 3: Сохранение images
            saved_count, skipped_count = await self._save_images(listing_id, card_data.images)
            logger.info(
                "Images saved",
                worker_id=self.worker_id,
                task_id=task.id,
                listing_id=listing_id,
                saved_count=saved_count,
                skipped_duplicates=skipped_count,
                total_images=len(card_data.images),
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

    async def _save_listing(self, task: Task, card_data: CardData) -> int:
        """
        Сохранение листинга в БД.

        Args:
            task: Задача
            card_data: Распарсенные данные

        Returns:
            listing_id: ID созданного листинга

        Validates: REQ-PAR-002-2, REQ-PAR-002-3
        """
        listing_data = {
            'task_id': task.id,
            'avito_item_id': task.avito_item_id,
            'articulum': task.articulum,
            'title': card_data.title,
            'price': card_data.price,
            'description': card_data.description,
            'seller_name': card_data.seller_name,
            'characteristics': card_data.characteristics,  # dict → JSONB
            'validation_status': task.validation_status.value,  # passed/rejected из задачи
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

            # Проверка дубликата
            exists = await Database.image_exists_by_hash(image_hash)
            if exists:
                logger.debug(
                    "Image skipped (duplicate)",
                    worker_id=self.worker_id,
                    image_order=order,
                    image_hash=image_hash[:16],
                )
                skipped_count += 1
                continue

            # Сохранение нового изображения
            await Database.save_image(
                listing_id,
                order,
                image_bytes,
                image_hash,
            )
            saved_count += 1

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
