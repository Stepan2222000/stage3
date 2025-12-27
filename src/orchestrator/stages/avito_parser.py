"""
Этап Avito Parser в orchestrator — Волна 3.

Tasks: 3.1-3.9
"""

import logging
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from typing import Dict, List, Tuple

from src.avito.local.controller import parse_articles_batch
from src.avito.local.models import ArticleInput, AvitoParseResult, GroupedAvitoResult
from src.config import MIN_ORIGINAL_COUNT
from src.db.connection import get_articles_by_smart_batch
from src.kb_check.models import KBCheckResult

logger = logging.getLogger(__name__)


# =============================================================================
# Task 3.1: expand-smart-articles
# =============================================================================


async def expand_smart_articles(
    kb_results: List[KBCheckResult],
) -> Dict[str, List[str]]:
    """@alg: orchestrator/expand-smart-articles

    Развернуть smart_article в список артикулов.

    Для каждого smart_article запрашиваем из справочника parts_info
    массив всех связанных артикулов.

    Один smart_article может иметь 1-10+ артикулов:
    - Оригинальный артикул производителя
    - Аналоги от других брендов
    - Разные форматы написания (с пробелами, дефисами)

    Пример: smart_article "SPARK-001" разворачивается в:
    ["90919-01253", "9091901253", "DENSO-K20PR", "NGK-BKR6E"]

    Args:
        kb_results: Результаты KB Check с next_stage=AVITO_PARSER

    Returns:
        Dict[smart_article] → List[articulum]

    Граничные случаи:
    - Нет групп → пустой словарь
    - smart_article не найден в БД → пустой список артикулов, лог WARNING
    """
    if not kb_results:
        logger.info("expand_smart_articles: нет групп для обработки")
        return {}

    # Собираем все smart_article
    smart_articles = [r.smart_article for r in kb_results]

    logger.info(f"expand_smart_articles: развёртывание {len(smart_articles)} smart_article")

    # Пакетный запрос к БД
    expanded = await get_articles_by_smart_batch(smart_articles)

    # Логируем результаты
    total_articles = sum(len(articles) for articles in expanded.values())
    empty_count = sum(1 for articles in expanded.values() if not articles)

    if empty_count > 0:
        logger.warning(
            f"expand_smart_articles: {empty_count} smart_article без артикулов в БД"
        )

    logger.info(
        f"expand_smart_articles: развёрнуто в {total_articles} артикулов"
    )

    return expanded


# =============================================================================
# Task 3.2: build-article-mapping
# =============================================================================


def build_article_mapping(
    expanded: Dict[str, List[str]],
) -> Dict[str, str]:
    """@alg: orchestrator/build-article-mapping

    Создание обратного маппинга articulum → smart_article.

    Для каждого артикула запоминаем, к какому smart_article
    он относится. Это нужно после получения результатов
    от модуля Avito, чтобы сгруппировать объявления обратно.

    Пример маппинга:
    - "90919-01253" → "SPARK-001"
    - "DENSO-K20PR" → "SPARK-001"
    - "OIL-FILTER-123" → "FILTER-002"

    Args:
        expanded: Dict[smart_article] → List[articulum] из task 3.1

    Returns:
        Dict[articulum] → smart_article
    """
    mapping: Dict[str, str] = {}

    for smart_article, articles in expanded.items():
        for articulum in articles:
            mapping[articulum] = smart_article

    logger.debug(f"build_article_mapping: создан маппинг для {len(mapping)} артикулов")

    return mapping


# =============================================================================
# Task 3.3: collect-articles-with-prices
# =============================================================================


def collect_articles_with_prices(
    kb_results: List[KBCheckResult],
    expanded: Dict[str, List[str]],
    min_prices: Dict[str, Decimal],
) -> List[ArticleInput]:
    """@alg: orchestrator/collect-articles-with-prices

    Собрать все артикулы со ВСЕХ групп в один список для модуля Avito.
    Для каждого: min_ebay_price (USD), вес (кг или None).

    ОДИН вызов модуля на ВСЕ артикулы.

    Args:
        kb_results: Результаты KB Check
        expanded: smart_article → список артикулов
        min_prices: smart_article → минимальная цена eBay из товаров группы
    """
    articles: List[ArticleInput] = []
    kb_map = {r.smart_article: r for r in kb_results}

    for smart_article, article_list in expanded.items():
        kb_result = kb_map.get(smart_article)

        # Получить min_ebay_price из маппинга групп
        min_price = min_prices.get(smart_article, Decimal("0"))

        # Получить вес из kb_data (если есть)
        weight = None
        if kb_result and kb_result.kb_data:
            weight = kb_result.kb_data.weight_kg

        for articulum in article_list:
            articles.append(ArticleInput(
                articulum=articulum,
                ebay_price_usd=min_price,
                weight_kg=weight,
            ))

    logger.info(f"collect_articles_with_prices: {len(articles)} артикулов")
    return articles


# =============================================================================
# Task 3.4: call-avito-module
# =============================================================================


