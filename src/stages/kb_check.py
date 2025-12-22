"""
KB Check — первый этап валидации после группировки.

Выполняет fast reject проверки и маршрутизацию групп.
"""
from datetime import datetime
from decimal import Decimal
from typing import Optional

import asyncpg
import structlog

from ..config import config
from ..models import (
    ArticleGroup,
    KBCheckResult,
    SmartArticleData,
    ReferencePhoto,
    RoutingDecision,
    RejectResult,
)

logger = structlog.get_logger(__name__)


# =============================================================================
# Формула расчёта max_buy_price
# =============================================================================


def calculate_max_buy_price(
    min_price_avito_usd: Decimal,
    weight_kg: Optional[float],
    delivery_rate: float = config.DELIVERY_RATE_USD_PER_KG,
    margin_percent: float = config.MARGIN_PERCENT,
    margin_min: float = config.MARGIN_MIN_USD,
) -> Decimal:
    """
    Расчёт максимальной цены покупки на eBay.

    Формула:
    max_buy_price = min_price_avito - delivery - margin

    где:
    - delivery = weight_kg × $18 (или 0 если вес неизвестен)
    - margin = MAX(min_price_avito × 10%, $20)

    Примеры:
    - min_price=$100, weight=0.5 → delivery=$9, margin=$20 → max=$71
    - min_price=$100, weight=None → delivery=$0, margin=$20 → max=$80
    - min_price=$50, weight=0.5 → delivery=$9, margin=$20 → max=$21
    """
    # Delivery
    if weight_kg is not None:
        delivery = Decimal(str(weight_kg)) * Decimal(str(delivery_rate))
    else:
        delivery = Decimal("0")

    # Margin (10% или минимум $20)
    margin_by_percent = min_price_avito_usd * Decimal(str(margin_percent))
    margin = max(margin_by_percent, Decimal(str(margin_min)))

    return min_price_avito_usd - delivery - margin


# =============================================================================
# KBCheck — основной класс
# =============================================================================


