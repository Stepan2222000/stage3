"""
Модели данных для Agent 1 (классификация Qwen).

Трансформируют базовые модели для отправки в SiliconFlow API.
Содержит Pydantic модели для валидации ответа модели.
"""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field, field_validator

from src.models.base import Listing


# =============================================================================
# Pydantic модели для валидации ответа модели (tasks 2.9-2.10)
# =============================================================================


class ModelListingResult(BaseModel):
    """Результат классификации одного объявления от модели.

    Pydantic модель для валидации JSON ответа от Qwen.
    """

    avito_item_id: str = Field(..., description="ID объявления Avito")
    is_original: bool = Field(..., description="True = OEM оригинал, False = подделка/aftermarket")
    is_new: bool = Field(..., description="True = новый товар, False = б/у")
    reason: str = Field(..., description="Обоснование решения на русском языке")
    duplicate_of: Optional[str] = Field(None, description="avito_item_id оригинала если это дубликат")

    @field_validator("avito_item_id", "reason")
    @classmethod
    def non_empty_string(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("Поле не может быть пустым")
        return v.strip()

    @field_validator("is_new", mode="before")
    @classmethod
    def coerce_is_new(cls, v) -> bool:
        """Конвертирует null/None в False для консервативной оценки."""
        if v is None:
            return False  # Консервативно: если не определено — считаем б/у
        return bool(v)


class ModelReferencePhoto(BaseModel):
    """Эталонное фото из ответа модели.

    Указывает на конкретное фото конкретного объявления.
    """

    avito_item_id: str = Field(..., description="ID объявления-источника фото")
    image_order: int = Field(..., ge=1, description="Номер фото в объявлении (начиная с 1)")

    @field_validator("avito_item_id")
    @classmethod
    def non_empty_id(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("avito_item_id не может быть пустым")
        return v.strip()


class ModelResponse(BaseModel):
    """Полный ответ от модели Qwen.

    Валидирует структуру JSON ответа от SiliconFlow API.
    """

    listings: List[ModelListingResult] = Field(
        ..., description="Результаты классификации каждого объявления"
    )
    reference_photos: List[ModelReferencePhoto] = Field(
        default_factory=list, description="Эталонные фото для сравнения с eBay"
    )


# =============================================================================
# Dataclass модели для результата Agent 1 (tasks 2.17-2.18)
# =============================================================================


@dataclass
class ClassifiedListing:
    """Результат классификации одного объявления.

    Содержит исходные данные + результат от модели.
    """

    avito_item_id: str
    is_original: bool
    is_new: bool
    reason: str
    duplicate_of: Optional[str] = None
    original_id: Optional[str] = None  # ID оригинала после объединения дубликатов
    price: int = 0
    seller_name: str = ""


@dataclass
class DuplicateGroup:
    """Группа дубликатов с одним оригиналом."""

    original_id: str  # avito_item_id оригинала
    duplicate_ids: List[str] = field(default_factory=list)  # ID дубликатов
    source: str = ""  # Источник: "hash", "visual", "seller", "text"


@dataclass
class Agent1Result:
    """Полный результат работы Agent 1.

    Возвращается orchestrator после успешной классификации.
    """

    smart_article: str
    success: bool

    # Статистика
    avito_count: int = 0  # Всего объявлений от парсера
    original_count: int = 0  # Уникальных оригиналов после дедупликации
    duplicate_groups_count: int = 0  # Количество групп дубликатов

    # Цены
    min_price_rub: Optional[int] = None  # Минимальная цена в рублях
    min_price_usd: Optional[Decimal] = None  # Минимальная цена в USD

    # Эталонные фото (бинарные данные)
    reference_photos: List[bytes] = field(default_factory=list)

    # Детали по каждому объявлению
    details: List[ClassifiedListing] = field(default_factory=list)

    # Группы дубликатов
    duplicate_groups: List[DuplicateGroup] = field(default_factory=list)

    # Raw ответ модели (для отладки)
    raw_response: Optional[Dict[str, Any]] = None

    # REJECT причина (если success=False)
    reject_reason: Optional[str] = None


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

    # Оригинальные (несжатые) изображения для reference photos
    # Ключ: (avito_item_id, image_order) -> bytes
    # Сжатие применяется ТОЛЬКО для отправки в модель, reference photos сохраняются несжатыми
    original_images: Dict[Tuple[str, int], bytes] = field(default_factory=dict)

    # Объявления отфильтрованные по ключевым словам (не отправляются в модель)
    # Ключ: avito_item_id -> причина (например "Keyword: б/у")
    keyword_rejected: Dict[str, str] = field(default_factory=dict)

    # Полные данные отфильтрованных объявлений (для получения price, seller_name)
    keyword_rejected_listings: List["PreparedListing"] = field(default_factory=list)

    # Дедупликация по продавцу (seller_name + articulum)
    # Ключ: duplicate_id -> original_id
    seller_duplicates: Dict[str, str] = field(default_factory=dict)
    seller_duplicates_count: int = 0
