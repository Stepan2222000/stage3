"""
Заглушка Avito Parser.

Validates: US-3
"""

from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional
import logging

logger = logging.getLogger(__name__)


# @scenario:avito-parser:cached-parsing#avito-listing
@dataclass
class AvitoListing:
    """Mock Avito объявление."""

    id: int
    avito_item_id: str
    articulum: str
    title: str
    price: int  # Рубли
    description: str
    seller_name: str
    photos: List[bytes] = field(default_factory=list)
    characteristics: Dict[str, str] = field(default_factory=dict)
    image_hashes: List[str] = field(default_factory=list)


# @scenario:avito-parser:cached-parsing#avito-parser-result
@dataclass
class AvitoParserResult:
    """Результат Avito Parser."""

    articulum: str
    listings: List[AvitoListing] = field(default_factory=list)
    from_cache: int = 0
    newly_parsed: int = 0
    failed: int = 0
    pending_ids: List[str] = field(default_factory=list)


# @scenario:avito-parser:cached-parsing#check-cache
# @scenario:avito-parser:cached-parsing#return-from-cache
# @scenario:avito-parser:cached-parsing#parse-pending
# @scenario:orchestration:cache-validation#24h-cache-valid
class AvitoParserStub:
    """
    Заглушка для Avito Parser.

    В реальной реализации интегрируется с avito_data_scrape.Controller.
    """

    # @scenario:avito-parser:cached-parsing#check-cache
    # @scenario:avito-parser:cached-parsing#return-from-cache
    # @scenario:avito-parser:cached-parsing#parse-pending
    async def parse(self, smart_article: str) -> AvitoParserResult:
        """
        Mock парсинг Avito.

        Args:
            smart_article: Артикул

        Returns:
            AvitoParserResult с mock данными (10 объявлений из кэша)
        """
        logger.info(f"AvitoParserStub: parsing {smart_article}")

        # Mock: 10 объявлений, все из кэша
        listings = [
            AvitoListing(
                id=i,
                avito_item_id=f"avito_{smart_article}_{i}",
                articulum=smart_article,
                title=f"Запчасть {smart_article} #{i}",
                price=5000 + i * 100,  # Рубли
                description="Mock описание оригинальной запчасти",
                seller_name=f"Продавец_{i}",
                photos=[],
                characteristics={"Состояние": "Новое"},
            )
            for i in range(10)
        ]

        return AvitoParserResult(
            articulum=smart_article,
            listings=listings,
            from_cache=10,
            newly_parsed=0,
            failed=0,
        )

    # @scenario:avito-parser:cached-parsing#parse-batch
    async def parse_batch(
        self,
        smart_articles: List[str]
    ) -> Dict[str, AvitoParserResult]:
        """
        Mock batch парсинг.

        Args:
            smart_articles: Список артикулов

        Returns:
            Dict[smart_article] -> AvitoParserResult
        """
        results = {}
        for sa in smart_articles:
            results[sa] = await self.parse(sa)
        return results