class KBCheck:
    """
    Knowledge Base Check — первый этап валидации.

    Загружает данные пакетно, выполняет fast reject проверки,
    возвращает routing decision.
    """

    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    # =========================================================================
    # Пакетная загрузка данных
    # =========================================================================

    async def load_batch_data(
        self, smart_articles: list[str]
    ) -> dict[str, SmartArticleData]:
        """
        Пакетная загрузка данных для всех smart_article.

        Один SQL запрос:
        SELECT * FROM smart_article_status WHERE smart_article = ANY($1)

        Returns:
            dict: smart_article → SmartArticleData (или None если не найден)
        """
        if not smart_articles:
            return {}

        query = """
            SELECT
                smart_article,
                min_price_avito_usd,
                original_count,
                avito_status,
                reference_photos_exist,
                web_search_data_exist,
                min_price_usa,
                weight,
                volume,
                user_max_price,
                agent_max_price,
                agent_max_price_date
            FROM smart_article_status
            WHERE smart_article = ANY($1)
        """

        result: dict[str, SmartArticleData] = {}

        try:
            async with self.pool.acquire() as conn:
                rows = await conn.fetch(query, smart_articles)

                for row in rows:
                    data = SmartArticleData(
                        smart_article=row["smart_article"],
                        min_price_avito_usd=row["min_price_avito_usd"],
                        original_count=row["original_count"] or 0,
                        avito_status=row["avito_status"],
                        reference_photos_exist=row["reference_photos_exist"] or False,
                        web_search_data_exist=row["web_search_data_exist"] or False,
                        min_price_usa=row["min_price_usa"],
                        weight=float(row["weight"]) if row["weight"] else None,
                        volume=float(row["volume"]) if row["volume"] else None,
                        user_max_price=row["user_max_price"],
                        agent_max_price=row["agent_max_price"],
                        agent_max_price_date=row["agent_max_price_date"],
                    )
                    result[data.smart_article] = data

            logger.debug(
                "batch_data_loaded",
                requested=len(smart_articles),
                found=len(result),
            )

        except Exception as e:
            logger.exception("load_batch_data_failed", error=str(e))

        return result

    async def load_reference_photos(
        self, smart_article: str
    ) -> list[ReferencePhoto]:
        """
        Загрузка бинарных данных эталонных фото для Agent 2.

        SQL: SELECT * FROM reference_photos_data
             WHERE smart_article = $1
             ORDER BY photo_index
        """
        query = """
            SELECT photo_index, photo_data, source_url, content_type
            FROM reference_photos_data
            WHERE smart_article = $1
            ORDER BY photo_index
        """

        photos: list[ReferencePhoto] = []

        try:
            async with self.pool.acquire() as conn:
                rows = await conn.fetch(query, smart_article)

                for row in rows:
                    photos.append(
                        ReferencePhoto(
                            photo_index=row["photo_index"],
                            photo_data=row["photo_data"],
                            source_url=row["source_url"],
                            content_type=row["content_type"] or "image/jpeg",
                        )
                    )

            logger.debug(
                "reference_photos_loaded",
                smart_article=smart_article,
                count=len(photos),
            )

        except Exception as e:
            logger.exception("load_reference_photos_failed", error=str(e))

        return photos

    # =========================================================================
    # Fast Reject проверки
    # =========================================================================

    def _validate_input_data(
        self, data: Optional[SmartArticleData]
    ) -> Optional[RejectResult]:
        """
        @alg: kb-check/validate-input-data

        Проверка: min_price_avito не null.
        """
        if data is None or data.min_price_avito_usd is None:
            return None  # Нет данных — пропускаем, маршрутизация решит
        return None

    def _check_formula(
        self,
        ebay_price: Decimal,
        max_buy_price: Decimal,
        user_max_price: Optional[Decimal],
    ) -> Optional[RejectResult]:
        """
        @alg: kb-check/check-formula

        Первая проверка: экономический потолок.

        Если user_max_price > max_buy_price (OVERRIDE режим),
        используем user_max_price как потолок вместо формулы.
        """
        # OVERRIDE: пользователь установил более высокий лимит
        if user_max_price is not None and user_max_price > max_buy_price:
            effective_max = user_max_price
        else:
            effective_max = max_buy_price

        if ebay_price > effective_max:
            return RejectResult(
                type="price",
                reason=f"Цена eBay ${ebay_price} выше максимальной ${effective_max}",
            )
        return None

    def _check_user_max(
        self, ebay_price: Decimal, user_max_price: Optional[Decimal]
    ) -> Optional[RejectResult]:
        """
        @alg: kb-check/check-user-max

        Вторая проверка: лимит пользователя как ДОПОЛНИТЕЛЬНОЕ ограничение.

        Примечание: OVERRIDE режим обрабатывается в _check_formula.
        Здесь проверяем только случай когда user_max < formula.
        """
        if user_max_price is None:
            return None
        if ebay_price > user_max_price:
            return RejectResult(
                type="user_limit",
                reason=f"Цена eBay ${ebay_price} выше лимита пользователя ${user_max_price}",
            )
        return None

    def _check_agent_max(
        self,
        ebay_price: Decimal,
        agent_max_price: Optional[Decimal],
        agent_max_price_date: Optional[datetime],
        formula_max_price: Decimal,
        ttl_days: int = config.AGENT_MAX_PRICE_TTL_DAYS,
    ) -> Optional[RejectResult]:
        """
        @alg: kb-check/check-agent-max

        Третья проверка: лимит Agent 2 с TTL.

        Пропускаем если:
        - agent_max_price не установлен
        - agent_max_price > formula (формула изменилась, нужен пересмотр)
        - TTL истёк (> 60 дней)
        """
        if agent_max_price is None:
            return None

        # Формула изменилась — нужен пересмотр
        if agent_max_price > formula_max_price:
            return None

        # TTL проверка
        if agent_max_price_date:
            days_passed = (datetime.now() - agent_max_price_date).days
            if days_passed > ttl_days:
                return None  # TTL истёк

        if ebay_price > agent_max_price:
            return RejectResult(
                type="agent_limit",
                reason=f"Fast reject: Agent 2 ранее установил лимит ${agent_max_price}",
            )
        return None

    def _check_usa_early(
        self, ebay_price: Decimal, min_price_usa: Optional[Decimal]
    ) -> Optional[RejectResult]:
        """
        @alg: kb-check/check-usa-early

        Четвёртая проверка: цена в США.

        Если eBay цена >= цены OEM в США — нет смысла покупать.
        """
        if min_price_usa is None:
            return None  # Данных нет, пропускаем
        if ebay_price >= min_price_usa:
            return RejectResult(
                type="usa_cheaper",
                reason=f"В США можно купить за ${min_price_usa}, eBay цена ${ebay_price}",
            )
        return None

    # =========================================================================
    # Маршрутизация
    # =========================================================================

    def _determine_routing(
        self, data: Optional[SmartArticleData]
    ) -> RoutingDecision:
        """
        @alg: kb-check/check-all-data-in-kb

        Маршрутизация на основе полноты данных.

        Условия:
        1. has_photos AND has_web_search AND enough_originals → EARLY_EXIT_AGENT2
        2. has_photos AND NOT has_web_search → NEED_WEB_SEARCH
        3. else → NEED_AVITO
        """
        if data is None:
            return RoutingDecision.NEED_AVITO

        # Условие 1: Есть эталонные фото?
        has_photos = data.reference_photos_exist

        # Условие 2: Web Search запускался?
        has_web_search = data.web_search_data_exist

        # Условие 3: Достаточно оригиналов?
        has_enough_originals = (
            data.avito_status == "ok"
            and data.original_count >= config.MIN_ORIGINAL_COUNT
        )

        if has_photos and has_web_search and has_enough_originals:
            return RoutingDecision.EARLY_EXIT_AGENT2
        elif has_photos and not has_web_search:
            return RoutingDecision.NEED_WEB_SEARCH
        else:
            return RoutingDecision.NEED_AVITO

    # =========================================================================
    # Основной метод check()
    # =========================================================================

    async def check(
        self, group: ArticleGroup, data: Optional[SmartArticleData]
    ) -> KBCheckResult:
        """
        Проверка одной группы.

        @alg: kb-check/start

        Порядок проверок:
        1. validate_input_data — min_price_avito не null
        2. check_formula — ebay_price <= max_buy_price
        3. check_user_max — ebay_price <= user_max_price
        4. check_agent_max — ebay_price <= agent_max_price (TTL)
        5. check_usa_early — ebay_price < min_price_usa
        6. determine_routing — маршрутизация

        Returns:
            KBCheckResult с routing_decision и опционально reject_result
        """
        # Базовый результат (если нет данных)
        if data is None:
            return KBCheckResult(
                avito_status=None,
                original_count=0,
                routing_decision=RoutingDecision.NEED_AVITO,
            )

        # Получаем минимальную цену eBay в группе для проверок
        min_ebay_price = min(item.price for item in group.items)

        # Если нет min_price_avito — не можем делать расчёты, нужен Avito Parser
        if data.min_price_avito_usd is None:
            return KBCheckResult(
                avito_status=data.avito_status,
                original_count=data.original_count,
                reference_photos_exist=data.reference_photos_exist,
                web_search_data_exist=data.web_search_data_exist,
                min_price_usa=data.min_price_usa,
                weight=data.weight,
                user_max_price=data.user_max_price,
                agent_max_price=data.agent_max_price,
                routing_decision=RoutingDecision.NEED_AVITO,
            )

        # Расчёт max_buy_price по формуле
        max_buy_price = calculate_max_buy_price(
            min_price_avito_usd=data.min_price_avito_usd,
            weight_kg=data.weight,
        )

        # ===== FAST REJECT ПРОВЕРКИ =====

        # 1. check_formula (с учётом user_max OVERRIDE)
        reject = self._check_formula(
            ebay_price=min_ebay_price,
            max_buy_price=max_buy_price,
            user_max_price=data.user_max_price,
        )
        if reject:
            return KBCheckResult(
                avito_status=data.avito_status,
                original_count=data.original_count,
                min_price_avito=data.min_price_avito_usd,
                weight=data.weight,
                reference_photos_exist=data.reference_photos_exist,
                min_price_usa=data.min_price_usa,
                user_max_price=data.user_max_price,
                agent_max_price=data.agent_max_price,
                web_search_data_exist=data.web_search_data_exist,
                routing_decision=RoutingDecision.REJECT,
                reject_result=reject,
            )

        # 2. check_user_max (дополнительное ограничение)
        reject = self._check_user_max(
            ebay_price=min_ebay_price,
            user_max_price=data.user_max_price,
        )
        if reject:
            return KBCheckResult(
                avito_status=data.avito_status,
                original_count=data.original_count,
                min_price_avito=data.min_price_avito_usd,
                weight=data.weight,
                reference_photos_exist=data.reference_photos_exist,
                min_price_usa=data.min_price_usa,
                user_max_price=data.user_max_price,
                agent_max_price=data.agent_max_price,
                web_search_data_exist=data.web_search_data_exist,
                routing_decision=RoutingDecision.REJECT,
                reject_result=reject,
            )

        # 3. check_agent_max (с TTL)
        reject = self._check_agent_max(
            ebay_price=min_ebay_price,
            agent_max_price=data.agent_max_price,
            agent_max_price_date=data.agent_max_price_date,
            formula_max_price=max_buy_price,
        )
        if reject:
            return KBCheckResult(
                avito_status=data.avito_status,
                original_count=data.original_count,
                min_price_avito=data.min_price_avito_usd,
                weight=data.weight,
                reference_photos_exist=data.reference_photos_exist,
                min_price_usa=data.min_price_usa,
                user_max_price=data.user_max_price,
                agent_max_price=data.agent_max_price,
                web_search_data_exist=data.web_search_data_exist,
                routing_decision=RoutingDecision.REJECT,
                reject_result=reject,
            )

        # 4. check_usa_early
        reject = self._check_usa_early(
            ebay_price=min_ebay_price,
            min_price_usa=data.min_price_usa,
        )
        if reject:
            return KBCheckResult(
                avito_status=data.avito_status,
                original_count=data.original_count,
                min_price_avito=data.min_price_avito_usd,
                weight=data.weight,
                reference_photos_exist=data.reference_photos_exist,
                min_price_usa=data.min_price_usa,
                user_max_price=data.user_max_price,
                agent_max_price=data.agent_max_price,
                web_search_data_exist=data.web_search_data_exist,
                routing_decision=RoutingDecision.REJECT,
                reject_result=reject,
            )

        # ===== МАРШРУТИЗАЦИЯ =====

        routing = self._determine_routing(data)

        # @alg: kb-check/calc-point-1-early-exit
        # Если early exit, но есть данные — проверяем экономику
        if routing == RoutingDecision.EARLY_EXIT_AGENT2:
            # Проверяем что при полных данных экономика сходится
            if max_buy_price < min_ebay_price:
                return KBCheckResult(
                    avito_status=data.avito_status,
                    original_count=data.original_count,
                    min_price_avito=data.min_price_avito_usd,
                    weight=data.weight,
                    reference_photos_exist=data.reference_photos_exist,
                    min_price_usa=data.min_price_usa,
                    user_max_price=data.user_max_price,
                    agent_max_price=data.agent_max_price,
                    web_search_data_exist=data.web_search_data_exist,
                    routing_decision=RoutingDecision.REJECT,
                    reject_result=RejectResult(
                        type="price",
                        reason=f"Early exit reject: ${min_ebay_price} > max ${max_buy_price}",
                    ),
                )

        return KBCheckResult(
            avito_status=data.avito_status,
            original_count=data.original_count,
            min_price_avito=data.min_price_avito_usd,
            weight=data.weight,
            reference_photos_exist=data.reference_photos_exist,
            min_price_usa=data.min_price_usa,
            user_max_price=data.user_max_price,
            agent_max_price=data.agent_max_price,
            web_search_data_exist=data.web_search_data_exist,
            routing_decision=routing,
        )


