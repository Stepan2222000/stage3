"""
Заглушка Web Search.

Validates: US-6
"""

from dataclasses import dataclass, field
from typing import Optional, Dict, Any, List
from decimal import Decimal
import logging

logger = logging.getLogger(__name__)


# @scenario:web-search:data-collection#web-search-result
@dataclass
class WebSearchResult:
    """Результат Web Search."""

    smart_article: str

    # Цена США
    min_price_usa: Optional[Decimal] = None
    min_price_source: Optional[str] = None
    min_price_brand: Optional[str] = None
    all_prices: List[Dict[str, Any]] = field(default_factory=list)

    # Вес
    weight_kg: Optional[Decimal] = None
    weight_source: Optional[str] = None  # 'smart', 'web_average'
    weight_values: List[Dict[str, Any]] = field(default_factory=list)

    # Объём
    volume_cm3: Optional[Decimal] = None
    volume_source: Optional[str] = None

    # Габариты
    dimensions: Dict[str, Any] = field(default_factory=dict)

    # Мета
    search_meta: Dict[str, Any] = field(default_factory=dict)
    search_completed: bool = True


# @scenario:web-search:data-collection#search-usa-price
# @scenario:web-search:data-collection#search-weight
# @scenario:web-search:data-collection#eternal-ttl
class WebSearchStub:
    """
    Заглушка для Web Search.

    В реальной реализации использует:
    - Serper API для поиска
    - Scrapfly для парсинга
    - RockAuto, eBay USA и другие источники
    """

    # @scenario:web-search:data-collection#search-usa-price
    # @scenario:web-search:data-collection#search-weight
    # @scenario:web-search:data-collection#search-volume
    async def search(self, smart_article: str) -> WebSearchResult:
        """
        Mock Web Search.

        Args:
            smart_article: Артикул

        Returns:
            WebSearchResult с mock данными
        """
        logger.info(f"WebSearchStub: searching {smart_article}")

        # Mock: найдена цена USA и вес
        return WebSearchResult(
            smart_article=smart_article,
            min_price_usa=Decimal("35.00"),
            min_price_source="rockauto.com",
            min_price_brand="DENSO",
            all_prices=[
                {"source": "rockauto.com", "price": 35.00, "brand": "DENSO"},
                {"source": "ebay.com", "price": 42.00, "brand": "DENSO"},
            ],
            weight_kg=Decimal("0.250"),
            weight_source="web_average",
            weight_values=[
                {"source": "amazon.com", "weight_kg": 0.24},
                {"source": "rockauto.com", "weight_kg": 0.26},
            ],
            volume_cm3=Decimal("500.0"),
            volume_source="web_average",
            dimensions={"length_cm": 10, "width_cm": 5, "height_cm": 10},
            search_completed=True,
        )

    # @scenario:web-search:data-collection#search-batch
    async def search_batch(
        self,
        smart_articles: List[str]
    ) -> Dict[str, WebSearchResult]:
        """
        Mock batch поиск.

        Args:
            smart_articles: Список артикулов

        Returns:
            Dict[smart_article] -> WebSearchResult
        """
        results = {}
        for sa in smart_articles:
            results[sa] = await self.search(sa)
        return results
