"""
Mock Avito Parser.

@alg: avito-parser/start
"""
from ..models import AvitoParserResult, ArticleGroup


class MockAvitoParser:
    """
    Mock для Avito Parser этапа.

    Возвращает предсказуемые результаты для тестирования Orchestrator.
    """

    def __init__(self, default_newly_parsed: int = 3, default_from_cache: int = 5):
        self.default_newly_parsed = default_newly_parsed
        self.default_from_cache = default_from_cache
        self._responses: dict[str, AvitoParserResult] = {}

    def set_response(self, smart: str, result: AvitoParserResult) -> None:
        """Установить кастомный ответ для smart article."""
        self._responses[smart] = result

    async def parse(self, group: ArticleGroup) -> AvitoParserResult:
        """
        Парсинг Avito для группы.

        @alg: avito-parser/start
        """
        if group.smart in self._responses:
            return self._responses[group.smart]

        return AvitoParserResult(
            newly_parsed=self.default_newly_parsed,
            from_cache=self.default_from_cache,
            listings=[{"id": i, "title": f"Listing {i}"} for i in range(5)],
            failed=0,
        )