# =============================================================================
# MockKBCheck — для тестов без БД
# =============================================================================


class MockKBCheck:
    """
    Mock для KB Check этапа.

    Возвращает предсказуемые результаты для тестирования Orchestrator.
    """

    def __init__(self, default_status: str = "ok", default_count: int = 6):
        self.default_status = default_status
        self.default_count = default_count
        self._responses: dict[str, KBCheckResult] = {}
        self._batch_data: dict[str, SmartArticleData] = {}

    def set_response(self, smart: str, result: KBCheckResult) -> None:
        """Установить кастомный ответ для smart article."""
        self._responses[smart] = result

    def set_batch_data(self, data: dict[str, SmartArticleData]) -> None:
        """Установить данные для пакетной загрузки."""
        self._batch_data = data

    async def load_batch_data(
        self, smart_articles: list[str]
    ) -> dict[str, SmartArticleData]:
        """Mock пакетной загрузки."""
        return {
            smart: self._batch_data[smart]
            for smart in smart_articles
            if smart in self._batch_data
        }

    async def load_reference_photos(
        self, smart_article: str
    ) -> list[ReferencePhoto]:
        """Mock загрузки фото."""
        return []

    async def check(
        self, group: ArticleGroup, data: Optional[SmartArticleData] = None
    ) -> KBCheckResult:
        """Проверка в Knowledge Base (mock)."""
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
            routing_decision=RoutingDecision.NEED_AVITO,
        )
