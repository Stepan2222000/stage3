"""
Модели данных системы валидации.
"""
from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class SessionStatus(str, Enum):
    """Статус сессии обработки."""
    RUNNING = "running"
    COMPLETED = "completed"
    ERROR = "error"


class ItemStatus(str, Enum):
    """Статус товара в обработке."""
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    SKIPPED = "skipped"
    ERROR = "error"


class EbayListing(BaseModel):
    """
    Объявление eBay — входные данные для валидации.

    Структура соответствует docs: ebay-listing-structure
    """
    # Базовые поля
    id: int = Field(..., description="ID в PostgreSQL")
    number: str = Field(..., description="eBay Item ID (например '1234567890')")
    query: str = Field(default="", description="Артикул поиска")
    title: str = Field(..., description="Заголовок объявления")
    description: Optional[str] = Field(default=None, description="Описание")

    # Цены (всегда в USD)
    price: Decimal = Field(..., description="Полная цена в USD")
    price_without_delivery: Decimal = Field(default=Decimal("0"), description="Цена без доставки")
    delivery_price: Decimal = Field(default=Decimal("0"), description="Стоимость доставки")

    # Характеристики
    condition: str = Field(default="", description="Состояние ('New', 'Used', etc.)")
    location: str = Field(default="", description="Локация продавца ('USA', etc.)")
    seller: str = Field(default="", description="Имя продавца")
    seller_id: Optional[str] = Field(default=None, description="ID продавца (только NEW система)")

    # Item Specifics (после загрузки)
    item_specifics: Optional[dict] = Field(default=None, description="{'MPN': '...', 'Brand': '...'}")
    brand_values: Optional[list[str]] = Field(default=None, description="Извлечённые бренды")
    article_values: Optional[list[str]] = Field(default=None, description="Извлечённые артикулы")
    country_region: Optional[str] = Field(default=None, description="Страна/регион")

    # Поля NEW системы
    articles: Optional[list[str]] = Field(default=None, description="Все варианты артикула")
    matched_articles_from_db: Optional[list[str]] = Field(default=None, description="Найденные в Smart таблице")

    class Config:
        frozen = False


class Session(BaseModel):
    """Сессия обработки пакета."""
    id: int
    started_at: datetime = Field(default_factory=datetime.now)
    finished_at: Optional[datetime] = None
    status: SessionStatus = SessionStatus.RUNNING
    total_items: int = 0
    processed_items: int = 0
    skipped_items: int = 0
    error_message: Optional[str] = None


class SmartArticleGroup(BaseModel):
    """Группа товаров с одним smart_article."""
    smart_article: str = Field(..., description="Идентификатор группировки")
    items: list[EbayListing] = Field(default_factory=list, description="Товары в группе")

    @property
    def count(self) -> int:
        """Количество товаров в группе."""
        return len(self.items)


class BatchResult(BaseModel):
    """Результат обработки пакета (волна 1)."""
    session: Session
    groups: list[SmartArticleGroup] = Field(default_factory=list)
    skipped_items: list[EbayListing] = Field(default_factory=list, description="Товары без smart_article")

    @property
    def total_groups(self) -> int:
        return len(self.groups)

    @property
    def total_items_in_groups(self) -> int:
        return sum(g.count for g in self.groups)
