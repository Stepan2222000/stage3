"""
Mock Agent 1 (Filter Originals).
"""
from decimal import Decimal

from ..models import Agent1Result, ArticleGroup, ReferencePhoto


class MockAgent1:
    """
    Mock для Agent 1 этапа.

    Возвращает предсказуемые результаты для тестирования Orchestrator.
    """

    def __init__(
        self,
        default_original_count: int = 6,
        default_min_price_rub: Decimal = Decimal("5800"),
    ):
        self.default_original_count = default_original_count
        self.default_min_price_rub = default_min_price_rub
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

        # Создаём mock reference photos с пустыми данными
        mock_photos = [
            ReferencePhoto(photo_index=0, photo_data=b"mock_photo_1"),
            ReferencePhoto(photo_index=1, photo_data=b"mock_photo_2"),
        ]

        return Agent1Result(
            original_count=self.default_original_count,
            reference_photos=mock_photos,
            min_price_avito_rub=self.default_min_price_rub,
        )
