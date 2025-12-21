"""
Mock Web Search.

@alg: web-search/start
"""
from decimal import Decimal
from typing import Optional

from ..models import WebSearchResult, ArticleGroup


class MockWebSearch:
    """
    Mock для Web Search этапа.

    Возвращает предсказуемые результаты для тестирования Orchestrator.
    """

    def __init__(self, default_min_price_usa: Optional[Decimal] = Decimal("80.00")):
        self.default_min_price_usa = default_min_price_usa
        self._responses: dict[str, WebSearchResult] = {}

    def set_response(self, smart: str, result: WebSearchResult) -> None:
        """Установить кастомный ответ для smart article."""
        self._responses[smart] = result

    async def search(self, group: ArticleGroup) -> WebSearchResult:
        """
        Поиск цен в США.

        @alg: web-search/start
        """
        if group.smart in self._responses:
            return self._responses[group.smart]

        return WebSearchResult(
            min_price_usa=self.default_min_price_usa,
            weight=0.5,
            volume=1.2,
            status="success",
        )
