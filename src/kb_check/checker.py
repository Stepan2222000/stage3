"""
Логика проверок KB Check.

Tasks 2.2-2.17: Fast Reject для отсеивания невыгодных товаров.
"""
import logging
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Optional

from src.config import AGENT2_LIMIT_TTL_DAYS, MIN_ORIGINAL_COUNT
from src.kb_check.calculations import calculate_max_buy_price
from src.kb_check.models import KBCheckResult, KBData, NextStage, RejectReason
from src.models import SmartArticleGroup

logger = logging.getLogger(__name__)


class KBChecker:
    """Основная логика KB Check."""

    async def check(self, group: SmartArticleGroup, kb_data: Optional[KBData]) -> KBCheckResult:
        """@alg: kb-check/start

        Проверка группы товаров в Knowledge Base.

        Порядок проверок Fast Reject:
        1. Валидация входных данных
        2. Ценовые лимиты (формула + лимит пользователя)
        3. Лимит Agent 2
        4. Цена США
        5. Маршрутизация по данным в KB
        """
        smart = group.smart_article

        # Если нет данных KB — первое объявление → Avito Parser
        if kb_data is None:
            kb_data = KBData(smart_article=smart)

        # Task 2.3: validate-input-data
        result = self._validate_input_data(group, kb_data)
        if result:
            return result

        # Task 2.4: check-price-limits
        result = self._check_price_limits(group, kb_data)
        if result:
            return result

        # Task 2.5: check-agent-max
        result = self._check_agent_max(group, kb_data)
        if result:
            return result

        # Task 2.6: check-usa-early
        result = self._check_usa_early(group, kb_data)
        if result:
            return result

        # Task 2.12: check-all-data-in-kb
        return self._route_by_data_availability(group, kb_data)

    def _validate_input_data(
        self, group: SmartArticleGroup, kb_data: KBData
    ) -> Optional[KBCheckResult]:
        """@alg: kb-check/validate-input-data

        Проверка наличия обязательных данных.

        Граничные случаи:
        - ebay_price = NULL → REJECT
        - min_price_avito отсутствует → Avito Parser
        """
        # Берём первый товар группы для проверки цены
        item = group.items[0]

        # Task 2.7: exit-reject-no-price
        if item.price is None:
            logger.info(f"[{group.smart_article}] REJECT: цена eBay не указана")
            return KBCheckResult(
                smart_article=group.smart_article,
                next_stage=NextStage.REJECT,
                reject_reason=RejectReason.NO_EBAY_PRICE,
                reject_message="Цена eBay не указана",
                kb_data=kb_data,
            )

        # Task 2.17 (частично): exit-need-avito
        if kb_data.min_price_avito_usd is None:
            logger.info(f"[{group.smart_article}] → Avito Parser: нет данных о цене Avito")
            return KBCheckResult(
                smart_article=group.smart_article,
                next_stage=NextStage.AVITO_PARSER,
                kb_data=kb_data,
            )

        return None

    def _check_price_limits(
        self, group: SmartArticleGroup, kb_data: KBData
    ) -> Optional[KBCheckResult]:
        """@alg: kb-check/check-price-limits

        Первая проверка Fast Reject: экономический потолок и лимит пользователя.
        """
        item = group.items[0]
        ebay_price = item.price

        # Расчёт по формуле
        max_price, delivery, margin = calculate_max_buy_price(
            kb_data.min_price_avito_usd,
            kb_data.weight_kg
        )

        # Task 2.8: exit-reject-formula (max_buy_price <= 0)
        if max_price <= 0:
            logger.info(f"[{group.smart_article}] REJECT: невыгодно при любой цене (max={max_price})")
            return KBCheckResult(
                smart_article=group.smart_article,
                next_stage=NextStage.REJECT,
                reject_reason=RejectReason.FORMULA,
                reject_message="Невыгодно при любой цене",
                max_buy_price=max_price,
                delivery_cost=delivery,
                margin=margin,
                kb_data=kb_data,
            )

        # Определяем эффективный лимит
        effective_limit = max_price

        if kb_data.user_limit_usd is not None:
            if kb_data.user_limit_override:
                # OVERRIDE режим: лимит пользователя может быть выше формулы
                effective_limit = kb_data.user_limit_usd
            else:
                # Дополнительный лимит: берём минимум
                effective_limit = min(max_price, kb_data.user_limit_usd)

        # Task 2.8: exit-reject-formula
        if ebay_price > max_price and not kb_data.user_limit_override:
            logger.info(f"[{group.smart_article}] REJECT: цена {ebay_price} > формула {max_price}")
            return KBCheckResult(
                smart_article=group.smart_article,
                next_stage=NextStage.REJECT,
                reject_reason=RejectReason.FORMULA,
                reject_message=f"Цена eBay ({ebay_price}) выше потолка по формуле ({max_price})",
                max_buy_price=max_price,
                effective_limit=effective_limit,
                delivery_cost=delivery,
                margin=margin,
                kb_data=kb_data,
            )

        # Task 2.9: exit-reject-user
        if kb_data.user_limit_usd is not None and ebay_price > kb_data.user_limit_usd:
            logger.info(f"[{group.smart_article}] REJECT: цена {ebay_price} > лимит пользователя {kb_data.user_limit_usd}")
            return KBCheckResult(
                smart_article=group.smart_article,
                next_stage=NextStage.REJECT,
                reject_reason=RejectReason.USER_LIMIT,
                reject_message=f"Цена eBay ({ebay_price}) выше лимита пользователя ({kb_data.user_limit_usd})",
                max_buy_price=max_price,
                effective_limit=effective_limit,
                delivery_cost=delivery,
                margin=margin,
                kb_data=kb_data,
            )

        return None

    def _check_agent_max(
        self, group: SmartArticleGroup, kb_data: KBData
    ) -> Optional[KBCheckResult]:
        """@alg: kb-check/check-agent-max

        Вторая проверка Fast Reject: история Agent 2.

        Игнорируем лимит если:
        - Не существует
        - Выше формулы (устарел)
        - Старше TTL
        """
        # Нет лимита → пропускаем
        if kb_data.agent2_limit_usd is None:
            return None

        # Проверка TTL
        if kb_data.agent2_limit_set_at is not None:
            ttl_threshold = datetime.now() - timedelta(days=AGENT2_LIMIT_TTL_DAYS)
            if kb_data.agent2_limit_set_at < ttl_threshold:
                logger.debug(f"[{group.smart_article}] Лимит Agent 2 устарел (TTL)")
                return None

        # Проверка: лимит выше формулы → устарел
        max_price, _, _ = calculate_max_buy_price(
            kb_data.min_price_avito_usd,
            kb_data.weight_kg
        )
        if kb_data.agent2_limit_usd > max_price:
            logger.debug(f"[{group.smart_article}] Лимит Agent 2 выше формулы, игнорируем")
            return None

        # Task 2.10: exit-reject-agent
        item = group.items[0]
        if item.price > kb_data.agent2_limit_usd:
            logger.info(f"[{group.smart_article}] FAST REJECT: цена {item.price} > лимит Agent 2 {kb_data.agent2_limit_usd}")
            return KBCheckResult(
                smart_article=group.smart_article,
                next_stage=NextStage.REJECT,
                reject_reason=RejectReason.AGENT2_LIMIT,
                reject_message=f"Fast Reject: цена выше лимита Agent 2 ({kb_data.agent2_limit_usd})",
                effective_limit=kb_data.agent2_limit_usd,
                kb_data=kb_data,
            )

        return None

    def _check_usa_early(
        self, group: SmartArticleGroup, kb_data: KBData
    ) -> Optional[KBCheckResult]:
        """@alg: kb-check/check-usa-early

        Проверка цены в США (если известна).
        """
        # Нет данных о цене США → пропускаем
        if kb_data.price_usa_usd is None:
            return None

        # Task 2.11: exit-reject-usa
        item = group.items[0]
        if item.price >= kb_data.price_usa_usd:
            logger.info(f"[{group.smart_article}] REJECT: цена eBay {item.price} >= цена США {kb_data.price_usa_usd}")
            return KBCheckResult(
                smart_article=group.smart_article,
                next_stage=NextStage.REJECT,
                reject_reason=RejectReason.USA_CHEAPER,
                reject_message=f"В США дешевле ({kb_data.price_usa_usd})",
                kb_data=kb_data,
            )

        return None

    def _route_by_data_availability(
        self, group: SmartArticleGroup, kb_data: KBData
    ) -> KBCheckResult:
        """@alg: kb-check/check-all-data-in-kb

        Маршрутизация по наличию данных в KB.

        Случаи:
        1. Нет эталонных фото → Avito Parser
        2. Мало оригиналов → Avito Parser
        3. Есть фото, нет Web Search → Web Search
        4. Все данные есть → early exit к Agent 2
        """
        smart = group.smart_article

        # Task 2.17: exit-need-avito (нет фото или мало оригиналов)
        if not kb_data.has_reference_photos:
            logger.info(f"[{smart}] → Avito Parser: нет эталонных фото")
            return KBCheckResult(
                smart_article=smart,
                next_stage=NextStage.AVITO_PARSER,
                kb_data=kb_data,
            )

        if kb_data.original_count < MIN_ORIGINAL_COUNT:
            logger.info(f"[{smart}] → Avito Parser: мало оригиналов ({kb_data.original_count} < {MIN_ORIGINAL_COUNT})")
            return KBCheckResult(
                smart_article=smart,
                next_stage=NextStage.AVITO_PARSER,
                kb_data=kb_data,
            )

        # Task 2.16: exit-need-web-search
        if not kb_data.has_web_search_data:
            logger.info(f"[{smart}] → Web Search: нет данных поиска")
            return KBCheckResult(
                smart_article=smart,
                next_stage=NextStage.WEB_SEARCH,
                kb_data=kb_data,
            )

        # Task 2.13 + 2.14/2.15: calc-point-1-early-exit
        return self._calc_early_exit(group, kb_data)

    def _calc_early_exit(
        self, group: SmartArticleGroup, kb_data: KBData
    ) -> KBCheckResult:
        """@alg: kb-check/calc-point-1-early-exit

        Полный расчёт когда все данные есть в KB.
        """
        smart = group.smart_article
        item = group.items[0]

        # Полный расчёт с доставкой
        max_price, delivery, margin = calculate_max_buy_price(
            kb_data.min_price_avito_usd,
            kb_data.weight_kg
        )

        # Проверка цены США
        if kb_data.price_usa_usd is not None and item.price >= kb_data.price_usa_usd:
            logger.info(f"[{smart}] EARLY REJECT: цена >= США")
            return KBCheckResult(
                smart_article=smart,
                next_stage=NextStage.REJECT,
                reject_reason=RejectReason.USA_CHEAPER,
                reject_message=f"Early exit: в США дешевле ({kb_data.price_usa_usd})",
                max_buy_price=max_price,
                delivery_cost=delivery,
                margin=margin,
                kb_data=kb_data,
            )

        # Task 2.15: exit-early-reject
        if item.price > max_price:
            logger.info(f"[{smart}] EARLY REJECT: цена {item.price} > max {max_price}")
            return KBCheckResult(
                smart_article=smart,
                next_stage=NextStage.REJECT,
                reject_reason=RejectReason.EARLY_REJECT,
                reject_message=f"Early exit: цена выше потолка ({max_price})",
                max_buy_price=max_price,
                delivery_cost=delivery,
                margin=margin,
                kb_data=kb_data,
            )

        # Task 2.14: exit-early-to-agent2
        logger.info(f"[{smart}] EARLY EXIT → Agent 2")
        return KBCheckResult(
            smart_article=smart,
            next_stage=NextStage.AGENT2,
            max_buy_price=max_price,
            delivery_cost=delivery,
            margin=margin,
            kb_data=kb_data,
        )
