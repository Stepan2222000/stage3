"""
Avito Parser — адаптер для библиотеки avito_data_scrape.

Преобразует вызовы от Orchestrator в вызовы библиотеки парсинга.
"""
from decimal import Decimal
from typing import Optional, Callable, Any

import structlog

from ..models import AvitoParserResult, ArticleGroup
from .avito_data_scrape.local.controller import Controller
from .avito_data_scrape.container.app.models import Listing
from .currency import get_usd_rate, rub_to_usd


logger = structlog.get_logger(__name__)


class AvitoParser:
    """
    Адаптер между Orchestrator и библиотекой avito_data_scrape.

    Responsibilities:
    - Сбор артикулов из ArticleGroup
    - Вызов Controller.process_articles_with_cache
    - Дедупликация по avito_item_id
    - Конвертация цен RUB → USD
    """

    def __init__(self, controller: Optional[Controller] = None):
        """
        Инициализация парсера.

        Args:
            controller: Экземпляр Controller (если None — создаётся новый)
        """
        self._controller = controller

    async def _get_controller(self) -> Controller:
        """Получить или создать Controller."""
        if self._controller is None:
            self._controller = Controller()
        return self._controller

    def _collect_articles(self, group: ArticleGroup) -> list[str]:
        """
        Собрать все артикулы из группы.

        Берёт из обоих источников:
        - matched_articles_from_db — артикулы найденные в нашей базе
        - article_values — артикулы из title/description eBay
        """
        articles: set[str] = set()

        for item in group.items:
            # Из нашей базы
            if item.matched_articles_from_db:
                articles.update(item.matched_articles_from_db)

            # Из title/description eBay
            if item.article_values:
                articles.update(item.article_values)

        # Убираем пустые строки
        articles.discard("")

        return list(articles)

    def _deduplicate_listings(self, listings: list[Listing]) -> list[Listing]:
        """
        Дедупликация по avito_item_id.

        Одно объявление может относиться к нескольким артикулам.
        Оставляем только уникальные.
        """
        seen: set[str] = set()
        unique: list[Listing] = []

        for listing in listings:
            if listing.avito_item_id not in seen:
                seen.add(listing.avito_item_id)
                unique.append(listing)

        return unique

    async def parse(
        self,
        group: ArticleGroup,
        min_ebay_price: Optional[Decimal] = None,
        margin_percent: Optional[float] = None,
        margin_min: Optional[float] = None,
        enable_progress_bar: bool = False,
        log_callback: Optional[Callable[[str], Any]] = None,
    ) -> AvitoParserResult:
        """
        Парсинг Avito для группы товаров.

        @alg: avito-parser/start

        Алгоритм:
        1. Собрать артикулы из group.items (оба источника)
        2. Убрать дубликаты артикулов
        3. Вызвать Controller.process_articles_with_cache(articles, min_ebay_price)
        4. Объединить результаты по всем артикулам
        5. Дедупликация по avito_item_id
        6. Конвертировать цены RUB → USD
        7. Подсчитать статистику
        8. Вернуть AvitoParserResult

        Args:
            group: Группа товаров для парсинга
            min_ebay_price: Минимальная цена eBay для pre-filtering (опционально)
            margin_percent: Процент маржи для расчёта (из конфига)
            margin_min: Минимальная маржа в USD (из конфига)
            enable_progress_bar: Включить tqdm progress bar для ожидания задач
            log_callback: Функция для вывода логов над progress bar
        """
        # 1-2. Собрать артикулы
        articles = self._collect_articles(group)

        if not articles:
            logger.warning(f"No articles found for group {group.smart}")
            return AvitoParserResult(
                newly_parsed=0,
                from_cache=0,
                listings=[],
                failed=0,
            )

        logger.info("parse_start", smart=group.smart, articles_count=len(articles))

        # 3. Вызвать библиотеку (с pre-filtering если передана min_ebay_price)
        try:
            controller = await self._get_controller()
            results = await controller.process_articles_with_cache(
                articles=articles,
                timeout_seconds=86400,  # 24 часа (фактически без таймаута)
                min_ebay_price=min_ebay_price,
                margin_percent=margin_percent,
                margin_min=margin_min,
                enable_progress_bar=enable_progress_bar,
                log_callback=log_callback,
            )
        except Exception as e:
            logger.exception("controller_error", smart=group.smart, error=str(e))
            return AvitoParserResult(
                newly_parsed=0,
                from_cache=0,
                listings=[],
                failed=len(articles),
            )

        # 4. Объединить результаты
        all_listings: list[Listing] = []
        total_from_cache = 0
        total_newly_parsed = 0
        total_failed = 0

        for articulum, result in results.items():
            all_listings.extend(result.listings)
            total_from_cache += result.from_cache
            total_newly_parsed += result.newly_parsed
            total_failed += result.failed

        # 5. Дедупликация
        unique_listings = self._deduplicate_listings(all_listings)
        duplicates_removed = len(all_listings) - len(unique_listings)

        if duplicates_removed > 0:
            logger.info(
                f"Group {group.smart}: removed {duplicates_removed} duplicate listings"
            )

        # 6. Конвертация цен RUB → USD (создаём копии, не мутируем кэш)
        rate = await get_usd_rate()
        converted_listings: list[Listing] = []

        for listing in unique_listings:
            # Копируем characteristics (mutable dict)
            new_chars = dict(listing.characteristics)
            if listing.price is not None:
                new_chars["price_rub"] = str(listing.price)

            # Конвертируем цену (round вместо int для корректного округления)
            usd_price = rub_to_usd(listing.price, rate) if listing.price else Decimal(0)

            # Создаём копию с новыми значениями (не мутируем оригинал)
            new_listing = Listing(
                id=listing.id,
                task_id=listing.task_id,
                avito_item_id=listing.avito_item_id,
                articulum=listing.articulum,
                title=listing.title,
                price=round(float(usd_price)),
                description=listing.description,
                seller_name=listing.seller_name,
                characteristics=new_chars,
                validation_status=listing.validation_status,
                created_at=listing.created_at,
                image_hashes=list(listing.image_hashes),
                images=list(listing.images),
            )
            converted_listings.append(new_listing)

        logger.info(
            "parse_complete",
            smart=group.smart,
            listings=len(converted_listings),
            from_cache=total_from_cache,
            newly_parsed=total_newly_parsed,
            failed=total_failed,
        )

        # 8. Вернуть результат
        return AvitoParserResult(
            newly_parsed=total_newly_parsed,
            from_cache=total_from_cache,
            listings=converted_listings,
            failed=total_failed,
        )

    async def close(self) -> None:
        """Закрыть соединения."""
        if self._controller is not None:
            await self._controller.close()
            self._controller = None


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

    async def parse(
        self,
        group: ArticleGroup,
        min_ebay_price: Optional[Decimal] = None,
        margin_percent: Optional[float] = None,
        margin_min: Optional[float] = None,
        enable_progress_bar: bool = False,
        log_callback: Optional[Callable[[str], Any]] = None,
    ) -> AvitoParserResult:
        """
        Парсинг Avito для группы (mock).

        @alg: avito-parser/start

        Args:
            group: Группа товаров для парсинга
            min_ebay_price: Минимальная цена eBay для pre-filtering (игнорируется в mock)
            margin_percent: Процент маржи (игнорируется в mock)
            margin_min: Минимальная маржа (игнорируется в mock)
            enable_progress_bar: Игнорируется в mock
            log_callback: Игнорируется в mock
        """
        if group.smart in self._responses:
            return self._responses[group.smart]

        return AvitoParserResult(
            newly_parsed=self.default_newly_parsed,
            from_cache=self.default_from_cache,
            listings=[],  # Пустой список вместо dict
            failed=0,
        )

    async def close(self) -> None:
        """Закрыть соединения (mock — ничего не делает)."""
        pass
