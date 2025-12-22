"""
Dataclass-модели для системы валидации.
"""
from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum
from typing import TYPE_CHECKING, Literal, Optional, List
from datetime import datetime

if TYPE_CHECKING:
    from .stages.avito_data_scrape.container.app.models import Listing as AvitoListing


# =============================================================================
# KB Check: Маршрутизация
# =============================================================================


class RoutingDecision(Enum):
    """Решение о маршрутизации группы после KB Check."""
    REJECT = "reject"                    # Fast reject → Results Storage
    EARLY_EXIT_AGENT2 = "early_exit"     # Все данные есть → Agent 2
    NEED_WEB_SEARCH = "need_web_search"  # Фото есть, Web Search нет
    NEED_AVITO = "need_avito"            # Нет фото или мало оригиналов


@dataclass
class RejectResult:
    """Результат fast reject."""
    type: str  # 'price', 'user_limit', 'agent_limit', 'usa_cheaper', 'error'
    reason: str


@dataclass
class SmartArticleData:
    """Данные по smart_article из таблицы smart_article_status."""
    smart_article: str
    min_price_avito_usd: Optional[Decimal] = None
    original_count: int = 0
    avito_status: Optional[str] = None  # 'ok', 'insufficient_originals'
    reference_photos_exist: bool = False
    web_search_data_exist: bool = False
    min_price_usa: Optional[Decimal] = None
    weight: Optional[float] = None
    volume: Optional[float] = None
    user_max_price: Optional[Decimal] = None
    agent_max_price: Optional[Decimal] = None
    agent_max_price_date: Optional[datetime] = None


@dataclass
class ReferencePhoto:
    """
    Эталонное фото для Agent 2.

    Хранится в reference_photos_data как BYTEA.
    Поля source_url и content_type убраны — не нужны.
    """
    photo_index: int
    photo_data: bytes


@dataclass
class EbayListing:
    """
    Структура eBay listing после обогащения item_specifics.

    Согласно docs:ebay-listing-structure из algorithms.yaml.
    """
    # Базовые поля
    id: int
    number: str  # eBay Item ID (например '1234567890')
    query: str  # артикул поиска
    title: str
    description: str
    price: Decimal  # полная цена в USD
    price_without_delivery: Decimal
    delivery_price: Decimal
    condition: str  # 'New', 'Used', etc.
    location: str  # 'USA', etc.
    seller: str
    seller_id: Optional[int] = None

    # Поля после загрузки item_specifics
    item_specifics: dict = field(default_factory=dict)
    brand_values: list[str] = field(default_factory=list)
    article_values: list[str] = field(default_factory=list)
    country_region: str = ""

    # Поля NEW системы
    articles: list[str] = field(default_factory=list)
    matched_articles_from_db: list[str] = field(default_factory=list)

    # Smart article (для группировки)
    smart: Optional[str] = None


@dataclass
class ArticleGroup:
    """
    Группа eBay listings с одинаковым smart (ID группировки запчасти).
    """
    smart: str  # ID группировки (PK в таблице parts_info.smart)
    items: list[EbayListing] = field(default_factory=list)

    # Данные из KB (после kb-check)
    avito_status: Optional[str] = None  # 'ok', 'insufficient_originals', None
    original_count: int = 0

    # Данные от mock-классов
    max_buy_price: Optional[Decimal] = None  # от Agent 1 mock
    min_price_usa: Optional[Decimal] = None  # от Web Search mock
    web_search_data: Optional[dict] = None

    # Reference данные от Agent 1
    reference_photos: List["ReferencePhoto"] = field(default_factory=list)
    min_price_avito_rub: Optional[Decimal] = None

    # Listings от Avito Parser (для Agent 1)
    avito_listings: List["AvitoListing"] = field(default_factory=list)

    # Новые поля для KB Check маршрутизации
    min_price_avito: Optional[Decimal] = None  # в USD
    weight: Optional[float] = None
    reference_photos_exist: bool = False
    routing_decision: Optional[RoutingDecision] = None


@dataclass
class StageResult:
    """Результат выполнения этапа."""
    status: Literal["success", "reject", "error"]
    data: dict = field(default_factory=dict)
    reject_reason: Optional[str] = None


@dataclass
class ValidationDecision:
    """
    Финальное решение Agent 2.
    """
    decision: Literal["buy", "reject", "clarify"]
    reject_type: Optional[str] = None  # 'fake', 'price', 'quality', 'usa_cheaper'
    max_buy_price: Optional[float] = None
    reasoning: str = ""


@dataclass
class SessionStatus:
    """Статус сессии обработки."""
    id: int
    batch_id: str
    status: str  # 'RUNNING', 'COMPLETED', 'FAILED'
    total_items: int
    processed_items: int
    created_at: datetime
    completed_at: Optional[datetime] = None


@dataclass
class KBCheckResult:
    """Результат проверки KB Check."""
    avito_status: Optional[str]  # 'ok', 'insufficient_originals', None
    original_count: int
    min_price_avito: Optional[Decimal] = None
    weight: Optional[float] = None
    reference_photos_exist: bool = False
    # Новые поля для KB Check
    min_price_usa: Optional[Decimal] = None
    user_max_price: Optional[Decimal] = None
    agent_max_price: Optional[Decimal] = None
    web_search_data_exist: bool = False
    routing_decision: Optional[RoutingDecision] = None
    reject_result: Optional[RejectResult] = None


@dataclass
class AvitoParserResult:
    """
    Результат парсинга Avito.

    Содержит объявления с Avito, включая изображения.
    Цены в listings уже конвертированы в USD.
    """
    newly_parsed: int
    from_cache: int
    listings: List["AvitoListing"] = field(default_factory=list)
    failed: int = 0


@dataclass
class Agent1Result:
    """Результат фильтрации Agent 1."""
    original_count: int
    reference_photos: List["ReferencePhoto"] = field(default_factory=list)
    min_price_avito_rub: Optional[Decimal] = None


@dataclass
class WebSearchResult:
    """Результат Web Search."""
    min_price_usa: Optional[Decimal] = None
    weight: Optional[float] = None
    volume: Optional[float] = None
    status: str = "success"


# Типы REJECT причин
class RejectType:
    NO_AVITO_DATA = "no_avito_data"
    CACHED_INSUFFICIENT = "cached_insufficient"
    INSUFFICIENT_ORIGINALS = "insufficient_originals"
    NO_ORIGINALS = "no_originals"
    PRICE_TOO_HIGH = "price_too_high"
    USA_CHEAPER = "usa_cheaper"
    FAKE = "fake"
    QUALITY = "quality"
