"""
Заглушка KB Check.

Validates: US-2
"""

from dataclasses import dataclass
from typing import Optional, List, Dict, Any
import logging

logger = logging.getLogger(__name__)


# @scenario:kb-check:fast-reject#kb-check-result
# @scenario:kb-check:early-exit#kb-check-result
@dataclass
class KBCheckResult:
    """Результат KB Check."""

    smart_article: str
    fast_reject: bool = False
    fast_reject_reason: Optional[str] = None
    early_exit: bool = False

    # Данные из KB (если early exit)
    reference_photos_exist: bool = False
    web_search_data_exist: bool = False
    avito_status: Optional[str] = None
    min_price_avito_rub: Optional[float] = None
    min_rejected_price: Optional[float] = None

    # Вес и объём из Smart таблицы
    weight_kg: Optional[float] = None
    volume_cm3: Optional[float] = None


# @scenario:kb-check:fast-reject#check-cached-status
# @scenario:kb-check:fast-reject#compare-min-rejected-price
# @scenario:kb-check:early-exit#full-kb-data
class KBCheckStub:
    """
    Заглушка для KB Check.

    Возвращает mock данные для тестирования Orchestrator.
    В реальной реализации проверяет:
    - smart_article_status.min_rejected_price для быстрого отказа
    - smart_article_status для early exit (все данные уже есть)
    - parts_info.smart для weight/volume
    """

    # @scenario:kb-check:fast-reject#check-cached-status
    # @scenario:kb-check:fast-reject#compare-min-rejected-price
    # @scenario:kb-check:early-exit#full-kb-data
    # @scenario:economics:profit-calculation#calculate-max-buy-price
    async def check(
        self,
        smart_article: str,
        ebay_price: float
    ) -> KBCheckResult:
        """
        Mock проверка в KB.

        Args:
            smart_article: Артикул
            ebay_price: Цена eBay

        Returns:
            KBCheckResult с mock данными
        """
        logger.info(f"KBCheckStub: checking {smart_article}, price={ebay_price}")

        # Mock: всегда возвращаем "нет fast reject, нет early exit"
        return KBCheckResult(
            smart_article=smart_article,
            fast_reject=False,
            early_exit=False,
            reference_photos_exist=False,
            web_search_data_exist=False,
        )

    # @scenario:kb-check:fast-reject#check-batch
    async def check_batch(
        self,
        groups: Dict[str, List[Any]]
    ) -> Dict[str, KBCheckResult]:
        """
        Mock batch проверка.

        Args:
            groups: Dict[smart_article] -> List[EbayItem]

        Returns:
            Dict[smart_article] -> KBCheckResult
        """
        results = {}
        for smart_article, items in groups.items():
            max_price = max(item.price for item in items) if items else 0
            results[smart_article] = await self.check(smart_article, max_price)
        return results
