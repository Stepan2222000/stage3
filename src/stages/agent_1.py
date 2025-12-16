"""
Заглушка Agent 1 (Filter Originals).

Validates: US-4
"""

from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional
from decimal import Decimal
import logging

from ..config import AvitoStatus

logger = logging.getLogger(__name__)


# @scenario:agent1:filter-originals#agent1-result
@dataclass
class Agent1Result:
    """Результат Agent 1."""

    smart_article: str
    original_count: int
    processed_count: int
    duplicate_groups_count: int

    # Детали по объявлениям
    listings_details: List[Dict[str, Any]] = field(default_factory=list)

    # Эталонные фото
    reference_photos: List[bytes] = field(default_factory=list)
    reference_photos_meta: List[Dict[str, Any]] = field(default_factory=list)

    # Результаты
    min_price_avito_rub: Decimal = Decimal("0")
    avito_status: str = AvitoStatus.OK  # ok, insufficient_originals, no_originals, model_error

    # Мета
    processing_time_ms: Optional[int] = None
    model_response_raw: Optional[str] = None


# @scenario:agent1:filter-originals#process-listings
# @scenario:agent1:filter-originals#insufficient-originals-reject
# @scenario:agent1:filter-originals#select-reference-photos
class Agent1Stub:
    """
    Заглушка для Agent 1.

    В реальной реализации использует ML модель для:
    - Фильтрации оригиналов от подделок
    - Дедупликации объявлений
    - Выбора эталонных фото
    """

    # @scenario:agent1:filter-originals#process-listings
    # @scenario:agent1:filter-originals#insufficient-originals-reject
    # @scenario:agent1:filter-originals#select-reference-photos
    # @scenario:agent1:filter-originals#calculate-min-price
    async def filter(
        self,
        smart_article: str,
        listings: List[Any]
    ) -> Agent1Result:
        """
        Mock фильтрация оригиналов.

        Args:
            smart_article: Артикул
            listings: Список AvitoListing

        Returns:
            Agent1Result с mock данными (8 оригиналов из 10)
        """
        logger.info(f"Agent1Stub: filtering {smart_article}, {len(listings)} listings")

        if not listings:
            return Agent1Result(
                smart_article=smart_article,
                original_count=0,
                processed_count=0,
                duplicate_groups_count=0,
                avito_status=AvitoStatus.NO_ORIGINALS,
            )

        # Mock: 8 оригиналов из 10
        original_count = min(8, len(listings))
        min_price = min(l.price for l in listings)

        listings_details = [
            {
                "avito_item_id": l.avito_item_id,
                "is_original": i < original_count,
                "is_new": True,
                "price": l.price,
                "reason": "OEM packaging" if i < original_count else "Fake packaging",
            }
            for i, l in enumerate(listings)
        ]

        # Определяем статус
        if original_count == 0:
            avito_status = AvitoStatus.NO_ORIGINALS
        elif original_count < 5:
            avito_status = AvitoStatus.INSUFFICIENT_ORIGINALS
        else:
            avito_status = AvitoStatus.OK

        return Agent1Result(
            smart_article=smart_article,
            original_count=original_count,
            processed_count=len(listings),
            duplicate_groups_count=0,
            listings_details=listings_details,
            reference_photos=[],  # Mock: пустой список
            reference_photos_meta=[],
            min_price_avito_rub=Decimal(str(min_price)),
            avito_status=avito_status,
            processing_time_ms=100,
        )

    # @scenario:agent1:filter-originals#filter-batch
    async def filter_batch(
        self,
        groups: Dict[str, List[Any]]
    ) -> Dict[str, Agent1Result]:
        """
        Mock batch фильтрация.

        Args:
            groups: Dict[smart_article] -> List[AvitoListing]

        Returns:
            Dict[smart_article] -> Agent1Result
        """
        results = {}
        for sa, listings in groups.items():
            results[sa] = await self.filter(sa, listings)
        return results
