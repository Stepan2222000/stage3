"""
Mock KB Check.

@alg: kb-check/start
"""
from decimal import Decimal
from typing import Optional

from ..models import KBCheckResult, ArticleGroup


class MockKBCheck:
    """
    Mock для KB Check этапа.

    Возвращает предсказуемые результаты для тестирования Orchestrator.
    """

    def __init__(self, default_status: str = "ok", default_count: int = 6):
        self.default_status = default_status
        self.default_count = default_count
        # Кастомные ответы для конкретных smart articles
        self._responses: dict[str, KBCheckResult] = {}

    def set_response(self, smart: str, result: KBCheckResult) -> None:
        """Установить кастомный ответ для smart article."""
        self._responses[smart] = result

    async def check(self, group: ArticleGroup) -> KBCheckResult:
        """
        Проверка в Knowledge Base.

        @alg: kb-check/start
        """
        # Кастомный ответ если есть
        if group.smart in self._responses:
            return self._responses[group.smart]

        # Дефолтный ответ
        return KBCheckResult(
            avito_status=self.default_status,
            original_count=self.default_count,
            min_price_avito=Decimal("100.00"),
            weight=0.5,
            reference_photos_exist=True,
        )
