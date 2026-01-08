"""
Модели данных для Agent 1 (классификация Qwen).

Трансформируют базовые модели для отправки в SiliconFlow API.
"""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Dict, List, Optional

from src.models.base import Listing


@dataclass
class ProcessedImage:
    """Изображение готовое для отправки в модель."""
    avito_item_id: str         # К какому объявлению относится
    image_order: int           # Порядок в объявлении
    base64_data: str           # Base64 encoded (вместо bytes)
    image_hash: str            # Для связи с дедупликацией


@dataclass
class PreparedListing:
    """Объявление подготовленное для модели."""
    avito_item_id: str
    articulum: str
    title: str
    description: str
    price: int
    seller_name: str
    characteristics: Dict[str, str] = field(default_factory=dict)
    images: List[ProcessedImage] = field(default_factory=list)
    is_fake_no_photos: bool = False  # Помечено как подделка (без фото)

    @classmethod
    def from_listing(cls, listing: Listing, images: List[ProcessedImage], is_fake: bool = False) -> "PreparedListing":
        """Создание из базового Listing."""
        return cls(
            avito_item_id=listing.avito_item_id,
            articulum=listing.articulum,
            title=listing.title,
            description=listing.description,
            price=listing.price,
            seller_name=listing.seller_name,
            characteristics=listing.characteristics,
            images=images,
            is_fake_no_photos=is_fake,
        )


@dataclass
class DeduplicationMap:
    """Результат хеш-дедупликации."""
    originals: List[PreparedListing]       # Объявления для отправки в модель
    duplicates: Dict[str, str] = field(default_factory=dict)  # duplicate_id -> original_id
    total_before: int = 0
    total_after: int = 0


@dataclass
class PreparedData:
    """Данные готовые для agent1-reasoning."""
    smart_article: str
    listings_for_model: List[PreparedListing]    # После дедупликации
    dedup_map: DeduplicationMap                  # Связи дубликатов
    listings_no_photos: List[str] = field(default_factory=list)  # avito_item_id без фото
    total_images: int = 0                        # Всего фото для модели
