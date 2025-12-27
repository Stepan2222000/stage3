"""
Модели данных для KB Check.
"""
from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Optional

from pydantic import BaseModel


class RejectReason(str, Enum):
    """Причины отклонения товара."""
    NO_EBAY_PRICE = "no_ebay_price"      # 2.7: цена eBay отсутствует
    FORMULA = "formula"                   # 2.8: цена выше потолка по формуле
    USER_LIMIT = "user_limit"             # 2.9: превышен лимит пользователя
    AGENT2_LIMIT = "agent2_limit"         # 2.10: fast reject по лимиту Agent 2
    USA_CHEAPER = "usa_cheaper"           # 2.11: в США дешевле
    EARLY_REJECT = "early_reject"         # 2.15: невыгодно по данным KB (early exit)


class NextStage(str, Enum):
    """Следующий этап обработки."""
    REJECT = "reject"                     # → results-storage
    AVITO_PARSER = "avito_parser"         # 2.17 → Avito Parser
    WEB_SEARCH = "web_search"             # 2.16 → Web Search
    AGENT2 = "agent2"                     # 2.14 → Agent 2 (early exit)


class KBData(BaseModel):
    """Данные из Knowledge Base для одного smart_article."""

    smart_article: str

    # Цена Avito (результат Agent 1)
    min_price_avito_usd: Optional[Decimal] = None
    min_price_updated_at: Optional[datetime] = None

    # Вес (приоритет: smart таблица → web_search)
    weight_kg: Optional[Decimal] = None
    weight_source: Optional[str] = None  # "smart" | "web_search"

    # Цена США (Web Search)
    price_usa_usd: Optional[Decimal] = None

    # Лимит Agent 2
    agent2_limit_usd: Optional[Decimal] = None
    agent2_limit_set_at: Optional[datetime] = None

    # Лимит пользователя
    user_limit_usd: Optional[Decimal] = None
    user_limit_override: bool = False  # True = OVERRIDE (игнорировать формулу)

    # Статусы
    has_reference_photos: bool = False
    has_web_search_data: bool = False
    original_count: int = 0


class KBCheckResult(BaseModel):
    """Результат проверки KB Check."""

    smart_article: str
    next_stage: NextStage

    # Причина (для REJECT)
    reject_reason: Optional[RejectReason] = None
    reject_message: Optional[str] = None

    # Экономические данные
    max_buy_price: Optional[Decimal] = None
    effective_limit: Optional[Decimal] = None
    delivery_cost: Optional[Decimal] = None
    margin: Optional[Decimal] = None

    # Данные для передачи дальше
    kb_data: Optional[KBData] = None
