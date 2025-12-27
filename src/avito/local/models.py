"""
Модели данных для модуля Avito Parser (local).

Используются для передачи данных между orchestrator и модулем Avito.
"""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Optional, List

# Импортируем Listing из container модуля (переиспользуем)
from src.avito.container.app.models import Listing


@dataclass
class ArticleInput:
    """
    Входные данные для модуля Avito Parser.

    Передаётся от orchestrator при вызове модуля.

    Attributes:
        articulum: Артикул товара (OEM номер)
        ebay_price_usd: Минимальная цена eBay в USD (для pre-filtering)
        weight_kg: Вес товара в кг (для расчёта доставки), None если неизвестен
    """

    articulum: str
    ebay_price_usd: Decimal
    weight_kg: Optional[Decimal] = None


@dataclass
class AvitoParseResult:
    """
    Результат парсинга для одного артикула.

    Возвращается модулем Avito для каждого артикула.

    Attributes:
        articulum: Артикул товара
        listings: Список спарсенных объявлений (кэш + новые)
        from_cache: Количество объявлений из кэша
        newly_parsed: Количество новых спарсенных объявлений
        failed: Количество неудачных попыток парсинга
        filtered: Количество отфильтрованных pre-filtering
    """

    articulum: str
    listings: List[Listing] = field(default_factory=list)
    from_cache: int = 0
    newly_parsed: int = 0
    failed: int = 0
    filtered: int = 0

    @property
    def total(self) -> int:
        """Общее количество объявлений."""
        return len(self.listings)

    @property
    def has_data(self) -> bool:
        """Есть ли данные для артикула."""
        return len(self.listings) > 0


@dataclass
class GroupedAvitoResult:
    """
    Результат парсинга, сгруппированный по smart_article.

    Используется после группировки результатов обратно по smart_article.

    Attributes:
        smart_article: Идентификатор smart_article
        listings: Все объявления для группы (дедуплицированные)
        from_cache: Суммарное количество из кэша
        newly_parsed: Суммарное количество новых
        failed: Суммарное количество ошибок
        filtered: Суммарное количество отфильтрованных
    """

    smart_article: str
    listings: List[Listing] = field(default_factory=list)
    from_cache: int = 0
    newly_parsed: int = 0
    failed: int = 0
    filtered: int = 0

    @property
    def total(self) -> int:
        """Общее количество объявлений."""
        return len(self.listings)

    @property
    def has_new_data(self) -> bool:
        """Есть ли новые данные (не из кэша)."""
        return self.newly_parsed > 0
