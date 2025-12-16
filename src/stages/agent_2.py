"""
Заглушка Agent 2 (Final Decision).

Validates: US-7
"""

from dataclasses import dataclass, field
from typing import Optional, Dict, Any, List
import logging

from ..config import Decision, RejectType

logger = logging.getLogger(__name__)


# @scenario:agent2:final-decision#agent2-result
@dataclass
class Agent2Result:
    """Результат Agent 2."""

    ebay_item_id: str
    decision: str  # 'buy', 'reject', 'clarify'
    reject_type: Optional[str] = None  # 'fake', 'price', 'quality', etc.

    # Reasoning
    reasoning_full: str = ""

    # Оценки
    weight_assessment: Dict[str, Any] = field(default_factory=dict)
    economics_recalculated: Dict[str, Any] = field(default_factory=dict)
    originality_assessment: Dict[str, Any] = field(default_factory=dict)
    completeness_check: Dict[str, Any] = field(default_factory=dict)

    # CLARIFY
    clarify_message: Optional[str] = None
    max_buy_price: Optional[float] = None

    # Мета
    processing_time_ms: Optional[int] = None
    model_response_json: Optional[Dict[str, Any]] = None


# @scenario:agent2:final-decision#analyze-item
# @scenario:agent2:final-decision#originality-check
# @scenario:agent2:final-decision#completeness-check
# @scenario:economics:profit-calculation#step2-recalculate-economics
class Agent2Stub:
    """
    Заглушка для Agent 2.

    В реальной реализации использует VL модель (qwen-vl-72b) для:
    - Сравнения фото eBay с эталонами
    - Оценки оригинальности
    - Проверки комплектности
    - Расчёта экономики
    """

    # @scenario:agent2:final-decision#analyze-item
    # @scenario:agent2:final-decision#originality-check
    # @scenario:agent2:final-decision#completeness-check
    # @scenario:agent2:final-decision#decision-buy
    # @scenario:agent2:final-decision#decision-reject
    # @scenario:agent2:final-decision#decision-clarify
    async def analyze(
        self,
        ebay_item: Any,  # EbayItem
        smart_article: str,
        reference_photos: List[bytes],
        economics: Dict[str, Any]
    ) -> Agent2Result:
        """
        Mock финальный анализ.

        Args:
            ebay_item: eBay объявление
            smart_article: Артикул
            reference_photos: Эталонные фото
            economics: Экономические данные

        Returns:
            Agent2Result с mock данными (BUY)
        """
        logger.info(
            f"Agent2Stub: analyzing {ebay_item.number}, smart={smart_article}"
        )

        ebay_price = ebay_item.price
        max_buy_price = ebay_price * 1.2  # Mock: +20% маржа

        # Mock: BUY решение
        return Agent2Result(
            ebay_item_id=ebay_item.number,
            decision=Decision.BUY,
            reasoning_full=(
                f"Mock analysis: Item {ebay_item.number} is original OEM part. "
                f"Price ${ebay_price} is acceptable with max buy price ${max_buy_price:.2f}."
            ),
            max_buy_price=max_buy_price,
            weight_assessment={
                "estimated_kg": economics.get("weight_kg", 0.25),
                "source": "visual",
                "confidence": 0.85,
            },
            economics_recalculated={
                "ebay_price": ebay_price,
                "max_buy_price": max_buy_price,
                "margin_usd": max_buy_price - ebay_price,
                "min_price_avito_rub": economics.get("min_price_avito_rub"),
                "min_price_usa": economics.get("min_price_usa"),
            },
            originality_assessment={
                "is_original": True,
                "confidence": 0.95,
                "reasons": ["OEM packaging", "Correct branding", "Quality print"],
            },
            completeness_check={
                "is_complete": True,
                "missing_parts": [],
            },
            processing_time_ms=500,
        )

    # @scenario:agent2:final-decision#analyze-batch
    async def analyze_batch(
        self,
        items_with_context: List[Dict[str, Any]]
    ) -> Dict[str, Agent2Result]:
        """
        Mock batch анализ.

        Args:
            items_with_context: List of dicts with ebay_item, smart_article, reference_photos, economics

        Returns:
            Dict[ebay_item_id] -> Agent2Result
        """
        results = {}
        for ctx in items_with_context:
            result = await self.analyze(
                ctx["ebay_item"],
                ctx["smart_article"],
                ctx.get("reference_photos", []),
                ctx.get("economics", {}),
            )
            results[result.ebay_item_id] = result
        return results
