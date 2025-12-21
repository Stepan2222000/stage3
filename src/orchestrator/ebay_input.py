"""
Обработка входных данных eBay.

@alg: orchestrator/init-session
@alg: orchestrator/group-by-smart-article
"""
import structlog
from collections import defaultdict
from typing import Optional

from ..models import EbayListing, ArticleGroup

logger = structlog.get_logger(__name__)


class EbayInputProcessor:
    """Обработка и группировка входных eBay listings."""

    def deduplicate(self, listings: list[EbayListing]) -> list[EbayListing]:
        """
        Дедупликация по ebay_item_id (number).

        @alg: orchestrator/init-session
        """
        seen = set()
        unique = []
        for item in listings:
            if item.number not in seen:
                seen.add(item.number)
                unique.append(item)
            else:
                logger.debug("duplicate_removed", ebay_item_id=item.number)

        removed = len(listings) - len(unique)
        if removed > 0:
            logger.info("deduplication_complete", original=len(listings), unique=len(unique), removed=removed)

        return unique

    def group_by_smart_article(self, listings: list[EbayListing]) -> list[ArticleGroup]:
        """
        Группировка listings по smart_article.

        @alg: orchestrator/group-by-smart-article
        """
        groups: dict[str, list[EbayListing]] = defaultdict(list)

        for item in listings:
            smart = self._extract_smart(item)
            if smart:
                item.smart = smart
                groups[smart].append(item)
            else:
                logger.warning("no_smart_article", ebay_item_id=item.number)

        # Создаём ArticleGroup для каждой группы
        result = [
            ArticleGroup(smart=smart, items=items)
            for smart, items in sorted(groups.items())  # сортировка для детерминированности
        ]

        logger.info("grouping_complete", total_items=len(listings), groups=len(result))
        return result

    def _extract_smart(self, item: EbayListing) -> Optional[str]:
        """
        Извлечь smart article из item.

        Приоритет:
        1. item.smart (если уже установлен)
        2. matched_articles_from_db[0] (если есть)
        3. article_values[0] (если есть)
        """
        if item.smart:
            return item.smart

        if item.matched_articles_from_db:
            return item.matched_articles_from_db[0]

        if item.article_values:
            return item.article_values[0]

        return None

    def validate_listing(self, item: EbayListing) -> list[str]:
        """
        Валидация обязательных полей.

        Returns:
            Список ошибок (пустой если всё OK)
        """
        errors = []

        if not item.number:
            errors.append("missing ebay_item_id (number)")

        if item.price is None or item.price <= 0:
            errors.append("invalid price")

        if not item.title:
            errors.append("missing title")

        return errors

    def process(self, listings: list[EbayListing]) -> list[ArticleGroup]:
        """
        Полная обработка входных данных.

        1. Дедупликация
        2. Группировка по smart_article

        @alg: orchestrator/init-session
        """
        # Дедупликация
        unique = self.deduplicate(listings)

        # Валидация
        valid = []
        for item in unique:
            errors = self.validate_listing(item)
            if errors:
                logger.warning("invalid_listing", ebay_item_id=item.number, errors=errors)
            else:
                valid.append(item)

        # Группировка
        groups = self.group_by_smart_article(valid)

        return groups
