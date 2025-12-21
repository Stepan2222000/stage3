"""
Mock Agent 2 (Final Decision).

@alg: agent-2/start
"""
from decimal import Decimal
from typing import Optional

from ..models import ValidationDecision, ArticleGroup, EbayListing


class MockAgent2:
    """
    Mock для Agent 2 этапа.

    Возвращает предсказуемые результаты для тестирования Orchestrator.
    """

    def __init__(self, default_decision: str = "buy"):
        self.default_decision = default_decision
        self._responses: dict[str, ValidationDecision] = {}

    def set_response(self, ebay_item_id: str, result: ValidationDecision) -> None:
        """Установить кастомный ответ для конкретного eBay item."""
        self._responses[ebay_item_id] = result

    async def analyze(self, item: EbayListing, group: ArticleGroup) -> ValidationDecision:
        """
        Финальный анализ eBay item.

        @alg: agent-2/start
        """
        if item.number in self._responses:
            return self._responses[item.number]

        return ValidationDecision(
            decision=self.default_decision,
            reject_type=None,
            max_buy_price=float(group.max_buy_price) if group.max_buy_price else 71.0,
            reasoning="Mock: оригинальный товар, экономика выгодна",
        )
