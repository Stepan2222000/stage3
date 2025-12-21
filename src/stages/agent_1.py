"""
Mock Agent 1 (Filter Originals).

@alg: agent-1/start
"""
from decimal import Decimal
from typing import Optional

from ..models import Agent1Result, ArticleGroup


class MockAgent1:
    """
    Mock для Agent 1 этапа.

    Возвращает предсказуемые результаты для тестирования Orchestrator.
    """

    def __init__(self, default_original_count: int = 6, default_max_buy_price: Decimal = Decimal("71.00")):
        self.default_original_count = default_original_count
        self.default_max_buy_price = default_max_buy_price
        self._responses: dict[str, Agent1Result] = {}

    def set_response(self, smart: str, result: Agent1Result) -> None:
        """Установить кастомный ответ для smart article."""
        self._responses[smart] = result

    async def filter_originals(self, group: ArticleGroup) -> Agent1Result:
        """
        Фильтрация оригиналов в группе.

        @alg: agent-1/start
        """
        if group.smart in self._responses:
            return self._responses[group.smart]

        return Agent1Result(
            original_count=self.default_original_count,
            max_buy_price=self.default_max_buy_price,
            reference_photos=["photo1.jpg", "photo2.jpg"],
            min_price_avito_rub=Decimal("5800"),
        )