async def call_avito_module(
    articles: List[ArticleInput],
) -> Dict[str, AvitoParseResult]:
    """@alg: orchestrator/call-avito-module

    ОДИН батч-вызов модуля Avito на все артикулы.
    Ошибка модуля → критическая ошибка batch.
    """
    if not articles:
        return {}

    logger.info(f"call_avito_module: {len(articles)} артикулов")

    try:
        results = await parse_articles_batch(articles)
        total = sum(r.total for r in results.values())
        logger.info(f"call_avito_module: получено {total} объявлений")
        return results
    except Exception as e:
        logger.error(f"call_avito_module: ошибка: {e}")
        raise RuntimeError(f"Ошибка модуля Avito: {e}") from e


# =============================================================================
# Task 3.5: group-results-back
# =============================================================================


def group_results_back(
    results: Dict[str, AvitoParseResult],
    mapping: Dict[str, str],
) -> Dict[str, GroupedAvitoResult]:
    """@alg: orchestrator/group-results-back

    Группировка объявлений обратно по smart_article.

    Используя маппинг артикул → smart_article (из шага 3.2),
    распределяем объявления по группам.

    Дедупликация:
    - Один avito_item_id может прийти от разных артикулов
      (если объявление привязано к нескольким артикулам)
    - Добавляем в группу только один раз

    Для каждой группы агрегируем статистику:
    - Всего объявлений
    - Из кэша / новых / ошибок / отфильтровано

    Args:
        results: Dict[articulum] → AvitoParseResult из модуля Avito
        mapping: Dict[articulum] → smart_article из task 3.2

    Returns:
        Dict[smart_article] → GroupedAvitoResult
    """
    # Группировка с дедупликацией
    grouped: Dict[str, GroupedAvitoResult] = {}
    seen_ids: Dict[str, set] = defaultdict(set)  # smart → set(avito_item_id)

    for articulum, result in results.items():
        smart_article = mapping.get(articulum)

        if not smart_article:
            logger.warning(
                f"group_results_back: артикул {articulum} не найден в маппинге"
            )
            continue

        # Инициализируем группу если нужно
        if smart_article not in grouped:
            grouped[smart_article] = GroupedAvitoResult(
                smart_article=smart_article,
                listings=[],
                from_cache=0,
                newly_parsed=0,
                failed=0,
                filtered=0,
            )

        group = grouped[smart_article]

        # Добавляем объявления с дедупликацией
        for listing in result.listings:
            avito_id = listing.avito_item_id

            if avito_id not in seen_ids[smart_article]:
                group.listings.append(listing)
                seen_ids[smart_article].add(avito_id)

        # Агрегируем статистику
        group.from_cache += result.from_cache
        group.newly_parsed += result.newly_parsed
        group.failed += result.failed
        group.filtered += result.filtered

    # Логируем результаты
    total_groups = len(grouped)
    total_listings = sum(g.total for g in grouped.values())
    total_new = sum(g.newly_parsed for g in grouped.values())

    logger.info(
        f"group_results_back: {total_groups} групп, "
        f"{total_listings} объявлений (новых: {total_new})"
    )

    return grouped


# =============================================================================
# Tasks 3.6-3.9: Проверки после парсинга и маршрутизация
# =============================================================================


@dataclass
class RouteResult:
    """Результат маршрутизации после парсинга."""
    to_agent1: List[str]       # Нужен Agent 1 (есть новые данные)
    to_web_search: List[str]   # Кэш валиден, идём дальше
    rejected: Dict[str, str]   # smart_article → reason (отклонённые)


def route_after_parsing(
    grouped: Dict[str, GroupedAvitoResult],
    kb_results: List[KBCheckResult],
) -> RouteResult:
    """@alg: orchestrator/check-need-agent1

    Маршрутизация групп после парсинга Avito.

    Tasks 3.6-3.9 объединены:
    - 3.6: Есть новые объявления? → Agent 1
    - 3.7: Всё из кэша → проверка валидности
    - 3.8: Нет данных Avito → REJECT
    - 3.9: Мало оригиналов в кэше → REJECT

    Returns:
        RouteResult с маршрутами для каждой группы
    """
    kb_map = {r.smart_article: r for r in kb_results}

    to_agent1: List[str] = []
    to_web_search: List[str] = []
    rejected: Dict[str, str] = {}

    # Сначала обрабатываем smart_article, для которых есть данные Avito
    for smart_article, result in grouped.items():
        # 3.6: Есть новые объявления?
        if result.has_new_data:
            to_agent1.append(smart_article)
            continue

        # Всё из кэша — проверяем валидность (3.7-3.9)
        kb_result = kb_map.get(smart_article)

        # 3.8: Нет данных KB
        if kb_result is None or kb_result.kb_data is None:
            rejected[smart_article] = "no_avito_data"
            continue

        # 3.9: Мало оригиналов в кэше
        if kb_result.kb_data.original_count < MIN_ORIGINAL_COUNT:
            rejected[smart_article] = "insufficient_originals_cached"
            continue

        # Кэш валиден — идём на web_search
        to_web_search.append(smart_article)

    # 3.8: smart_article из kb_results, для которых парсер НЕ вернул данных
    for kb_result in kb_results:
        smart = kb_result.smart_article
        if smart not in grouped:
            rejected[smart] = "no_avito_data"
            logger.warning(f"route_after_parsing: {smart} — парсер не вернул данных")

    logger.info(
        f"route_after_parsing: agent1={len(to_agent1)}, "
        f"web_search={len(to_web_search)}, rejected={len(rejected)}"
    )

    return RouteResult(
        to_agent1=to_agent1,
        to_web_search=to_web_search,
        rejected=rejected,
    )
